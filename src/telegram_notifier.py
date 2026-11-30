"""FreshGuard Telegram Bot Notification & Interactive Command Service.

Provides:
- Non-blocking background alert delivery via Telegram Bot API (stdlib urllib, zero extra deps)
- Cooldown-debounced triggers with severity escalation bypass (Spoilage/Risk, Drop Shock, Tilt, Shelf-Life, Battery)
- Interactive bot commands (/start, /status, /fleet, /alerts on|off, /test) via polling or webhook
- Chat ID auto-detection (getUpdates) and safe masked status reporting for UI & FastAPI
"""
from __future__ import annotations

import collections
import html
import json
import logging
import os
import queue
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from src.config import MODELS_DIR
from src.produce_profiles import get_profile, normalize_fruit_type

logger = logging.getLogger("FreshGuard.Telegram")

TELEGRAM_CONFIG_PATH = MODELS_DIR / "telegram_config.json"

SEVERITY_RANK = {
    "INFO": 1,
    "CAUTION": 1,
    "WARNING": 2,
    "URGENT": 3,
    "CRITICAL": 4,
}

SEVERITY_EMOJI = {
    "INFO": "ℹ️",
    "CAUTION": "📢",
    "WARNING": "🟡",
    "URGENT": "🟠",
    "CRITICAL": "🚨",
}


def mask_token(token: str) -> str:
    """Return a masked bot token safe to show in logs, API responses, and UI."""
    tok = (token or "").strip()
    if not tok:
        return ""
    if len(tok) <= 12:
        return "*" * len(tok)
    return f"{tok[:6]}...{tok[-4:]}"


@dataclass
class TelegramConfig:
    enabled: bool = False
    bot_token: str = ""
    chat_id: str = ""
    cooldown_sec: int = 300
    notify_high_risk: bool = True
    notify_shock_tilt: bool = True
    notify_low_battery: bool = True
    notify_simulated: bool = True
    shelf_life_warn_hours: float = 24.0
    public_url: str = ""

    @classmethod
    def from_env(cls) -> "TelegramConfig":
        raw_enabled = os.environ.get("TELEGRAM_ALERTS_ENABLED", "").strip().lower()
        tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        cid = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        enabled = raw_enabled in ("1", "true", "yes", "on") if raw_enabled else bool(tok and cid)
        try:
            cooldown = max(10, int(os.environ.get("TELEGRAM_COOLDOWN_SEC", "300")))
        except ValueError:
            cooldown = 300
        try:
            shelf_hrs = max(0.0, float(os.environ.get("TELEGRAM_SHELF_LIFE_HOURS", "24")))
        except ValueError:
            shelf_hrs = 24.0
        pub = os.environ.get("FRESHGUARD_PUBLIC_URL", "").strip()
        return cls(
            enabled=enabled,
            bot_token=tok,
            chat_id=cid,
            cooldown_sec=cooldown,
            shelf_life_warn_hours=shelf_hrs,
            public_url=pub,
        )

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "configured": bool(self.bot_token.strip() and self.chat_id.strip()),
            "has_token": bool(self.bot_token.strip()),
            "token_masked": mask_token(self.bot_token),
            "chat_id": self.chat_id,
            "cooldown_sec": self.cooldown_sec,
            "notify_high_risk": self.notify_high_risk,
            "notify_shock_tilt": self.notify_shock_tilt,
            "notify_low_battery": self.notify_low_battery,
            "notify_simulated": self.notify_simulated,
            "shelf_life_warn_hours": self.shelf_life_warn_hours,
            "public_url": self.public_url,
        }


