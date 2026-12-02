"""Unit & smoke tests for FreshGuard banana/tomato/egg dashboard visuals and helpers."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

from src.produce_profiles import SUPPORTED_FRUITS
from src.ui_components import _build_fleet_card_html, _trace, build_entity_card_html, readout_card
from src.ui_fruits import (
    evaluate_environment_fit,
    format_duration_hours,
    fruit_svg,
    get_fruit_visual,
    harvest_emblem_svg,
    multi_fruit_background_layer,
)

ROOT = Path(__file__).resolve().parent.parent


def test_all_entities_have_distinct_visuals_and_valid_svgs():
    accents = set()
    for fruit in SUPPORTED_FRUITS:
        vis = get_fruit_visual(fruit)
        assert vis.key == fruit
        accents.add(vis.accent_hex)
        svg = fruit_svg(fruit, width=64)
        root = ET.fromstring(svg)
        assert root.tag.endswith("svg")
        assert "width:64px" in root.attrib.get("style", "")

    assert len(accents) == len(SUPPORTED_FRUITS)
    emblem = ET.fromstring(harvest_emblem_svg(48))
    assert emblem.tag.endswith("svg")

    backdrop = multi_fruit_background_layer()
    assert "fg-bg-flow" in backdrop
    assert backdrop.count("fg-bg-item") >= 5


def test_format_duration_hours_agreement():
    assert format_duration_hours(1.0) == "≈ 1 hour"
    assert format_duration_hours(0.8) == "≈ 1 hour"
    assert format_duration_hours(2.0) == "≈ 2 hours"
    assert format_duration_hours(24.0) == "≈ 24 hours"
    assert format_duration_hours(None) == ""


def test_evaluate_environment_fit_across_crops():
    tomato_fit = evaluate_environment_fit("tomato", temp_c=18.0, humidity_pct=85.0, shock_g=2.0, gas_ratio=1.1)
    egg_fit = evaluate_environment_fit("egg", temp_c=18.0, humidity_pct=85.0, shock_g=2.0, gas_ratio=2.3)
    tomato_bump = evaluate_environment_fit("tomato", temp_c=18.0, humidity_pct=70.0, shock_g=2.0, gas_ratio=1.1)
    tomato_safe = evaluate_environment_fit("tomato", temp_c=15.0, humidity_pct=85.0, shock_g=1.2, gas_ratio=1.0)

    assert tomato_fit["temp_tone"] == "lime"
    assert egg_fit["temp_tone"] in ("amber", "crimson")
    assert egg_fit["shock_tone"] == "crimson"
    assert tomato_bump["shock_tone"] == "amber"
    assert tomato_safe["shock_tone"] == "lime"
    assert tomato_safe["temp_tone"] == "lime"
    assert egg_fit["gas_tone"] == "crimson"


def test_entity_spotlight_cards():
    for fkey in SUPPORTED_FRUITS:
        crate = {"specimen_id": f"DEMO-{fkey.upper()}", "fruit_type": fkey, "label": "FRESH", "shelf_life_days": 3.2}
        live = build_entity_card_html(fkey, [crate], is_active=True)
        assert get_fruit_visual(fkey).category in live
        assert "<svg" in live and "3.2d" in live and "FRESH" in live and " active" in live
        empty = build_entity_card_html(fkey, [])
        assert "NO CRATE" in empty and " active" not in empty


def test_ui_components_render_cards_traces_and_theme_config():
    card_html = _build_fleet_card_html(
        {
            "node_id": "BOX-2",
            "specimen_id": "DEMO-EGG-02",
            "fruit_type": "egg",
            "label": "RIPENING",
            "conn_type": "SIM_4G",
            "battery_pct": 88.0,
            "risk_score": 47.0,
            "shelf_life_days": 2.4,
        },
        is_active=True,
    )
    assert "Egg" in card_html
    assert "BOX-2" in card_html
    assert "active" in card_html

    na_card = readout_card("MQ-3", None)
    assert "Unavailable" in na_card

    df = pd.DataFrame([
        {"timestamp": pd.Timestamp("2026-11-30 10:00"), "temperature_c": 24.0, "humidity_percent": 75.0, "gas_raw": 520.0, "shock_g": 1.0},
        {"timestamp": pd.Timestamp("2026-11-30 12:00"), "temperature_c": 26.5, "humidity_percent": 78.0, "gas_raw": 710.0, "shock_g": 2.3},
    ])
    fig = _trace(
        df,
        "temperature_c",
        "Temp",
        "#FF5B57",
        "°C",
        safe_band=(13.0, 20.0),
        threshold_lines=[(25.0, "Warn", "#C42F2B")],
    )
    assert len(fig.data) == 1

    cfg_path = ROOT / ".streamlit" / "config.toml"
    assert cfg_path.is_file()
    assert 'base = "light"' in cfg_path.read_text(encoding="utf-8")


def test_streamlit_dashboard_renders_without_exceptions():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=25)
    at.run()
    assert not at.exception
    tab_labels = {t.label for t in at.tabs}
    assert "📡 Live Fleet & Telemetry" in tab_labels
    assert "🧪 Simulator & AI Metrics" in tab_labels
    assert '📦 11" × 6" × 5" Dual-Box CAD & Wiring' in tab_labels
    assert any("Telegram Bot Notifications" in e.label for e in at.expander)
    css_txt = (ROOT / "assets" / "spore_watch.css").read_text(encoding="utf-8")
    assert "@media (max-width:768px)" in css_txt
    assert (ROOT / "deploy" / "cloudflare" / "Caddyfile").is_file()
