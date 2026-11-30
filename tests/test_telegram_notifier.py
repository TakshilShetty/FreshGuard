"""Unit and API tests for FreshGuard Telegram alert & bot command integration."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi.testclient import TestClient

from src import telegram_notifier
from src.server import app
from src.telegram_notifier import (
    TelegramAlertService,
    TelegramConfig,
    TelegramTransport,
    evaluate_triggers,
    format_alert_message,
    mask_token,
)


class MockTransport(TelegramTransport):
    def __init__(self, updates: Optional[List[Dict[str, Any]]] = None) -> None:
        super().__init__(timeout=1.0)
        self.sent: List[Dict[str, Any]] = []
        self.mock_updates = updates or []

    def call(self, bot_token: str, method: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload = payload or {}
        if method == "sendMessage":
            self.sent.append({"token": bot_token, **payload})
            return {"ok": True, "result": {"message_id": len(self.sent), "text": payload.get("text")}}
        if method == "getMe":
            return {"ok": True, "result": {"id": 999, "username": "freshguard_test_bot", "first_name": "FreshGuard"}}
        if method == "getUpdates":
            return {"ok": True, "result": self.mock_updates}
        return {"ok": True}


def test_mask_token():
    assert mask_token("") == ""
    assert mask_token("short") == "*****"
    assert mask_token("123456:ABCDEFGH123456") == "123456...3456"


def test_evaluate_triggers_and_html_escaping():
    cfg = TelegramConfig(enabled=True, bot_token="123:tok", chat_id="42", shelf_life_warn_hours=24.0)
    doc = {
        "node_id": "BOX-2<script>",
        "specimen_id": "DEMO-STRAWBERRY-05",
        "fruit_type": "strawberry",
        "spoilage_label": "SPOILED",
        "risk_score": 91.0,
        "risk_level": "CRITICAL",
        "shelf_life_hours": 6.5,
        "shelf_life_days": 0.27,
        "temperature_c": 26.4,
        "humidity_percent": 94.0,
        "gas_raw": 1480,
        "battery_pct": 14.0,
        "transit": {"live_shock_g": 2.4, "tilt_status": "CRATE TILT HAZARD (44°)"},
    }
    triggers = evaluate_triggers(doc, cfg, prev_stage="RIPENING")
    kinds = {k for k, _, _ in triggers}
    assert {"risk_stage", "shock_drop", "tilt_hazard", "low_shelf_life", "low_battery"} <= kinds

    msg = format_alert_message(doc, triggers, public_url="freshguard.xqv91.shop")
    assert "&lt;script&gt;" in msg
    assert "<script>" not in msg
    assert "https://freshguard.xqv91.shop" in msg


def test_service_cooldown_and_escalation(tmp_path: Path):
    transport = MockTransport()
    svc = TelegramAlertService(config_path=tmp_path / "tg.json", transport=transport)
    svc.update_config({
        "enabled": True,
        "bot_token": "123456:ABCDEFGH123456",
        "chat_id": "777888",
        "cooldown_sec": 600,
        "notify_simulated": True,
    })

    warn_doc = {
        "node_id": "BOX-1",
        "specimen_id": "BANANA-BOX-1",
        "fruit_type": "banana",
        "spoilage_label": "RIPENING",
        "risk_score": 48.0,
        "risk_level": "MEDIUM",
        "shelf_life_days": 0.9,
        "shelf_life_hours": 21.6,
        "temperature_c": 27.0,
        "humidity_percent": 82.0,
        "gas_raw": 910,
        "conn_type": "USB",
    }
    assert svc.notify_reading(warn_doc, sync=True) is True
    assert len(transport.sent) == 1

    # Immediate repeat at same severity should be suppressed by cooldown
    assert svc.notify_reading(warn_doc, sync=True) is False
    assert len(transport.sent) == 1

    # Severity escalation (WARNING -> CRITICAL) bypasses cooldown immediately
    crit_doc = dict(warn_doc, shelf_life_hours=8.0, spoilage_label="SPOILED", risk_level="CRITICAL", risk_score=92.0)
    assert svc.notify_reading(crit_doc, sync=True) is True
    assert len(transport.sent) == 2


def test_bot_commands_and_chat_detection(tmp_path: Path):
    updates = [{
        "update_id": 1001,
        "message": {"chat": {"id": 555123, "type": "private", "first_name": "Divyesh", "username": "divye"}, "text": "/start"},
    }]
    transport = MockTransport(updates=updates)
    svc = TelegramAlertService(config_path=tmp_path / "tg.json", transport=transport)
    svc.update_config({"enabled": False, "bot_token": "123456:ABCDEFGH123456"})

    detected = svc.detect_recent_chats()
    assert detected["ok"] is True
    assert detected["chats"][0]["chat_id"] == "555123"

    # /start auto-links chat_id when unset
    start_reply = svc.handle_update({"message": {"chat": {"id": 555123}, "text": "/start"}})
    assert start_reply and "Auto-linked" in start_reply
    assert svc.get_config().chat_id == "555123"

    # Configure owner and run /status and /alerts on
    svc.update_config({"chat_id": "555123"})
    fleet = [{"node_id": "BOX-1", "fruit_type": "banana", "label": "FRESH", "risk_score": 14, "shelf_life_days": 5.2, "temperature_c": 24.0}]
    reply_status = svc.handle_update(
        {"message": {"chat": {"id": 555123}, "text": "/status"}},
        fleet_provider=lambda: fleet,
    )
    assert reply_status and "BOX-1" in reply_status and "Banana" in reply_status

    reply_alerts = svc.handle_update({"message": {"chat": {"id": 555123}, "text": "/alerts on"}})
    assert reply_alerts and "ENABLED" in reply_alerts
    assert svc.get_config().enabled is True


def test_fastapi_telegram_endpoints_mask_secrets(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FRESHGUARD_TELEGRAM_POLLING", "0")
    transport = MockTransport()
    svc = TelegramAlertService(config_path=tmp_path / "tg.json", transport=transport)
    telegram_notifier.reset_service_for_tests(svc)
    try:
        with TestClient(app) as client:
            res = client.post("/api/telegram/config", json={
                "enabled": True,
                "bot_token": "998877:SECRET_TOKEN_1234",
                "chat_id": "112233",
                "public_url": "https://freshguard.xqv91.shop",
            })
            assert res.status_code == 200
            data = res.json()
            assert "SECRET_TOKEN_1234" not in json.dumps(data)
            assert data["token_masked"] == "998877...1234"
            assert data["configured"] is True

            ping = client.post("/api/telegram/test")
            assert ping.status_code == 200
            assert ping.json()["ok"] is True

            wh = client.post("/api/telegram/webhook", json={
                "update_id": 5,
                "message": {"chat": {"id": 112233}, "text": "/status"},
            })
            assert wh.status_code == 200
            assert wh.json()["replied"] is True
    finally:
        telegram_notifier.reset_service_for_tests(None)