def load_telegram_config(config_path: Path = TELEGRAM_CONFIG_PATH) -> TelegramConfig:
    """Load config from env defaults overlaid with persisted JSON settings."""
    cfg = TelegramConfig.from_env()
    if config_path.is_file():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if "enabled" in data:
                    cfg.enabled = bool(data["enabled"])
                if data.get("bot_token"):
                    cfg.bot_token = str(data["bot_token"]).strip()
                if "chat_id" in data and data["chat_id"] is not None:
                    cfg.chat_id = str(data["chat_id"]).strip()
                if "cooldown_sec" in data and data["cooldown_sec"] is not None:
                    cfg.cooldown_sec = max(10, int(data["cooldown_sec"]))
                for flag in ("notify_high_risk", "notify_shock_tilt", "notify_low_battery", "notify_simulated"):
                    if flag in data:
                        setattr(cfg, flag, bool(data[flag]))
                if "shelf_life_warn_hours" in data and data["shelf_life_warn_hours"] is not None:
                    cfg.shelf_life_warn_hours = max(0.0, float(data["shelf_life_warn_hours"]))
                if "public_url" in data and data["public_url"] is not None:
                    cfg.public_url = str(data["public_url"]).strip()
        except Exception as exc:
            logger.warning("Could not read Telegram config %s: %s", config_path, exc)
    return cfg


