"""FreshGuard — Banana / Tomato / Egg Spoilage, Transit & Dual-Box Fleet Dashboard.

Run with:  streamlit run app.py  (or python start.py)
"""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src import ai_engine, predictor, telegram_notifier
from src import sensor_reader as SR
from src import ui_components as ui
from src import ui_theme as T
from src.config import API_PORT, DATA_DIR, DB_NAME, MONGO_URI, NODES_COLLECTION, READINGS_COLLECTION
from src.data_manager import save_dataset
from src.produce_profiles import SUPPORTED_FRUITS, get_profile, is_supported_entity, normalize_fruit_type
from src.simulator import CrateSimState, MultiFruitSimulator

st.set_page_config(
    page_title="FreshGuard — Banana · Tomato · Egg Spoilage Monitor",
    page_icon="🧺",
    layout="wide",
    initial_sidebar_state="collapsed",
)

SOURCE_MODES = {
    "all": "All Fleet (Live Hardware + Demo Showcase)",
    "demo": "Banana · Tomato · Egg Demo Showcase",
    "db": "Live Hardware / MongoDB Only",
}


@st.cache_data(show_spinner=False)
def build_demo_dataset(seed: int = T.DEMO_SEED, rows: int = T.DEMO_ROWS) -> pd.DataFrame:
    """Deterministic banana/tomato/egg in-memory demo fleet (never written to disk)."""
    crates = [
        CrateSimState("DEMO-BANANA-01", "BOX-1", "banana", baseline_mq3=480.0, baseline_mq135=455.0, ambient_temp_c=25.5, scenario="normal"),
        CrateSimState("DEMO-EGG-02", "BOX-2", "egg", baseline_mq3=470.0, baseline_mq135=480.0, ambient_temp_c=26.0, scenario="rough_transit"),
        CrateSimState("DEMO-TOMATO-03", "SIM-BOX-3", "tomato", baseline_mq3=465.0, baseline_mq135=495.0, ambient_temp_c=24.0, scenario="normal"),
    ]
    sim = MultiFruitSimulator(crates=crates, seed=seed)
    all_rows = []
    for _ in range(rows):
        tick = sim.step(dt_hours=2.0)
        for fr in tick["generated"]:
            fr["source"] = T.DATA_SOURCE
            fr["conn_type"] = "SIMULATED"
            all_rows.append(fr)
    df = pd.DataFrame(all_rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df


def _db():
    from pymongo import MongoClient

    return MongoClient(MONGO_URI, serverSelectionTimeoutMS=1500)[DB_NAME]


@st.cache_data(ttl=2, show_spinner=False)
def list_db_specimens() -> list[str]:
    """Specimen ids in MongoDB or Supabase, most recently updated first (prioritizing BOX-1 / BANANA-LIVE)."""
    try:
        raw_list = [
            d["_id"]
            for d in _db()[READINGS_COLLECTION].aggregate([
                {"$group": {"_id": "$specimen_id", "t": {"$max": "$timestamp"}}},
                {"$sort": {"t": -1}},
            ])
            if d.get("_id")
        ]
        for priority in ("BANANA-BOX-1", "BANANA-LIVE"):
            if priority in raw_list:
                raw_list.remove(priority)
                raw_list.insert(0, priority)
        if raw_list:
            return raw_list
    except Exception:
        pass

    try:
        from src.supabase_client import fetch_distinct_specimens, is_configured

        if is_configured():
            s_list = fetch_distinct_specimens()
            if s_list:
                return s_list
    except Exception:
        pass

    return []


def _summarize_df_card(sid: str, df: pd.DataFrame, default_conn: str = "DB") -> dict:
    pred = ai_engine.analyze_dataframe(df, specimen_id=sid)
    last = df.iloc[-1]
    raw_fruit = pred.get("fruit_type") if pred else last.get("fruit_type", "banana")
    return {
        "node_id": str(last.get("node_id", sid)),
        "specimen_id": sid,
        "fruit_type": normalize_fruit_type(str(raw_fruit) if pd.notna(raw_fruit) else None),
        "raw_fruit": last.get("fruit_type") if pd.notna(last.get("fruit_type")) else None,
        "conn_type": str(last.get("conn_type", default_conn)),
        "battery_pct": float(last["battery_pct"]) if "battery_pct" in last and pd.notna(last["battery_pct"]) else None,
        "temperature_c": float(last["temperature_c"]) if pd.notna(last.get("temperature_c")) else None,
        "humidity_percent": float(last["humidity_percent"]) if pd.notna(last.get("humidity_percent")) else None,
        "label": pred["label"] if pred else "—",
        "risk_score": pred["risk_score"] if pred else None,
        "shelf_life_days": pred["shelf_life_days"] if pred else None,
        "origin": "live_db" if last.get("source") == SR.SOURCE_LABEL or default_conn != "SIMULATED" else "demo",
    }


@st.cache_data(ttl=2, show_spinner=False)
def load_db_fleet() -> list[dict]:
    """Load hardware/MongoDB fleet summaries from FastAPI or MongoDB collections."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{API_PORT}/api/fleet", timeout=0.6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data.get("nodes"):
                return data["nodes"]
    except Exception:
        pass

    try:
        docs = list(_db()[NODES_COLLECTION].find({}, {"_id": 0}).sort("node_id", 1))
        if docs:
            return docs
    except Exception:
        pass

    cards = []
    for sid in list_db_specimens()[:5]:
        sdf = load_readings(sid)
        if not sdf.empty:
            cards.append(_summarize_df_card(sid, sdf, default_conn="USB/DB"))
    if cards:
        return cards

    try:
        from src.supabase_client import fetch_recent_readings, is_configured

        if is_configured():
            s_rows = fetch_recent_readings(limit=100)
            if s_rows:
                by_sid: dict[str, dict] = {}
                for r in s_rows:
                    sid = r.get("specimen_id")
                    if sid and sid not in by_sid:
                        by_sid[sid] = r
                for sid, r in by_sid.items():
                    cards.append({
                        "node_id": str(r.get("node_id") or sid),
                        "specimen_id": sid,
                        "fruit_type": normalize_fruit_type(r.get("fruit_type") or "banana"),
                        "raw_fruit": r.get("fruit_type"),
                        "conn_type": str(r.get("conn_type") or "wifi"),
                        "battery_pct": r.get("battery_pct"),
                        "temperature_c": r.get("temperature_c"),
                        "humidity_percent": r.get("humidity_percent"),
                        "label": r.get("risk_level") or "FRESH",
                        "risk_score": r.get("risk_score"),
                        "shelf_life_days": r.get("shelf_life_days"),
                        "origin": "supabase_cloud",
                    })
                return cards
    except Exception:
        pass

    return []


@st.cache_data(show_spinner=False)
def load_demo_fleet() -> list[dict]:
    demo_df = build_demo_dataset()
    cards = []
    for sid, grp in demo_df.groupby("specimen_id", sort=False):
        cards.append(_summarize_df_card(str(sid), grp, default_conn="SIMULATED"))
    return cards


def build_unified_fleet(source_mode: str = "all") -> list[dict]:
    """Combine live DB crates and demo physics showcase cleanly per selected mode."""
    demo_cards = load_demo_fleet()
    if source_mode == "demo":
        return demo_cards

    # Legacy crates of removed entities (mango/apple/strawberry rows) must not pose as banana.
    db_cards = [c for c in load_db_fleet() if is_supported_entity(c.get("raw_fruit", c.get("fruit_type")))]
    if source_mode == "db":
        return db_cards if db_cards else demo_cards

    # "all" mode: prioritize live DB crates, then backfill any missing produce types from demo showcase
    merged: list[dict] = []
    seen_sids: set[str] = set()
    covered_fruits: set[str] = set()

    for c in db_cards:
        sid = str(c.get("specimen_id", ""))
        fk = normalize_fruit_type(c.get("fruit_type"))
        if sid and sid not in seen_sids and fk not in covered_fruits:
            merged.append(c)
            seen_sids.add(sid)
            covered_fruits.add(fk)

    for c in demo_cards:
        sid = str(c.get("specimen_id", ""))
        fk = normalize_fruit_type(c.get("fruit_type"))
        if sid not in seen_sids and fk not in covered_fruits:
            merged.append(c)
            seen_sids.add(sid)
            covered_fruits.add(fk)

    # Fallback: include remaining items up to 5 if some slots are still free
    for c in demo_cards + db_cards:
        if len(merged) >= 5:
            break
        sid = str(c.get("specimen_id", ""))
        if sid and sid not in seen_sids:
            merged.append(c)
            seen_sids.add(sid)

    return merged


@st.cache_data(ttl=2, show_spinner=False)
def load_readings(specimen: str | None) -> pd.DataFrame:
    """Latest rows for the specimen from MongoDB or deterministic demo showcase."""
    demo_all = build_demo_dataset()
    if specimen and specimen in demo_all["specimen_id"].values:
        df = demo_all[demo_all["specimen_id"] == specimen].copy()
        df.attrs["origin"] = "in-memory demo physics showcase"
        return df

    try:
        rows = (
            list(_db()[READINGS_COLLECTION].find({"specimen_id": specimen}, {"_id": 0}).sort("timestamp", -1).limit(500))[::-1]
            if specimen
            else []
        )
        if rows:
            df = pd.DataFrame(rows)
            if "timestamp" in df:
                df["timestamp"] = pd.to_datetime(df["timestamp"])
            if "source" not in df:
                df["source"] = T.DATA_SOURCE
            df.attrs["origin"] = f"MongoDB {DB_NAME}.{READINGS_COLLECTION}"
            return df
    except Exception:
        pass

    try:
        from src.supabase_client import fetch_recent_readings, is_configured

        if is_configured() and specimen:
            s_rows = fetch_recent_readings(limit=500, specimen_id=specimen)
            if s_rows:
                s_rows = s_rows[::-1]
                df = pd.DataFrame(s_rows)
                if "created_at" in df:
                    df["timestamp"] = pd.to_datetime(df["created_at"])
                if "source" not in df:
                    df["source"] = "Supabase Cloud"
                df.attrs["origin"] = "Supabase Cloud Database"
                return df
    except Exception:
        pass

    first_sid = demo_all["specimen_id"].iloc[0]
    df = demo_all[demo_all["specimen_id"] == first_sid].copy()
    df.attrs["origin"] = "in-memory demo physics showcase"
    return df


def _activity_log(df: pd.DataFrame, started: datetime, live: bool, pred: dict | None, fruit_type: str) -> list[tuple[str, str, str, str]]:
    now = f"{started:%Y-%m-%d %H:%M:%S}"
    prof = get_profile(fruit_type)
    entries = [
        (now, "INFO", "cyan", f"Inspecting {prof.emoji} {prof.display_name} ({'LIVE HARDWARE' if live else 'SIMULATION'})."),
        (now, "INFO", "cyan", f"Loaded {len(df)} readings from {df.attrs.get('origin', 'unknown')}."),
    ]
    if pred:
        cal_txt = f"Calibrated R0={pred.get('baseline_mq3', 470):.0f}" if pred.get("calibrated") else "Nominal baseline (uncalibrated)"
        entries.append((now, "INFO", "cyan", f"Sensor baseline: {cal_txt}"))
        label = pred.get("label", "?")
        risk_lvl = pred.get("risk_level", "?")
        shelf = pred.get("shelf_life_days")
        entries.append((now, "AI", "lime", f"AI Engine: {label} · Risk {risk_lvl} · Remaining {shelf:.1f}d" if shelf is not None else f"AI Engine: {label}"))
        for alert in pred.get("alerts", [])[:3]:
            tone = "crimson" if alert["level"] in ("CRITICAL", "URGENT") else "amber" if alert["level"] == "WARNING" else "cyan"
            entries.append((now, alert["level"], tone, f"{alert['icon']} {alert['message']}"))
    return entries


def _post_api(path: str, payload: dict) -> tuple[bool, dict]:
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{API_PORT}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            return True, json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return False, {"error": str(exc)}


def _render_telegram_controls() -> None:
    svc = telegram_notifier.get_service()
    st_data = svc.get_status()
    badge = "ACTIVE" if (st_data["enabled"] and st_data["configured"]) else "SETUP NEEDED"

    with st.expander(f"📲 Telegram Bot Notifications ({badge})", expanded=False):
        if st_data["configured"]:
            st.caption(
                f"Bot token: `{st_data['token_masked']}` · Chat ID: `{st_data['chat_id']}` · "
                f"Alerts: **{'ON' if st_data['enabled'] else 'PAUSED'}**"
            )
        else:
            st.caption("Connect a `@BotFather` bot token and send `/start` from Telegram on your phone to auto-detect your Chat ID.")

        tc1, tc2 = st.columns(2)
        with tc1:
            enabled = st.checkbox("Enable Telegram Alerts", value=bool(st_data["enabled"]), key="tg_enabled")
            bot_token_in = st.text_input(
                "Telegram Bot Token (@BotFather)",
                value="",
                type="password",
                placeholder=st_data["token_masked"] or "123456789:AAH...",
                key="tg_token_in",
            )
            chat_id_in = st.text_input(
                "Target Chat ID",
                value=str(st_data["chat_id"] or ""),
                placeholder="Send /start to your bot, then tap Auto-Detect",
                key="tg_chat_id_in",
            )
            public_url_in = st.text_input(
                "Dashboard Link (Cloudflare / LAN)",
                value=str(st_data["public_url"] or "https://freshguard-abcdef-6474.vercel.app"),
                key="tg_public_url_in",
            )

        with tc2:
            notify_high_risk = st.checkbox("Spoiled / High-Risk & Ripening Transitions", value=bool(st_data["notify_high_risk"]), key="tg_n_risk")
            notify_shock_tilt = st.checkbox("Severe Drop Shock & Crate Tilt Hazards", value=bool(st_data["notify_shock_tilt"]), key="tg_n_shock")
            notify_low_battery = st.checkbox("Low Shared Battery (< 20%)", value=bool(st_data["notify_low_battery"]), key="tg_n_bat")
            notify_simulated = st.checkbox("Notify During Simulator Stream", value=bool(st_data["notify_simulated"]), key="tg_n_sim")
            n1, n2 = st.columns(2)
            with n1:
                shelf_hrs = st.number_input("Shelf-Life Warn (h)", min_value=0.0, max_value=240.0, value=float(st_data["shelf_life_warn_hours"]), step=2.0, key="tg_shelf_hrs")
            with n2:
                cooldown_s = st.number_input("Cooldown (sec)", min_value=10, max_value=86400, value=int(st_data["cooldown_sec"]), step=30, key="tg_cooldown")

        b1, b2, b3 = st.columns(3)
        with b1:
            if st.button("💾 Save Bot Settings", type="primary", width="stretch", key="tg_save_btn"):
                payload = {
                    "enabled": enabled,
                    "chat_id": chat_id_in.strip(),
                    "public_url": public_url_in.strip(),
                    "notify_high_risk": notify_high_risk,
                    "notify_shock_tilt": notify_shock_tilt,
                    "notify_low_battery": notify_low_battery,
                    "notify_simulated": notify_simulated,
                    "shelf_life_warn_hours": float(shelf_hrs),
                    "cooldown_sec": int(cooldown_s),
                }
                if bot_token_in.strip():
                    payload["bot_token"] = bot_token_in.strip()
                svc.update_config(payload)
                _post_api("/api/telegram/config", payload)
                st.success("Telegram alert settings saved.")

        with b2:
            if st.button("🔍 Auto-Detect Chat ID", width="stretch", key="tg_detect_btn"):
                res = svc.detect_recent_chats(bot_token_in.strip() or None)
                if res.get("ok") and res.get("chats"):
                    st.session_state["tg_detected_chats"] = res["chats"]
                    bot_user = (res.get("bot") or {}).get("username")
                    st.success(f"Found {len(res['chats'])} chat(s){f' on @{bot_user}' if bot_user else ''}.")
                else:
                    st.warning(res.get("description") or "No recent messages found.")

        with b3:
            if st.button("📤 Send Test Alert", width="stretch", key="tg_test_btn"):
                api_ok, api_res = _post_api("/api/telegram/test", {})
                res = api_res if api_ok else svc.send_test_alert()
                if res.get("ok"):
                    st.success("Test notification sent to Telegram!")
                else:
                    st.error(res.get("description") or res.get("error") or "Failed to send test alert.")

        detected = st.session_state.get("tg_detected_chats") or []
        if detected:
            for i, ch in enumerate(detected[:4]):
                label_ch = f"Use {ch['name']} ({ch['chat_id']})"
                if st.button(label_ch, key=f"tg_use_chat_{i}_{ch['chat_id']}"):
                    svc.update_config({"chat_id": ch["chat_id"], "enabled": True})
                    _post_api("/api/telegram/config", {"chat_id": ch["chat_id"], "enabled": True})
                    st.rerun()

        deliveries = st_data.get("recent_deliveries") or []
        if deliveries:
            st.caption("Recent Telegram deliveries:")
            for d in deliveries[:4]:
                mark = "✅" if d.get("ok") else "❌"
                st.text(f"{mark} {d.get('timestamp')} · {d.get('specimen_id')} ({d.get('summary')}) — {d.get('detail')}")


def _render_controls(df: pd.DataFrame, sid: str, node_id: str, current_fruit: str) -> None:
    with st.expander("Crate Controls: Fruit Assignment, Clean-Air Calibration & Ground-Truth Capture", expanded=False):
        c1, c2, c3 = st.columns(3)

        with c1:
            idx = list(SUPPORTED_FRUITS).index(current_fruit) if current_fruit in SUPPORTED_FRUITS else 0
            selected_fruit = st.selectbox(
                "Assigned Produce Entity",
                list(SUPPORTED_FRUITS),
                index=idx,
                format_func=lambda f: f"{get_profile(f).emoji} {get_profile(f).display_name}",
                key=f"fruit_sel_{sid}",
            )
            if st.button("Apply Fruit Profile", key=f"apply_fruit_{sid}"):
                ai_engine.set_node_calibration(node_id, fruit_type=selected_fruit)
                ai_engine.set_node_calibration(sid, fruit_type=selected_fruit)
                _post_api(f"/api/nodes/{node_id}/fruit", {"fruit_type": selected_fruit})
                st.cache_data.clear()
                st.success(f"Assigned {selected_fruit} to {node_id} / {sid}.")

        with c2:
            latest_mq3 = float(df.iloc[-1]["gas_raw"])
            latest_mq135 = float(df.iloc[-1]["gas_mq135"]) if "gas_mq135" in df.columns and pd.notna(df.iloc[-1]["gas_mq135"]) else None
            st.caption(f"Current clean-air sensor level: MQ-3 = {latest_mq3:.0f} ADC")
            if st.button("Calibrate Clean-Air Baseline (R0)", key=f"cal_btn_{sid}"):
                tail = df.tail(5)
                b3 = float(tail["gas_raw"].mean())
                b135 = float(tail["gas_mq135"].mean()) if "gas_mq135" in tail.columns and tail["gas_mq135"].notna().any() else latest_mq135
                ai_engine.set_node_calibration(node_id, baseline_mq3=b3, baseline_mq135=b135, fruit_type=selected_fruit)
                ai_engine.set_node_calibration(sid, baseline_mq3=b3, baseline_mq135=b135, fruit_type=selected_fruit)
                _post_api(f"/api/nodes/{node_id}/calibrate", {"baseline_mq3": b3, "baseline_mq135": b135, "fruit_type": selected_fruit})
                st.success(f"Saved R0={b3:.0f} ADC for {node_id} ({selected_fruit}).")

        with c3:
            obs_label = st.selectbox("Ground-Truth Label (for Retraining)", ["FRESH", "RIPENING", "SPOILED"], key=f"lbl_sel_{sid}")
            if st.button("Save Labeled Snapshot to data/raw/", key=f"save_lbl_{sid}"):
                snap = df.tail(20).copy()
                snap["fruit_type"] = selected_fruit
                snap["node_id"] = node_id
                snap["spoilage_label"] = obs_label
                snap["source"] = SR.SOURCE_LABEL
                if "sample_id" not in snap.columns:
                    snap["sample_id"] = [f"{sid}-{i:04d}" for i in range(len(snap))]
                dest = DATA_DIR / "raw" / f"{selected_fruit}_{sid}_{datetime.now():%Y%m%d_%H%M%S}.csv"
                res = save_dataset(snap, dest, origin="real")
                if res.saved:
                    st.success(f"Saved {len(snap)} labeled rows -> {dest.name}")
                else:
                    st.warning("Could not save snapshot: " + "; ".join(res.errors))


@st.fragment(run_every=2)
def dashboard(specimen: str | None, source_mode: str = "all") -> None:
    fleet = build_unified_fleet(source_mode)
    specimen = st.session_state.get("active_specimen") or specimen
    ui.render_entity_spotlight(fleet, active_specimen=specimen)
    ui.render_fleet_overview(fleet, active_specimen=specimen)

    # 1-click quick-inspect buttons cleanly synced below fleet cards
    if fleet:
        with st.container(key="fg_quick_pick"):
            bcols = st.columns(min(5, len(fleet)))
            for col, item in zip(bcols, fleet[:5]):
                sid_item = str(item.get("specimen_id", ""))
                prof = get_profile(item.get("fruit_type"))
                is_cur = sid_item == specimen
                btn_lbl = f"{'✓ ' if is_cur else ''}{prof.emoji} {prof.display_name} ({item.get('node_id', 'BOX')})"
                with col:
                    if st.button(
                        btn_lbl,
                        key=f"quick_pick_{sid_item}",
                        type="primary" if is_cur else "secondary",
                        width="stretch",
                    ):
                        st.session_state["active_specimen"] = sid_item
                        st.rerun(scope="app")

    df = load_readings(specimen)
    latest = df.iloc[-1]
    live = latest.get("source") == SR.SOURCE_LABEL
    sid = str(latest.get("specimen_id", specimen or T.SPECIMEN_ID))
    node_id = str(latest.get("node_id", "BOX-1"))

    # Respect user calibration override only when inspecting a non-showcase live crate,
    # or match fruit_type directly for simulated showcase crates
    cal = ai_engine.get_node_calibration(node_id, sid)
    raw_fruit = cal.get("fruit_type") or (latest.get("fruit_type") if pd.notna(latest.get("fruit_type")) else None)
    if sid.startswith("DEMO-") and pd.notna(latest.get("fruit_type")):
        raw_fruit = latest.get("fruit_type")
    fruit_type = normalize_fruit_type(str(raw_fruit) if raw_fruit else None)

    pred = predictor.predict(df, specimen_id=sid)
    last_ts = f"{pd.to_datetime(latest.timestamp):%Y-%m-%d %H:%M:%S}" + ("" if live else " (simulated)")

    ui.render_multi_fruit_matrix(
        fleet,
        active_fruit=fruit_type,
        env_temp=float(latest["temperature_c"]) if pd.notna(latest.get("temperature_c")) else None,
        env_humidity=float(latest["humidity_percent"]) if pd.notna(latest.get("humidity_percent")) else None,
    )

    _render_controls(df, sid, node_id, fruit_type)

    ui.render_hero(
        ui.SpecimenInfo(
            specimen_id=sid,
            experiment_id="EXP-LIVE-DUALBOX" if live else T.EXPERIMENT_ID,
            monitoring_status=f"LIVE · {node_id}" if live else f"SIM · {node_id}",
            observation_count=len(df),
            last_observation=last_ts,
            data_source=f"ESP32 Dual-Box ({latest.get('conn_type', 'USB')})" if live else T.DATA_SOURCE,
        ),
        fruit_type=fruit_type,
        latest=latest,
        pred=pred,
    )
    ui.render_readouts(latest, total=len(df), live=live, fruit_type=fruit_type, pred=pred)

    if pred:
        ui.render_ai_assessment(sid, pred, df, fruit_type=fruit_type)

    # Sequential 06 (Signal traces full-width) -> 07 (Observations + Export) -> 08 (Activity Log)
    ui.render_signal_trace(df, live=live, fruit_type=fruit_type, pred=pred)
    ui.render_observations(df, live=live, pred=pred)
    ui.render_activity(_activity_log(df, st.session_state.started_at, live, pred, fruit_type))


def _render_sim_and_model_tab() -> None:
    ui._render("""
    <div class="sw-panel">
      <div class="sw-title"><span class="idx">🧪</span>Entity Physics Simulator & v3 Model</div>
      <div class="sw-explain">
        Compare ripening & spoilage dynamics across <b>Banana, Tomato and Egg</b> with Q10 temperature acceleration, cellular blackout buffering, and 2S battery budgeting.
      </div>
    </div>
    """)

    s1, s2 = st.columns([1.05, 1.25])
    with s1:
        with st.container(key="fg_panel_sim_controls"):
            selected_fruits = st.multiselect(
                "Select Entities to Simulate",
                list(SUPPORTED_FRUITS),
                default=list(SUPPORTED_FRUITS),
                format_func=lambda f: f"{get_profile(f).emoji} {get_profile(f).display_name}",
            )
            ambient_temp = st.slider("Transit Ambient Temperature (°C)", min_value=2.0, max_value=36.0, value=25.0, step=0.5)
            outages = st.checkbox("Simulate Cellular SIM Dead-Zones (store-and-forward batching)", value=True)
            c_btn1, c_btn2 = st.columns(2)
            with c_btn1:
                if st.button("Start Live Fleet Stream", type="primary", width="stretch"):
                    ok, _ = _post_api("/api/simulation/start", {"fruits": selected_fruits or list(SUPPORTED_FRUITS), "simulate_outages": outages})
                    if ok:
                        st.success("Background fleet simulation started on FastAPI server!")
                    else:
                        from src.pipeline import IngestionHub

                        hub = IngestionHub()
                        sim = MultiFruitSimulator(
                            crates=[
                                CrateSimState(
                                    f"SIM-{f.upper()}-{i + 1:02d}",
                                    f"SIM-BOX-{i + 1}",
                                    f,
                                    ambient_temp_c=ambient_temp,
                                    scenario="rough_transit" if i % 2 else "normal",
                                )
                                for i, f in enumerate(selected_fruits or list(SUPPORTED_FRUITS))
                            ],
                            simulate_cellular_outages=outages,
                        )
                        for _ in range(18):
                            tick = sim.step(dt_hours=3.0)
                            if tick["transmitted"]:
                                hub.ingest_batch(tick["transmitted"])
                        st.cache_data.clear()
                        st.success("Streamed 18 accelerated steps across selected crates into MongoDB!")
            with c_btn2:
                if st.button("Stop Background Simulation", width="stretch"):
                    _post_api("/api/simulation/stop", {})
                    st.info("Sent simulation stop request.")

            # Instant interactive in-memory comparison curve
            chosen = selected_fruits or list(SUPPORTED_FRUITS)
            sim_preview = MultiFruitSimulator(
                crates=[
                    CrateSimState(f"PREV-{f.upper()}", f"BOX-{i+1}", f, ambient_temp_c=ambient_temp, scenario="normal")
                    for i, f in enumerate(chosen)
                ],
                seed=7,
            )
            preview_rows = []
            for step_idx in range(28):
                tick = sim_preview.step(dt_hours=4.0)
                for row in tick["generated"]:
                    row["elapsed_days"] = (step_idx + 1) * 4.0 / 24.0
                    preview_rows.append(row)
            prev_df = pd.DataFrame(preview_rows)

            if not prev_df.empty:
                st.caption(f"Live Physics Trajectory @ {ambient_temp:.1f}°C across selected crops:")
                fig = go.Figure()
                for f in chosen:
                    sub = prev_df[prev_df["fruit_type"] == f]
                    prof = get_profile(f)
                    vis = ui.get_fruit_visual(f)
                    fig.add_trace(
                        go.Scatter(
                            x=sub["elapsed_days"],
                            y=sub["gas_raw"],
                            mode="lines",
                            name=f"{prof.emoji} {prof.display_name}",
                            line=dict(color=vis.accent_hex, width=3),
                        )
                    )
                fig.update_layout(
                    height=260,
                    margin=dict(l=16, r=12, t=12, b=34),
                    paper_bgcolor=T.PANEL,
                    plot_bgcolor=T.PANEL,
                    font=dict(family="DM Sans, Segoe UI, sans-serif", color=T.INK, size=11),
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="center", x=0.5, font=dict(color=T.INK, size=10)),
                    xaxis=dict(title=dict(text="Simulated Transit Days", font=dict(color=T.INK, size=10)), gridcolor="#E4DCC8", tickfont=dict(color=T.INK), automargin=True),
                    yaxis=dict(title=dict(text="MQ-3 Gas (ADC)", font=dict(color=T.INK, size=10)), gridcolor="#E4DCC8", tickfont=dict(color=T.INK), automargin=True),
                )
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

    with s2:
        metrics_path = Path(__file__).parent / "outputs" / "training_metrics_v3.json"
        if metrics_path.is_file():
            m = json.loads(metrics_path.read_text(encoding="utf-8"))
            ui.render_sim_model_panel(m)
        else:
            st.warning("Training metrics file `outputs/training_metrics_v3.json` not found.")


def main() -> None:
    ui.inject_css()
    if "started_at" not in st.session_state:
        st.session_state.started_at = datetime.now().astimezone()
    if "source_mode" not in st.session_state:
        st.session_state.source_mode = "all"

    # Build fleet and resolve active specimen cleanly
    fleet = build_unified_fleet(st.session_state.source_mode)
    fleet_sids = [str(item["specimen_id"]) for item in fleet if item.get("specimen_id")]
    db_sids = list_db_specimens()
    demo_sids = list(dict.fromkeys(build_demo_dataset()["specimen_id"].astype(str).tolist()))

    if st.session_state.source_mode == "demo":
        selectable_sids = demo_sids
    elif st.session_state.source_mode == "db":
        selectable_sids = db_sids or demo_sids
    else:
        selectable_sids = list(dict.fromkeys(fleet_sids + db_sids + demo_sids))

    if "active_specimen" not in st.session_state or st.session_state.active_specimen not in selectable_sids:
        st.session_state.active_specimen = selectable_sids[0] if selectable_sids else None

    specimen = st.session_state.active_specimen
    live_hdr = False
    if specimen:
        sample_df = load_readings(specimen)
        live_hdr = not sample_df.empty and sample_df.iloc[-1].get("source") == SR.SOURCE_LABEL

    ui.render_header(live=live_hdr)

    # Clean labeled workspace selector bar
    sel_c1, sel_c2 = st.columns([1.4, 1.0])
    sid_meta = {str(item["specimen_id"]): item for item in fleet + load_db_fleet() + load_demo_fleet()}
    with sel_c1:
        if selectable_sids:
            cur_idx = selectable_sids.index(specimen) if specimen in selectable_sids else 0
            chosen = st.selectbox(
                "Inspect Crate / Produce Entity",
                selectable_sids,
                index=cur_idx,
                format_func=lambda s: (
                    f"{get_profile(sid_meta.get(s, {}).get('fruit_type')).emoji} "
                    f"{get_profile(sid_meta.get(s, {}).get('fruit_type')).display_name} · {s} "
                    f"[{str(sid_meta.get(s, {}).get('conn_type', 'SIM')).upper()}]"
                ),
            )
            if chosen != st.session_state.active_specimen:
                st.session_state.active_specimen = chosen
                st.rerun()
    with sel_c2:
        mode_keys = list(SOURCE_MODES.keys())
        cur_m_idx = mode_keys.index(st.session_state.source_mode)
        chosen_mode = st.selectbox(
            "Fleet View Scope",
            mode_keys,
            index=cur_m_idx,
            format_func=lambda k: SOURCE_MODES[k],
        )
        if chosen_mode != st.session_state.source_mode:
            st.session_state.source_mode = chosen_mode
            st.rerun()

    _render_telegram_controls()

    t_live, t_sim, t_cad = st.tabs([
        "📡 Live Fleet & Telemetry",
        "🧪 Simulator & AI Metrics",
        '📦 11" × 6" × 5" Dual-Box CAD & Wiring',
    ])
    with t_live:
        dashboard(st.session_state.active_specimen, st.session_state.source_mode)
    with t_sim:
        _render_sim_and_model_tab()
    with t_cad:
        ui.render_cad_preview()

    ui.footer_note()


main()