def save_telegram_config(cfg: TelegramConfig, config_path: Path = TELEGRAM_CONFIG_PATH) -> Path:
    """Persist Telegram configuration atomically."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = config_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")
    os.replace(tmp_path, config_path)
    return config_path


class TelegramTransport:
    """HTTP transport wrapper over Telegram Bot API."""

    BASE_URL = "https://api.telegram.org"

    def __init__(self, timeout: float = 8.0) -> None:
        self.timeout = timeout

    def call(self, bot_token: str, method: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        tok = (bot_token or "").strip()
        if not tok:
            return {"ok": False, "description": "Telegram bot token is missing"}
        url = f"{self.BASE_URL}/bot{tok}/{method}"
        body = json.dumps(payload or {}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace") if exc.fp else str(exc)
            try:
                err_json = json.loads(raw)
                return {"ok": False, "error_code": exc.code, "description": err_json.get("description", raw)}
            except Exception:
                return {"ok": False, "error_code": exc.code, "description": raw}
        except Exception as exc:
            return {"ok": False, "description": str(exc)}

    def send_message(
        self,
        bot_token: str,
        chat_id: str,
        text: str,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
    ) -> Dict[str, Any]:
        return self.call(
            bot_token,
            "sendMessage",
            {
                "chat_id": str(chat_id).strip(),
                "text": text,
                "parse_mode": parse_mode,
                "disable_web_page_preview": disable_web_page_preview,
            },
        )

    def get_me(self, bot_token: str) -> Dict[str, Any]:
        return self.call(bot_token, "getMe", {})

    def get_updates(self, bot_token: str, offset: Optional[int] = None, timeout: int = 0) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"timeout": timeout, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        return self.call(bot_token, "getUpdates", payload)


def evaluate_triggers(
    document: Dict[str, Any],
    cfg: TelegramConfig,
    prev_stage: Optional[str] = None,
) -> List[Tuple[str, str, str]]:
    """Return list of (trigger_kind, severity, reason_line) for a processed reading."""
    triggers: List[Tuple[str, str, str]] = []
    fruit_key = normalize_fruit_type(document.get("fruit_type"))
    profile = get_profile(fruit_key)

    label = str(document.get("spoilage_label") or document.get("label") or "").upper()
    risk_level = str(document.get("risk_level") or "").upper()
    risk_score = document.get("risk_score")
    shelf_hours = document.get("shelf_life_hours")
    battery_pct = document.get("battery_pct")
    transit = document.get("transit") or {}

    if cfg.notify_high_risk:
        if label == "SPOILED" or risk_level == "CRITICAL":
            r_txt = f"{float(risk_score):.0f}%" if risk_score is not None else "CRITICAL"
            triggers.append(("risk_stage", "CRITICAL", f"Spoilage stage <b>{html.escape(label or 'CRITICAL')}</b> (Risk {r_txt})"))
        elif risk_level == "HIGH":
            r_txt = f"{float(risk_score):.0f}%" if risk_score is not None else "HIGH"
            triggers.append(("risk_stage", "URGENT", f"High spoilage risk (<b>{r_txt}</b>, stage {html.escape(label or 'RIPENING')})"))
        elif label == "RIPENING" and prev_stage == "FRESH":
            triggers.append(("risk_stage", "WARNING", "Stage transitioned from <b>FRESH → RIPENING</b>"))

    if cfg.notify_shock_tilt:
        shock_v = transit.get("live_shock_g", document.get("shock_g"))
        if shock_v is not None and float(shock_v) >= profile.severe_drop_g:
            triggers.append((
                "shock_drop",
                "CRITICAL",
                f"Severe impact shock <b>{float(shock_v):.2f}g</b> (limit {profile.severe_drop_g:.1f}g)",
            ))
        tilt_status = str(transit.get("tilt_status") or "").upper()
        if "INVERTED" in tilt_status:
            triggers.append(("tilt_hazard", "CRITICAL", f"Crate orientation: <b>{html.escape(tilt_status)}</b>"))
        elif "CRATE TILT HAZARD" in tilt_status:
            triggers.append(("tilt_hazard", "WARNING", f"Crate tilted dangerously: <b>{html.escape(tilt_status)}</b>"))

    if cfg.shelf_life_warn_hours > 0 and shelf_hours is not None:
        hrs = float(shelf_hours)
        if hrs <= cfg.shelf_life_warn_hours:
            sev = "URGENT" if hrs <= 12.0 else "WARNING"
            triggers.append(("low_shelf_life", sev, f"Remaining shelf life down to <b>{hrs:.1f}h</b>"))

    if cfg.notify_low_battery and battery_pct is not None and float(battery_pct) < 20.0:
        bat = float(battery_pct)
        sev = "URGENT" if bat < 10.0 else "WARNING"
        triggers.append(("low_battery", sev, f"Shared 2S pack low: <b>{bat:.0f}%</b>"))

    return triggers


def format_alert_message(
    document: Dict[str, Any],
    triggers: List[Tuple[str, str, str]],
    public_url: str = "",
) -> str:
    """Format a compact, readable Telegram HTML notification card."""
    fruit_key = normalize_fruit_type(document.get("fruit_type"))
    profile = get_profile(fruit_key)

    max_rank = max(SEVERITY_RANK.get(sev, 1) for _, sev, _ in triggers)
    top_sev = next((sev for _, sev, _ in triggers if SEVERITY_RANK.get(sev, 1) == max_rank), "WARNING")
    badge = SEVERITY_EMOJI.get(top_sev, "⚠️")

    nid = html.escape(str(document.get("node_id") or "BOX"))
    sid = html.escape(str(document.get("specimen_id") or nid))
    temp = document.get("temperature_c")
    hum = document.get("humidity_percent")
    gas = document.get("gas_raw")
    shelf_days = document.get("shelf_life_days")
    conn = html.escape(str(document.get("conn_type") or "sensor"))

    reasons = "\n".join(f"• {reason}" for _, _, reason in triggers)
    metrics_parts = []
    if temp is not None:
        metrics_parts.append(f"🌡 {float(temp):.1f}°C")
    if hum is not None:
        metrics_parts.append(f"💧 {float(hum):.0f}%")
    if gas is not None:
        metrics_parts.append(f"💨 MQ3 {int(round(float(gas)))}")
    if shelf_days is not None:
        metrics_parts.append(f"⏳ {float(shelf_days):.1f}d left")

    lines = [
        f"{badge} <b>FreshGuard {top_sev} Alert</b>",
        f"{profile.emoji} <b>{html.escape(profile.display_name)}</b> · <code>{nid}</code> (<code>{sid}</code>)",
        "",
        reasons,
        "",
        " | ".join(metrics_parts) if metrics_parts else f"Source: <code>{conn}</code>",
    ]
    if public_url.strip():
        clean_url = public_url.strip()
        if not clean_url.startswith(("http://", "https://")):
            clean_url = f"https://{clean_url}"
        lines.append(f'🔗 <a href="{html.escape(clean_url, quote=True)}">Open Live Dashboard</a>')
    return "\n".join(lines)


def format_fleet_summary(fleet_nodes: List[Dict[str, Any]], public_url: str = "") -> str:
    """Format a mobile-friendly fleet status message for Telegram /status & /fleet."""
    if not fleet_nodes:
        msg = "🧺 <b>FreshGuard Fleet Status</b>\nNo live crates have reported yet. Start hardware ingestion or the 5-fruit simulator."
        if public_url.strip():
            clean_url = public_url.strip() if public_url.strip().startswith("http") else f"https://{public_url.strip()}"
            msg += f'\n\n🔗 <a href="{html.escape(clean_url, quote=True)}">Open Dashboard</a>'
        return msg

    lines = [f"🧺 <b>FreshGuard Fleet ({len(fleet_nodes)} Active Crates)</b>", ""]
    for item in fleet_nodes[:10]:
        prof = get_profile(item.get("fruit_type"))
        nid = html.escape(str(item.get("node_id") or "BOX"))
        lbl = html.escape(str(item.get("label") or "—").upper())
        risk = item.get("risk_score")
        risk_s = f"{float(risk):.0f}%" if risk is not None else "—"
        shelf = item.get("shelf_life_days")
        shelf_s = f"{float(shelf):.1f}d" if shelf is not None else "—"
        temp = item.get("temperature_c")
        temp_s = f"{float(temp):.1f}°C" if temp is not None else "—"
        dot = "🔴" if lbl == "SPOILED" else "🟡" if lbl == "RIPENING" else "🟢"
        lines.append(f"{dot} {prof.emoji} <b>{nid} ({prof.display_name})</b>: <b>{lbl}</b> · Risk {risk_s} · {shelf_s} · {temp_s}")

    if public_url.strip():
        clean_url = public_url.strip() if public_url.strip().startswith("http") else f"https://{public_url.strip()}"
        lines.append(f'\n🔗 <a href="{html.escape(clean_url, quote=True)}">Open Live Dashboard</a>')
    return "\n".join(lines)


class TelegramAlertService:
    """Thread-safe service managing Telegram alert delivery, cooldowns, and bot commands."""

    def __init__(
        self,
        config_path: Path = TELEGRAM_CONFIG_PATH,
        transport: Optional[TelegramTransport] = None,
    ) -> None:
        self.config_path = config_path
        self.transport = transport or TelegramTransport()
        self._lock = threading.RLock()
        self._config = load_telegram_config(config_path)
        self._cooldowns: Dict[Tuple[str, str], Tuple[float, int]] = {}
        self._last_stage: Dict[str, str] = {}
        self._deliveries: Deque[Dict[str, Any]] = collections.deque(maxlen=30)
        self._send_queue: "queue.Queue[Tuple[str, str, str]]" = queue.Queue(maxsize=100)
        self._worker_started = False
        self._stop_event = threading.Event()
        self._poll_thread: Optional[threading.Thread] = None
        self._poll_offset: Optional[int] = None
        self._fleet_provider: Optional[Callable[[], List[Dict[str, Any]]]] = None

    def get_config(self, reload: bool = False) -> TelegramConfig:
        with self._lock:
            if reload:
                self._config = load_telegram_config(self.config_path)
            return TelegramConfig(**asdict(self._config))

    def update_config(self, updates: Dict[str, Any]) -> TelegramConfig:
        with self._lock:
            cfg = load_telegram_config(self.config_path)
            if "enabled" in updates and updates["enabled"] is not None:
                cfg.enabled = bool(updates["enabled"])
            tok = updates.get("bot_token")
            if tok is not None and str(tok).strip() and "..." not in str(tok):
                cfg.bot_token = str(tok).strip()
            if updates.get("clear_token"):
                cfg.bot_token = ""
            if "chat_id" in updates and updates["chat_id"] is not None:
                cfg.chat_id = str(updates["chat_id"]).strip()
            if "cooldown_sec" in updates and updates["cooldown_sec"] is not None:
                cfg.cooldown_sec = max(10, int(updates["cooldown_sec"]))
            if "shelf_life_warn_hours" in updates and updates["shelf_life_warn_hours"] is not None:
                cfg.shelf_life_warn_hours = max(0.0, float(updates["shelf_life_warn_hours"]))
            for flag in ("notify_high_risk", "notify_shock_tilt", "notify_low_battery", "notify_simulated"):
                if flag in updates and updates[flag] is not None:
                    setattr(cfg, flag, bool(updates[flag]))
            if "public_url" in updates and updates["public_url"] is not None:
                cfg.public_url = str(updates["public_url"]).strip()
            save_telegram_config(cfg, self.config_path)
            self._config = cfg
            return TelegramConfig(**asdict(cfg))

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker_started:
                return
            self._worker_started = True
            t = threading.Thread(target=self._delivery_worker, daemon=True, name="FreshGuardTelegramSender")
            t.start()

    def _delivery_worker(self) -> None:
        while not self._stop_event.is_set():
            try:
                sid, summary, text = self._send_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                cfg = self.get_config()
                if cfg.bot_token and cfg.chat_id:
                    res = self.transport.send_message(cfg.bot_token, cfg.chat_id, text)
                    self._record_delivery(sid, summary, bool(res.get("ok")), str(res.get("description") or "sent"))
            except Exception as exc:
                self._record_delivery(sid, summary, False, str(exc))
            finally:
                self._send_queue.task_done()

    def _record_delivery(self, specimen_id: str, summary: str, ok: bool, detail: str) -> None:
        with self._lock:
            self._deliveries.appendleft({
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "specimen_id": specimen_id,
                "summary": summary,
                "ok": ok,
                "detail": detail,
            })

    def notify_reading(self, document: Dict[str, Any], sync: bool = False) -> bool:
        """Evaluate triggers for a reading and queue/send a Telegram alert if due."""
        cfg = self.get_config(reload=True)
        if not cfg.enabled or not cfg.bot_token or not cfg.chat_id:
            return False

        conn = str(document.get("conn_type") or "").upper()
        src = str(document.get("source") or "").upper()
        is_sim = "SIM" in conn or "SIM" in src
        if is_sim and not cfg.notify_simulated:
            return False

        sid = str(document.get("specimen_id") or document.get("node_id") or "BOX")
        cur_stage = str(document.get("spoilage_label") or document.get("label") or "").upper()

        now_mono = time.monotonic()
        with self._lock:
            prev_stage = self._last_stage.get(sid)
            if cur_stage:
                self._last_stage[sid] = cur_stage
            triggers = evaluate_triggers(document, cfg, prev_stage=prev_stage)
            if not triggers:
                return False

            due: List[Tuple[str, str, str]] = []
            for kind, sev, reason in triggers:
                rank = SEVERITY_RANK.get(sev, 1)
                last = self._cooldowns.get((sid, kind))
                if last is None:
                    due.append((kind, sev, reason))
                else:
                    last_ts, last_rank = last
                    if (now_mono - last_ts) >= cfg.cooldown_sec or rank > last_rank:
                        due.append((kind, sev, reason))

            if not due:
                return False

            for kind, sev, _ in due:
                self._cooldowns[(sid, kind)] = (now_mono, SEVERITY_RANK.get(sev, 1))

        text = format_alert_message(document, due, public_url=cfg.public_url)
        summary = "; ".join(k for k, _, _ in due)
        if sync:
            res = self.transport.send_message(cfg.bot_token, cfg.chat_id, text)
            ok = bool(res.get("ok"))
            self._record_delivery(sid, summary, ok, str(res.get("description") or "sent"))
            return ok

        self._ensure_worker()
        try:
            self._send_queue.put_nowait((sid, summary, text))
            return True
        except queue.Full:
            logger.warning("Telegram queue full; dropping alert for %s", sid)
            return False

    def send_test_alert(self) -> Dict[str, Any]:
        cfg = self.get_config(reload=True)
        if not cfg.bot_token:
            return {"ok": False, "description": "Bot token not configured."}
        if not cfg.chat_id:
            return {"ok": False, "description": "Chat ID not configured. Send /start to your bot and click Auto-Detect."}
        pub_line = f'\n🔗 <a href="{html.escape(cfg.public_url, quote=True)}">Open FreshGuard</a>' if cfg.public_url else ""
        msg = (
            "✅ <b>FreshGuard Bot Connected!</b>\n"
            f"Alerts active: <b>{'YES' if cfg.enabled else 'PAUSED (test ping)'}</b> · Cooldown: {cfg.cooldown_sec}s\n"
            "Available commands: /status, /fleet, /alerts on, /alerts off"
            f"{pub_line}"
        )
        res = self.transport.send_message(cfg.bot_token, cfg.chat_id, msg)
        ok = bool(res.get("ok"))
        self._record_delivery("SYSTEM", "test_ping", ok, str(res.get("description") or "sent"))
        return res

    def detect_recent_chats(self, bot_token: Optional[str] = None) -> Dict[str, Any]:
        tok = (bot_token or "").strip()
        if not tok or "..." in tok:
            tok = self.get_config(reload=True).bot_token
        if not tok:
            return {"ok": False, "chats": [], "description": "Enter your BotFather token first."}
        me = self.transport.get_me(tok)
        updates = self.transport.get_updates(tok, timeout=0)
        if not updates.get("ok"):
            return {"ok": False, "chats": [], "description": updates.get("description", "Telegram API error"), "bot": me.get("result")}
        chats_by_id: Dict[str, Dict[str, Any]] = {}
        for upd in updates.get("result", []):
            msg = upd.get("message") or upd.get("edited_message") or {}
            chat = msg.get("chat") or {}
            cid = chat.get("id")
            if cid is not None:
                cid_str = str(cid)
                chats_by_id[cid_str] = {
                    "chat_id": cid_str,
                    "type": chat.get("type", "private"),
                    "name": chat.get("title") or " ".join(p for p in [chat.get("first_name"), chat.get("last_name")] if p) or "Unknown",
                    "username": chat.get("username") or "",
                    "last_text": (msg.get("text") or "")[:60],
                }
        return {
            "ok": True,
            "bot": me.get("result"),
            "chats": list(chats_by_id.values()),
            "description": "OK" if chats_by_id else "No recent messages found. Open your bot in Telegram and send /start, then try again.",
        }

    def handle_update(
        self,
        update: Dict[str, Any],
        fleet_provider: Optional[Callable[[], List[Dict[str, Any]]]] = None,
    ) -> Optional[str]:
        """Process one incoming Telegram Bot update (/start, /status, /fleet, /alerts on|off, /test)."""
        msg = update.get("message") or {}
        text = str(msg.get("text") or "").strip()
        chat = msg.get("chat") or {}
        cid = chat.get("id")
        if cid is None or not text.startswith("/"):
            return None

        cid_str = str(cid)
        cmd = text.split()[0].split("@")[0].lower()
        arg = text[len(text.split()[0]):].strip().lower()
        cfg = self.get_config(reload=True)
        is_owner = (not cfg.chat_id) or (cid_str == cfg.chat_id)

        reply: Optional[str] = None
        if cmd in ("/start", "/help"):
            auto_linked = False
            if cmd == "/start" and not cfg.chat_id:
                cfg = self.update_config({"chat_id": cid_str, "enabled": True})
                auto_linked = True
            link_line = (
                f"✅ <b>Auto-linked this chat</b> (<code>{html.escape(cid_str)}</code>) &amp; enabled alerts!\n\n"
                if auto_linked
                else f"Your Telegram Chat ID: <code>{html.escape(cid_str)}</code>\n\n"
            )
            reply = (
                "🧺 <b>FreshGuard IoT Bot</b>\n"
                f"{link_line}"
                "<b>Commands:</b>\n"
                "• /status or /fleet — Live produce &amp; crate summary\n"
                "• /alerts on | /alerts off — Toggle alert notifications\n"
                "• /test — Send a test ping"
            )
        elif cmd in ("/status", "/fleet"):
            provider = fleet_provider or self._fleet_provider
            nodes = provider() if provider else []
            reply = format_fleet_summary(nodes, public_url=cfg.public_url)
        elif cmd == "/alerts":
            if not is_owner:
                reply = "🔒 Only the configured owner chat can toggle alert state."
            elif arg in ("on", "enable", "1", "true"):
                self.update_config({"enabled": True, "chat_id": cfg.chat_id or cid_str})
                reply = "🔔 FreshGuard Telegram alerts are now <b>ENABLED</b>."
            elif arg in ("off", "disable", "0", "false"):
                self.update_config({"enabled": False})
                reply = "🔕 FreshGuard Telegram alerts are now <b>PAUSED</b>."
            else:
                reply = f"🔔 Alerts are currently <b>{'ENABLED' if cfg.enabled else 'PAUSED'}</b>. Use <code>/alerts on</code> or <code>/alerts off</code>."
        elif cmd == "/test":
            reply = "✅ <b>FreshGuard Bot Online!</b> Telemetry alerts are linked to this chat." if is_owner else "🔒 Unauthorized chat."

        if reply and cfg.bot_token:
            self.transport.send_message(cfg.bot_token, cid_str, reply)
        return reply

    def start_polling(self, fleet_provider: Optional[Callable[[], List[Dict[str, Any]]]] = None) -> None:
        self._fleet_provider = fleet_provider
        with self._lock:
            if self._poll_thread is not None and self._poll_thread.is_alive():
                return
            self._stop_event.clear()
            self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True, name="FreshGuardTelegramPoller")
            self._poll_thread.start()

    def stop_polling(self) -> None:
        self._stop_event.set()
        if self._poll_thread is not None and self._poll_thread.is_alive():
            self._poll_thread.join(timeout=2.0)

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            cfg = self.get_config(reload=True)
            if not cfg.bot_token:
                self._stop_event.wait(3.0)
                continue
            try:
                res = self.transport.get_updates(cfg.bot_token, offset=self._poll_offset, timeout=2)
                if res.get("ok"):
                    for upd in res.get("result", []):
                        uid = upd.get("update_id")
                        if uid is not None:
                            self._poll_offset = int(uid) + 1
                        self.handle_update(upd, fleet_provider=self._fleet_provider)
                else:
                    self._stop_event.wait(3.0)
            except Exception:
                self._stop_event.wait(3.0)
            self._stop_event.wait(0.8)

    def get_status(self) -> Dict[str, Any]:
        cfg = self.get_config(reload=True)
        with self._lock:
            return {
                **cfg.to_public_dict(),
                "polling_active": bool(self._poll_thread and self._poll_thread.is_alive()),
                "recent_deliveries": list(self._deliveries),
            }


_SERVICE: Optional[TelegramAlertService] = None
_SERVICE_LOCK = threading.Lock()


def get_service() -> TelegramAlertService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None:
            _SERVICE = TelegramAlertService()
        return _SERVICE


def reset_service_for_tests(service: Optional[TelegramAlertService] = None) -> None:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is not None:
            _SERVICE.stop_polling()
        _SERVICE = service
