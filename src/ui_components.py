"""FreshGuard — Banana / Tomato / Egg Spoilage, Transit & Dual-Box UI Components."""
from __future__ import annotations

import html
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Sequence

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src import ui_theme as T
from src.produce_profiles import SUPPORTED_FRUITS, get_profile, normalize_fruit_type
from src.ui_fruits import (
    evaluate_environment_fit,
    format_duration_hours,
    fruit_svg,
    get_fruit_visual,
    harvest_emblem_svg,
    multi_fruit_background_layer,
)

MULTI_FRUIT_DESCRIPTOR = "BANANA · TOMATO · EGG SPOILAGE & TRANSIT INTELLIGENCE"


# --------------------------------------------------------------------------- #
# HTML & tag helpers
# --------------------------------------------------------------------------- #
def _html(markup: str) -> str:
    """Strip indentation and blank lines so Markdown never treats HTML as code."""
    return "\n".join(line.strip() for line in markup.splitlines() if line.strip())


def _render(markup: str) -> None:
    st.markdown(_html(markup), unsafe_allow_html=True)


def _e(value: object) -> str:
    return html.escape(str(value))


def tag(text: str, tone: str = "", dot: bool = False, pulse: bool = False) -> str:
    """Small uppercase status chip. tone: lime | cyan | amber | crimson | ''."""
    d = f'<span class="dot{" pulse" if pulse else ""}"></span>' if dot else ""
    return f'<span class="sw-tag {tone}">{d}{_e(text)}</span>'


def panel(title: str, index: str, body: str, right_tag: str = "", anchor: str = "") -> str:
    right = f'<span class="tag">{right_tag}</span>' if right_tag else ""
    aid = f' id="{anchor}"' if anchor else ""
    return (
        f'<div class="sw-panel"{aid}><div class="sw-title"><span class="idx">{_e(index)}</span>'
        f"{_e(title)}{right}</div>{body}</div>"
    )


def inject_css() -> None:
    """Load unified light-editorial stylesheet, widget contrast fixes & subtle watermark."""
    css = T.CSS_PATH.read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
    st.markdown(
        """<style>
        .risk-gauge { text-align: center; padding: 0.35rem 0 0; }
        .risk-gauge .score { font-size: 2.65rem; font-weight: 800; font-family: 'Bricolage Grotesque', 'DM Sans', sans-serif; line-height: 1; }
        .risk-gauge .level { font-size: 0.95rem; font-weight: 700; text-transform: uppercase; margin-top: 0.25rem; }
        .risk-low { color: #0B7F74; }
        .risk-medium { color: #8A5F00; }
        .risk-high { color: #B85200; }
        .risk-critical { color: #C42F2B; }
        .shelf-life { text-align: center; padding: 0.65rem 0; }
        .shelf-life .days { font-size: 2.45rem; font-weight: 800; font-family: 'Bricolage Grotesque', 'DM Sans', sans-serif; color: #17140D; }
        .shelf-life .hours { font-size: 1.05rem; color: #5E584D; font-weight: 600; margin-top: 0.2rem; }
        .shelf-life .label { font-size: 0.78rem; color: #5E584D; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; }
        .prob-bar { display: flex; align-items: center; gap: 0.5rem; margin: 0.4rem 0; font-size: 0.84rem; color: #17140D; }
        .prob-bar .bar-label { width: 5.2rem; text-align: right; font-weight: 700; }
        .prob-bar .bar-track { flex: 1; height: 1.15rem; background: #EFE8D7; border: 1.5px solid #17140D; border-radius: 999px; overflow: hidden; }
        .prob-bar .bar-fill { height: 100%; border-radius: 999px; transition: width 0.5s ease; }
        .prob-bar .bar-pct { width: 3.3rem; font-weight: 800; text-align: right; }
        .alert-item { display: flex; gap: 0.45rem; padding: 0.48rem 0.65rem; margin: 0.3rem 0; border-radius: 0.5rem; font-size: 0.83rem; color: #17140D; font-weight: 500; }
        .alert-critical { background: rgba(255,91,87,0.14); border-left: 3.5px solid #FF5B57; }
        .alert-warning { background: rgba(255,140,0,0.13); border-left: 3.5px solid #FF8C00; }
        .alert-caution { background: rgba(255,197,49,0.16); border-left: 3.5px solid #FFC531; }
        .alert-info { background: rgba(18,179,164,0.11); border-left: 3.5px solid #12B3A4; }
        .alert-urgent { background: rgba(255,91,87,0.18); border-left: 3.5px solid #FF5B57; }
        .transit-metric { text-align: center; padding: 0.45rem 0; color: #17140D; }
        .transit-metric .val { font-size: 2.05rem; font-weight: 800; font-family: 'Bricolage Grotesque', 'DM Sans', sans-serif; color: #17140D; }
        .transit-metric .sub { font-size: 0.84rem; color: #4A453B; margin-top: 0.2rem; }
        .health-bar-row { margin: 0.45rem 0 0.65rem 0; }
        .health-bar-header { display: flex; justify-content: space-between; font-size: 0.82rem; font-weight: 700; margin-bottom: 0.22rem; color: #17140D; }
        .health-bar-track { height: 0.8rem; background: #EFE8D7; border: 1.5px solid #17140D; border-radius: 999px; overflow: hidden; }
        .health-bar-fill { height: 100%; border-radius: 999px; transition: width 0.5s ease; }
        .incident-feed { max-height: 150px; overflow-y: auto; padding-right: 0.3rem; }
        .incident-item { display: flex; justify-content: space-between; align-items: center; padding: 0.35rem 0.55rem; margin: 0.25rem 0; border-radius: 0.4rem; font-size: 0.81rem; background: #F5EFE2; border: 1px solid #DDD4BF; color: #17140D; }
        .stDownloadButton button, .stButton button {
          background: #FFFDF7 !important;
          color: #17140D !important;
          border: 2px solid #17140D !important;
          box-shadow: 3px 3px 0 #17140D !important;
          font-weight: 700 !important;
          border-radius: 10px !important;
          transition: transform .1s, background .12s !important;
        }
        .stButton button[kind="primary"] {
          background: #12B3A4 !important;
          color: #17140D !important;
        }
        .stDownloadButton button:hover, .stButton button:hover {
          background: #FFC531 !important;
          color: #17140D !important;
          transform: translate(-1px, -1px) !important;
        }
        </style>""",
        unsafe_allow_html=True,
    )
    _render(multi_fruit_background_layer())


# --------------------------------------------------------------------------- #
# Header
# --------------------------------------------------------------------------- #
def _utc_offset(now: datetime) -> str:
    off = now.utcoffset()
    mins = int(off.total_seconds() // 60) if off else 0
    sign = "+" if mins >= 0 else "-"
    return f"{sign}{abs(mins) // 60:02d}:{abs(mins) % 60:02d}"


def _clock_markup() -> str:
    now = datetime.now().astimezone()
    return (
        f'<div class="sw-hval">{now:%Y-%m-%d  %H:%M:%S}'
        f' <span style="color:var(--muted)">UTC{_utc_offset(now)}</span></div>'
    )


def render_header(live: bool = False) -> None:
    """Multi-fruit FreshGuard wordmark + section nav + honest status indicators."""
    clock = _clock_markup()
    _render(
        f"""
        <div class="sw-header">
          <div class="sw-brand">{harvest_emblem_svg(54)}<div>
            <div class="sw-wordmark">Fresh<span class="sw-mark">Guard</span></div>
            <div class="sw-descriptor">{_e(MULTI_FRUIT_DESCRIPTOR)}</div></div></div>
          <nav class="sw-nav" aria-label="Page sections">
            <a href="#sw-fleet">Fleet</a>
            <a href="#sw-entities">Entities</a>
            <a href="#sw-matrix">Matrix</a>
            <a href="#sw-specimen">Crate</a>
            <a href="#sw-assess">AI Risk</a>
            <a href="#sw-obs">Observations</a>
          </nav>
          <div class="sw-hstatus">
            <div class="sw-hcell"><span class="sw-label">Local time</span>{clock}</div>
            <div class="sw-hcell"><span class="sw-label">Data source</span>{tag("ESP32 live", "lime") if live else tag("Demo / Sim", "cyan")}</div>
            <div class="sw-demo-badge">{"LIVE" if live else "SIMULATED"}</div>
          </div>
        </div>
        """
    )


# --------------------------------------------------------------------------- #
# 00: Entity Spotlight — the three monitored entities, front and centre
# --------------------------------------------------------------------------- #
def _group_by_entity(fleet_items: Sequence[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {f: [] for f in SUPPORTED_FRUITS}
    for item in fleet_items:
        groups.setdefault(normalize_fruit_type(item.get("fruit_type")), []).append(item)
    return groups


def _stage_tone(label: str) -> str:
    return {"FRESH": "lime", "RIPENING": "amber", "SPOILED": "crimson"}.get(label, "cyan")


def build_entity_card_html(fkey: str, crates: Sequence[dict], is_active: bool = False) -> str:
    prof = get_profile(fkey)
    vis = get_fruit_visual(fkey)
    primary = crates[0] if crates else None
    if primary:
        lbl = str(primary.get("label") or "ACTIVE").upper()
        state = tag(lbl, _stage_tone(lbl), dot=True)
        shelf = primary.get("shelf_life_days")
        rem = f"{float(shelf):.1f}d" if shelf is not None and pd.notna(shelf) else "—"
    else:
        state, rem = tag("NO CRATE", "cyan"), "—"
    n = len(crates)
    return f"""
    <div class="fg-entity-card{' active' if is_active else ''}" style="--accent:{vis.accent_hex};--soft:{vis.soft_bg}">
      <div class="fg-entity-art">{fruit_svg(fkey, 96)}</div>
      <div class="fg-entity-head">
        <div class="fg-entity-name">{_e(prof.display_name)}</div>
        <span class="fg-entity-cat">{_e(vis.category)}</span>
      </div>
      <div class="fg-entity-tagline">{_e(vis.tagline)}</div>
      <div class="fg-entity-state">{state}</div>
      <div class="fg-entity-stats">
        <div><span class="sw-label">Shelf left</span><b>{rem}</b><span class="note"> / {prof.max_shelf_days:g}d</span></div>
        <div><span class="sw-label">Crates</span><b>{n}</b></div>
      </div>
      <div class="fg-entity-watch"><span class="sw-label">Watching</span>{_e(vis.monitoring_focus)}</div>
    </div>
    """


def render_entity_spotlight(fleet_items: Sequence[dict], active_specimen: Optional[str] = None) -> None:
    """Big Banana / Tomato / Egg cards: the page's centre of attraction, with 1-click inspect."""
    groups = _group_by_entity(fleet_items)
    active_fruit = next(
        (normalize_fruit_type(i.get("fruit_type")) for i in fleet_items if i.get("specimen_id") == active_specimen),
        None,
    )
    _render('<div id="sw-entities"></div>')
    cols = st.columns(len(SUPPORTED_FRUITS))
    for col, fkey in zip(cols, SUPPORTED_FRUITS):
        crates = groups.get(fkey, [])
        with col:
            _render(build_entity_card_html(fkey, crates, is_active=fkey == active_fruit))
            name = get_profile(fkey).display_name
            if st.button(
                f"Inspect {name}" if crates else "No crate yet",
                key=f"spot_{fkey}",
                disabled=not crates,
                type="primary" if fkey == active_fruit else "secondary",
                width="stretch",
            ):
                st.session_state["active_specimen"] = str(crates[0].get("specimen_id", ""))
                st.rerun(scope="app")


# --------------------------------------------------------------------------- #
# 01: Crate & Dual-Box Fleet Overview
# --------------------------------------------------------------------------- #
def _build_fleet_card_html(item: dict, is_active: bool) -> str:
    fruit_key = normalize_fruit_type(item.get("fruit_type"))
    prof = get_profile(fruit_key)
    vis = get_fruit_visual(fruit_key)

    lbl = str(item.get("label", "—")).upper()
    tone = "lime" if lbl == "FRESH" else "amber" if lbl == "RIPENING" else "crimson" if lbl == "SPOILED" else ""
    conn = str(item.get("conn_type", "usb")).upper()
    bat = item.get("battery_pct")
    bat_str = f"🔋 {bat:.0f}%" if bat is not None and pd.notna(bat) else "🔌 USB"
    risk = item.get("risk_score")
    risk_pct = max(0.0, min(100.0, float(risk))) if risk is not None and pd.notna(risk) else 0.0
    risk_str = f"{risk_pct:.0f}%" if risk is not None and pd.notna(risk) else "—"
    bar_color = "#FF5B57" if risk_pct > 70 else "#FFC531" if risk_pct > 40 else "#12B3A4"

    shelf = item.get("shelf_life_days")
    shelf_str = f"{float(shelf):.1f}d" if shelf is not None and pd.notna(shelf) else "—"

    node_id = str(item.get("node_id") or "BOX")
    sid = str(item.get("specimen_id") or node_id)
    active_cls = " active" if is_active else ""

    return f"""
    <div class="fg-fleet-card{active_cls}">
      <div class="fg-fleet-accent" style="background:{vis.accent_hex}"></div>
      <div class="fg-fleet-body">
        <div class="fg-fleet-top">
          <div class="fg-fleet-ident">
            {fruit_svg(fruit_key, width=25)}
            <span class="fg-node-name" title="{_e(node_id)}">{_e(node_id)}</span>
          </div>
          {tag(lbl, tone, dot=True)}
        </div>
        <div class="fg-spec-sub" title="{_e(prof.display_name)} · {_e(sid)}">{_e(prof.display_name)} · {_e(sid)}</div>
        <div class="fg-risk-bar"><i style="width:{risk_pct:.0f}%;background:{bar_color}"></i></div>
        <div class="fg-fleet-stats"><span>Risk: {risk_str}</span><span>Shelf: {shelf_str}</span></div>
        <div class="fg-fleet-foot"><span>{_e(conn)}</span><span>{_e(bat_str)}</span></div>
      </div>
    </div>
    """


def render_fleet_overview(fleet_items: Sequence[dict], active_specimen: Optional[str] = None) -> None:
    """Render uniform side-by-side status cards across hardware + multi-fruit crates."""
    if not fleet_items:
        return

    box_ids = {str(item.get("node_id", "")).upper() for item in fleet_items}
    dual_detected = any("BOX-1" in b for b in box_ids) and any("BOX-2" in b for b in box_ids)
    fruit_count = len({normalize_fruit_type(item.get("fruit_type")) for item in fleet_items})

    dual_banner = ""
    if dual_detected:
        dual_banner = (
            '<div class="fg-dualbox-bar">'
            '<span><b>🔗 Dual-Box Hardware Architecture Active:</b> BOX-1 Master (Shared ESP32 + SIM + 2S Li-ion) ↔ 8-Wire Umbilical ↔ BOX-2 Satellite</span>'
            f'<span>{tag(f"{fruit_count} Active Entities", "lime")}</span>'
            '</div>'
        )

    _render(f"""
    <div class="sw-panel" id="sw-fleet">
      <div class="sw-title"><span class="idx">01</span>Active Crate Fleet & Dual-Box Status
        <span class="tag">{tag(f"{len(fleet_items)} Crates · {fruit_count}/{len(SUPPORTED_FRUITS)} Entities", "cyan")}</span>
      </div>
      <div class="sw-explain" style="margin-bottom:0.15rem">
        Unified hardware (USB / Wi-Fi / 4G SIM) and physics-simulated crates monitored simultaneously with fruit-specific biochemistry profiles.
      </div>
      {dual_banner}
    </div>
    <div class="fg-mobile-hint">← Swipe horizontally across fleet cards →</div>
    """)

    # Render in rows of up to 5 equal-width cards
    items_list = list(fleet_items)[:10]
    for start in range(0, len(items_list), 5):
        chunk = items_list[start : start + 5]
        cols = st.columns(len(chunk))
        for col, item in zip(cols, chunk):
            is_active = item.get("specimen_id") == active_specimen
            with col:
                _render(_build_fleet_card_html(item, is_active))


# --------------------------------------------------------------------------- #
# 02: Entity Matrix & Comparison
# --------------------------------------------------------------------------- #
def render_multi_fruit_matrix(
    fleet_items: Sequence[dict],
    active_fruit: str = "banana",
    env_temp: Optional[float] = None,
    env_humidity: Optional[float] = None,
) -> None:
    """Compare every monitored entity side by side (live status + physiological targets)."""
    # Group fleet items by normalized fruit type
    by_fruit = _group_by_entity(fleet_items)

    active_key = normalize_fruit_type(active_fruit)
    _render(f"""
    <div class="sw-panel" id="sw-matrix">
      <div class="sw-title"><span class="idx">02</span>Entity Matrix & Cold-Chain Sensitivity
        <span class="tag">{tag("Banana · Tomato · Egg", "amber")}</span>
      </div>
      <div class="sw-explain">
        Each entity responds differently to the same crate temperature, humidity, VOC surge, and shock impacts. Active telemetry is paired with produce-specific thresholds below.
      </div>
    </div>
    """)

    left_col, right_col = st.columns([1.45, 1.0])

    # Left: entity comparison table inside neo-brutalist card
    rows_html = []
    bar_fruits = []
    bar_baseline = []
    bar_remaining = []
    bar_colors = []

    for fkey in SUPPORTED_FRUITS:
        prof = get_profile(fkey)
        vis = get_fruit_visual(fkey)
        matches = by_fruit.get(fkey, [])
        primary = matches[0] if matches else None

        # Use matched item metrics when available, otherwise evaluate profile fit against ambient crate env
        fit_t = primary.get("temperature_c") if primary and primary.get("temperature_c") is not None else env_temp
        fit_h = primary.get("humidity_percent") if primary and primary.get("humidity_percent") is not None else env_humidity
        fit = evaluate_environment_fit(fkey, temp_c=fit_t, humidity_pct=fit_h)

        if primary:
            lbl = str(primary.get("label", "ACTIVE")).upper()
            stage_tone = "lime" if lbl == "FRESH" else "amber" if lbl == "RIPENING" else "crimson" if lbl == "SPOILED" else "cyan"
            stage_html = tag(lbl, stage_tone, dot=True)
            shelf = primary.get("shelf_life_days")
            rem_days = float(shelf) if shelf is not None and pd.notna(shelf) else prof.max_shelf_days * 0.7
            src_txt = f"{primary.get('node_id', 'CRATE')}" + (f" (+{len(matches) - 1})" if len(matches) > 1 else "")
            status_color = "#12B3A4" if lbl == "FRESH" else "#FFC531" if lbl == "RIPENING" else "#FF5B57" if lbl == "SPOILED" else "#3AA0FF"
        else:
            stage_html = tag("PROFILE READY", "cyan")
            rem_days = prof.max_shelf_days
            src_txt = "No crate assigned"
            status_color = "#3AA0FF"

        t_lo, t_hi = prof.optimal_temp_c
        h_lo, h_hi = prof.optimal_humidity
        row_cls = ' class="is-active"' if fkey == active_key else ""
        rows_html.append(
            f"<tr{row_cls}>"
            f'<td><div style="display:flex;align-items:center;gap:0.45rem">{fruit_svg(fkey, 26)}'
            f'<div><b>{_e(prof.display_name)}</b><br><span style="font-size:0.71rem;color:#5E584D">{_e(src_txt)}</span></div></div></td>'
            f"<td>{stage_html}</td>"
            f'<td><span style="font-weight:700">{t_lo:g}–{t_hi:g}°C</span><br><span style="font-size:0.71rem">{tag(fit["temp_status"], fit["temp_tone"])}</span></td>'
            f'<td><b>{h_lo:g}–{h_hi:g}%</b></td>'
            f'<td><b>{prof.severe_drop_g:.1f}g</b><br><span style="font-size:0.71rem;color:#5E584D">{prof.shock_sensitivity:.2f}x</span></td>'
            f'<td><b>{rem_days:.1f}d</b> <span style="font-size:0.71rem;color:#5E584D">/ {prof.max_shelf_days:.1f}d</span></td>'
            f"</tr>"
        )

        bar_fruits.append(f"{prof.emoji} {prof.display_name}")
        bar_baseline.append(prof.max_shelf_days)
        bar_remaining.append(round(rem_days, 2))
        bar_colors.append(status_color)

    table_markup = (
        '<div class="sw-scroll"><table class="fg-matrix-table">'
        "<thead><tr><th>Produce</th><th>State</th><th>Temp Target & Fit</th><th>RH Band</th><th>Drop Limit</th><th>Est. / Max Life</th></tr></thead>"
        f'<tbody>{"".join(rows_html)}</tbody></table></div>'
    )

    with left_col:
        _render(f'<div class="sw-panel">{table_markup}</div>')

    with right_col:
        with st.container(key="fg_panel_matrix_chart"):
            _render('<div class="sw-title" style="margin-bottom:0.3rem"><span class="idx">📊</span>Shelf-Life Span by Crop (Days)</div>')
            fig = go.Figure()
            fig.add_trace(
                go.Bar(
                    y=bar_fruits[::-1],
                    x=bar_baseline[::-1],
                    name="25°C Nominal",
                    orientation="h",
                    marker=dict(color="#E4DCC8", line=dict(color=T.INK, width=1.5)),
                    hovertemplate="%{y}<br>Baseline @ 25°C: %{x:.1f} days<extra></extra>",
                )
            )
            rem_rev = bar_remaining[::-1]
            fig.add_trace(
                go.Bar(
                    y=bar_fruits[::-1],
                    x=rem_rev,
                    name="Est. Remaining (Color = Stage)",
                    orientation="h",
                    marker=dict(color=bar_colors[::-1], line=dict(color=T.INK, width=1.5)),
                    text=[f"{v:.1f}d" for v in rem_rev],
                    textposition="outside",
                    textfont=dict(color=T.INK, size=10),
                    hovertemplate="%{y}<br>Estimated Remaining: %{x:.1f} days<extra></extra>",
                )
            )
            max_x = max(bar_baseline) * 1.18 if bar_baseline else 16.0
            fig.update_layout(
                barmode="overlay",
                height=282,
                margin=dict(l=8, r=26, t=8, b=32),
                paper_bgcolor=T.PANEL,
                plot_bgcolor=T.PANEL,
                font=dict(family="DM Sans, Segoe UI, sans-serif", color=T.INK, size=11),
                legend=dict(
                    orientation="h",
                    yanchor="bottom",
                    y=1.01,
                    xanchor="right",
                    x=1.0,
                    font=dict(color=T.INK, size=10),
                ),
                xaxis=dict(
                    title=dict(text="Days", font=dict(color=T.INK, size=10)),
                    range=[0, max_x],
                    tickfont=dict(color=T.INK),
                    gridcolor="#E4DCC8",
                    linecolor=T.INK,
                ),
                yaxis=dict(tickfont=dict(color=T.INK, size=11), linecolor=T.INK, automargin=True),
            )
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


# --------------------------------------------------------------------------- #
# 03: Hero + Target Strip + Sensor Readouts
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class SpecimenInfo:
    specimen_id: str
    experiment_id: str
    monitoring_status: str
    observation_count: int
    last_observation: Optional[str]
    data_source: str


def render_hero(
    info: SpecimenInfo,
    fruit_type: str = "banana",
    latest: Optional[pd.Series] = None,
    pred: Optional[dict] = None,
) -> None:
    profile = get_profile(fruit_type)
    vis = get_fruit_visual(fruit_type)
    last = _e(info.last_observation) if info.last_observation else "UNAVAILABLE"
    prefix, _, num = info.specimen_id.rpartition("-")
    if not prefix:
        prefix, num = info.specimen_id, "LIVE"

    temp_v = float(latest["temperature_c"]) if latest is not None and pd.notna(latest.get("temperature_c")) else None
    hum_v = float(latest["humidity_percent"]) if latest is not None and pd.notna(latest.get("humidity_percent")) else None
    shock_v = float(latest["shock_g"]) if latest is not None and "shock_g" in latest and pd.notna(latest.get("shock_g")) else None
    gas_ratio = pred.get("gas_mq3_norm") if pred else None
    fit = evaluate_environment_fit(fruit_type, temp_c=temp_v, humidity_pct=hum_v, shock_g=shock_v, gas_ratio=gas_ratio)

    t_lo, t_hi = profile.optimal_temp_c
    h_lo, h_hi = profile.optimal_humidity

    _render(
        f"""
        <div class="sw-panel" id="sw-specimen">
          <div class="sw-hero">
            <div class="sw-hero-left">
              <div>
                <div style="display:flex;gap:.45rem;flex-wrap:wrap;align-items:center">
                  <span class="sw-label">03 · Inspected Crate</span>
                  {tag(f"{profile.emoji} {profile.display_name}", vis.badge_tone)}
                  {tag(info.monitoring_status, "amber" if "DEMO" in info.monitoring_status or "SIM" in info.monitoring_status else "lime", dot=True, pulse=True)}
                </div>
                <div class="sw-h1">Produce doesn&rsquo;t spoil in <span class="sw-mark">silence.</span></div>
                <div class="sw-hero-id">{_e(prefix)}-<span>{_e(num)}</span></div>
                <div class="sw-hero-exp">EXPERIMENT // {_e(info.experiment_id)} &middot; {_e(profile.respiration_type.upper())} ({profile.max_shelf_days:.1f}d @ 25°C)</div>
                <div class="sw-explain" style="margin-top:.55rem;max-width:36rem">
                  <b>{_e(profile.display_name)} physiology:</b> {_e(vis.tagline)}. Primary guard: <b>{_e(vis.monitoring_focus)}</b>.
                </div>
                <div class="fg-target-strip">
                  {tag(f"Temp: {fit['temp_status']}", fit["temp_tone"])}
                  {tag(f"Humidity: {fit['rh_status']}", fit["rh_tone"])}
                  {tag(fit["shock_status"], fit["shock_tone"])}
                  {tag(f"Gas: {fit['gas_status']}", fit["gas_tone"])}
                </div>
              </div>
              <div class="sw-meta">
                <div><span class="sw-label">Optimal Environment</span><div class="v">{t_lo:g}–{t_hi:g}°C &middot; {h_lo:g}–{h_hi:g}% RH</div></div>
                <div><span class="sw-label">Data source</span><div class="v">{_e(info.data_source)}</div></div>
                <div><span class="sw-label">Observation count</span><div class="v">{info.observation_count:,}</div></div>
                <div><span class="sw-label">Last observation</span><div class="v">{last}</div></div>
              </div>
            </div>
            <div class="sw-hero-art" style="background:{vis.blob_bg}">
              {fruit_svg(fruit_type, width=190)}
              <div class="sw-sim-note">{tag(f"{profile.emoji} {profile.display_name} · Q10={profile.q10_factor:.1f}", "")}</div>
            </div>
          </div>
        </div>
        """
    )


def readout_card(
    label: str,
    value: Optional[float | int],
    unit: str = "",
    note: str = "",
    decimals: int = 0,
    fill: Optional[float] = None,
    tone: str = "",
    demo: bool = True,
) -> str:
    """One large monospace sensor readout card with bounded bar indicator."""
    if value is None or pd.isna(value):
        val = '<div class="val na">— — —</div>'
        state = tag("Unavailable", "amber")
    else:
        u = f"<small>{_e(unit)}</small>" if unit else ""
        val = f'<div class="val">{float(value):,.{decimals}f}{u}</div>'
        state = tag("Measured", "lime", dot=True) if not demo else tag("Simulated", "cyan", dot=True)
    bar = (
        f'<div class="bar"><i style="width:{max(0, min(100, float(fill))):.0f}%"></i></div>'
        if fill is not None and value is not None and pd.notna(value)
        else '<div class="bar"></div>'
    )
    return (
        f'<div class="sw-panel sw-readout {tone}"><div style="display:flex;justify-content:space-between;gap:.5rem">'
        f'<span class="sw-label">{_e(label)}</span></div>{val}{bar}'
        f'<div class="foot"><span class="note">{_e(note)}</span>{state}</div></div>'
    )


def _has(latest, key) -> bool:
    return latest is not None and key in latest and pd.notna(latest[key])


def _render_extra_sensors(latest: Optional[pd.Series], demo: bool) -> None:
    """Second MQ-3 (tomato), TCS colour/lux and load-cell weight - shown only when the node reports them."""
    cards = []
    if _has(latest, "gas_mq3_b"):
        v = float(latest["gas_mq3_b"])
        cards.append(readout_card("MQ-3 #2 · Tomato bay", v, "ADC", "ethanol / VOC, 2nd compartment", 0, v / 4095 * 100, "lime", demo))
    if _has(latest, "lux"):
        v = float(latest["lux"])
        cards.append(readout_card("Light · TCS", v, "lux", "peel illumination", 1, min(100.0, v / 1000 * 100), "mustard", demo))
    if _has(latest, "weight_g"):
        v = float(latest["weight_g"])
        cards.append(readout_card("Weight · HX711", v, "g", "load cell (tared at boot)", 1, None, "sky", demo))
    swatch = None
    if all(_has(latest, k) for k in ("color_r", "color_g", "color_b", "color_c")) and float(latest["color_c"]) > 0:
        c = float(latest["color_c"])
        rgb = [max(0, min(255, int(float(latest[k]) / c * 255))) for k in ("color_r", "color_g", "color_b")]
        swatch = rgb
    if not cards and swatch is None:
        return
    cols = st.columns(len(cards) + (1 if swatch else 0))
    for col, card in zip(cols, cards):
        with col:
            _render(card)
    if swatch:
        with cols[-1]:
            st.markdown(
                f'<div class="sw-panel sw-readout"><span class="sw-label">Peel colour · TCS</span>'
                f'<div style="height:54px;border:2px solid #17140D;border-radius:12px;margin:.5rem 0;'
                f'background:rgb({swatch[0]},{swatch[1]},{swatch[2]})"></div>'
                f'<div class="foot"><span class="note">R{int(latest["color_r"])} G{int(latest["color_g"])} B{int(latest["color_b"])} · clear {int(latest["color_c"])}</span></div></div>',
                unsafe_allow_html=True,
            )


def render_readouts(
    latest: Optional[pd.Series],
    total: int,
    live: bool = False,
    fruit_type: str = "banana",
    pred: Optional[dict] = None,
) -> None:
    has_mq135 = latest is not None and "gas_mq135" in latest and pd.notna(latest["gas_mq135"])
    cols = st.columns(5 if has_mq135 else 4)
    mq = mq135 = temp = hum = None
    if latest is not None:
        mq, temp, hum = latest["gas_raw"], latest["temperature_c"], latest["humidity_percent"]
        if has_mq135:
            mq135 = latest["gas_mq135"]
    fit = evaluate_environment_fit(
        fruit_type,
        temp_c=float(temp) if temp is not None and pd.notna(temp) else None,
        humidity_pct=float(hum) if hum is not None and pd.notna(hum) else None,
        gas_ratio=pred.get("gas_mq3_norm") if pred else None,
    )
    demo = not live
    mq_note = f"{fit['gas_status']}" if pred and pred.get("gas_mq3_norm") else "12-bit ESP32 ADC"
    cards = [readout_card("MQ-3 · Ethanol/VOC", mq, "ADC", mq_note, 0, (float(mq) / 4095 * 100) if mq is not None else None, "lime", demo)]
    if has_mq135:
        ratio135 = pred.get("gas_mq135_norm") if pred else None
        mq135_note = f"{ratio135:.2f}x R0 baseline" if ratio135 else "Dual-gas CO2/NH3"
        cards.append(readout_card("MQ-135 · Broad VOC/CO2", mq135, "ADC", mq135_note, 0, (float(mq135) / 4095 * 100) if mq135 is not None else None, "cyan", demo))
    cards.extend([
        readout_card("Temperature", temp, "°C", fit["temp_delta"], 1, (float(temp) / 50 * 100) if temp is not None else None, "coral", demo),
        readout_card("Relative humidity", hum, "% RH", fit["rh_delta"], 1, float(hum) if hum is not None else None, "sky", demo),
        readout_card("Total observations", total, "", f"{fit['display_name']} log", 0, None, "mustard", demo),
    ])
    for col, card in zip(cols, cards):
        with col:
            _render(card)
    _render_extra_sensors(latest, demo)


# --------------------------------------------------------------------------- #
# 04: AI Assessment + Integrated Gauge + Probabilities + Alerts + Trend
# --------------------------------------------------------------------------- #
def _risk_color_class(level: str) -> str:
    return {"LOW": "risk-low", "MEDIUM": "risk-medium", "HIGH": "risk-high", "CRITICAL": "risk-critical"}.get(level, "risk-medium")


def _prob_bar_color(label: str) -> str:
    return {"FRESH": "#12B3A4", "RIPENING": "#FFC531", "SPOILED": "#FF5B57"}.get(label, "#6F6A60")


def _alert_class(level: str) -> str:
    return {"CRITICAL": "alert-critical", "URGENT": "alert-urgent", "WARNING": "alert-warning", "CAUTION": "alert-caution"}.get(level, "alert-info")


def render_ai_assessment(
    specimen_id: str,
    pred: dict,
    df: pd.DataFrame,
    fruit_type: str = "banana",
) -> None:
    """AI assessment with integrated gauge container, fruit shelf comparison & alerts."""
    profile = get_profile(fruit_type)
    label = str(pred.get("label", "UNKNOWN")).upper()
    confidence = float(pred.get("confidence") or 0.0)
    risk_score = float(pred.get("risk_score") or 0.0)
    risk_level = pred.get("risk_level", "LOW")
    risk_emoji = pred.get("risk_emoji", "")
    shelf_days = pred.get("shelf_life_days")
    shelf_hours = pred.get("shelf_life_hours")
    probabilities = pred.get("probabilities", {})
    trend = pred.get("trend", {})
    alerts = pred.get("alerts", [])
    model_source = pred.get("model_source", "unknown")

    banner_cls = "fresh" if label == "FRESH" else "ripening" if label == "RIPENING" else "spoiled"
    _render(f"""
    <div class="sw-panel" id="sw-assess">
      <div class="sw-title"><span class="idx">04</span>AI Freshness Assessment ({_e(profile.display_name)})
        <span class="tag">{tag(f"{model_source}", "lime", dot=True)}</span>
      </div>
      <div class="sw-assess {banner_cls}">
        <div class="big">{risk_emoji} {_e(label)} &middot; {_e(profile.emoji)} {_e(profile.display_name)}</div>
        <div class="sub">Confidence: {confidence:.0%} &middot; Risk Index: {risk_score:.0f}% ({_e(risk_level)}) &middot; Baseline @ 25°C: {profile.max_shelf_days:.1f} days</div>
      </div>
    </div>
    """)

    c1, c2, c3, c4 = st.columns([1.05, 0.95, 1.25, 1.25])

    with c1:
        with st.container(key="fg_panel_risk_gauge"):
            rc = _risk_color_class(risk_level)
            _render(f"""
            <div class="sw-title" style="margin-bottom:0.2rem"><span class="idx">▲</span>Spoilage Risk</div>
            <div class="risk-gauge">
              <div class="score {rc}">{risk_score:.0f}<small style="font-size:1.3rem">%</small></div>
              <div class="level {rc}">{risk_emoji} {_e(risk_level)}</div>
            </div>
            """)
            fig = go.Figure(go.Indicator(
                mode="gauge",
                value=risk_score,
                domain={"x": [0, 1], "y": [0, 0.84]},
                gauge={
                    "axis": {"range": [0, 100], "tickwidth": 1.5, "tickcolor": T.INK, "tickvals": [0, 25, 50, 75, 100], "tickfont": {"color": T.INK, "size": 10}},
                    "bar": {"color": "#FF5B57" if risk_score > 70 else "#FFC531" if risk_score > 40 else "#12B3A4"},
                    "bgcolor": "#EFE8D7",
                    "borderwidth": 1.5,
                    "bordercolor": T.INK,
                    "steps": [
                        {"range": [0, 25], "color": "rgba(18,179,164,0.18)"},
                        {"range": [25, 55], "color": "rgba(255,197,49,0.22)"},
                        {"range": [55, 80], "color": "rgba(255,140,0,0.22)"},
                        {"range": [80, 100], "color": "rgba(255,91,87,0.22)"},
                    ],
                    "threshold": {"line": {"color": T.INK, "width": 3}, "thickness": 0.85, "value": risk_score},
                },
            ))
            fig.update_layout(
                height=142,
                margin=dict(l=24, r=24, t=18, b=4),
                paper_bgcolor=T.PANEL,
                font=dict(family="DM Sans, sans-serif", color=T.INK),
            )
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

    with c2:
        if shelf_days is not None:
            days_str = f"{float(shelf_days):.1f}"
            hours_str = format_duration_hours(float(shelf_hours) if shelf_hours is not None else float(shelf_days) * 24.0)
            pct_remaining = max(0.0, min(100.0, (float(shelf_days) / max(0.5, profile.max_shelf_days)) * 100.0))
            if shelf_days < 0.5:
                urgency = tag("URGENT", "crimson", dot=True, pulse=True)
            elif shelf_days < 1.5:
                urgency = tag("LOW SHELF LIFE", "amber", dot=True)
            elif shelf_days < 3.0:
                urgency = tag("MODERATE", "cyan")
            else:
                urgency = tag("GOOD", "lime")
        else:
            days_str = "—"
            hours_str = ""
            pct_remaining = 0.0
            urgency = tag("Unavailable", "amber")

        _render(f"""
        <div class="sw-panel">
          <div class="sw-title"><span class="idx">⏱</span>Shelf Life</div>
          <div class="shelf-life">
            <div class="label">Estimated remaining</div>
            <div class="days">{days_str} <small style="font-size:1.15rem">days</small></div>
            <div class="hours">{_e(hours_str)}</div>
            <div style="margin:0.55rem 0">{urgency}</div>
            <div class="sw-label" style="margin-top:0.45rem">{pct_remaining:.0f}% of {profile.max_shelf_days:.1f}d {_e(profile.display_name)} nominal</div>
          </div>
        </div>
        """)

    with c3:
        prob_bars = ""
        for cls in ["FRESH", "RIPENING", "SPOILED"]:
            p = float(probabilities.get(cls, 0.0))
            pct = f"{p:.0%}"
            color = _prob_bar_color(cls)
            width = max(2.0, p * 100.0)
            prob_bars += f"""
            <div class="prob-bar">
              <span class="bar-label">{cls}</span>
              <div class="bar-track"><div class="bar-fill" style="width:{width:.0f}%;background:{color}"></div></div>
              <span class="bar-pct">{pct}</span>
            </div>
            """

        _render(f"""
        <div class="sw-panel">
          <div class="sw-title"><span class="idx">📊</span>Class Probabilities</div>
          <div style="padding:0.4rem 0">{prob_bars}</div>
          <div class="sw-label" style="margin-top:0.55rem">Model confidence: {confidence:.1%} &middot; Ripens ≥ {profile.ripening_ratio_thresh:.2f}x R0</div>
        </div>
        """)

    with c4:
        if alerts:
            alert_html = "".join(
                f'<div class="alert-item {_alert_class(a["level"])}">{a["icon"]} <span>{_e(a["message"])}</span></div>'
                for a in alerts[:4]
            )
        else:
            alert_html = '<div class="sw-label" style="padding:1.4rem 0;text-align:center">All physiological thresholds clear</div>'

        _render(f"""
        <div class="sw-panel">
          <div class="sw-title"><span class="idx">🔔</span>Alerts & Warnings</div>
          {alert_html}
        </div>
        """)

    if trend and trend.get("samples", 0) > 1:
        t1, t2, t3, t4 = st.columns(4)
        with t1:
            _render(f"""<div class="sw-panel sw-readout">
              <span class="sw-label">Gas Trend</span>
              <div class="val" style="font-size:1.35rem">{_e(trend.get('gas_trend', '—'))}</div>
              <div class="foot"><span class="note">Rate: {trend.get('gas_rate', 0):+.1f}/reading</span>{tag("Tracked", "lime", dot=True)}</div>
            </div>""")
        with t2:
            _render(f"""<div class="sw-panel sw-readout">
              <span class="sw-label">Gas Average</span>
              <div class="val" style="font-size:1.35rem">{trend.get('gas_avg', 0):.0f} <small>ADC</small></div>
              <div class="foot"><span class="note">Range: {trend.get('gas_min', 0)}–{trend.get('gas_max', 0)}</span></div>
            </div>""")
        with t3:
            _render(f"""<div class="sw-panel sw-readout">
              <span class="sw-label">Deterioration</span>
              <div class="val" style="font-size:1.35rem">{_e(trend.get('deterioration_speed', '—'))}</div>
              <div class="foot"><span class="note">{trend.get('samples', 0)} samples in window</span></div>
            </div>""")
        with t4:
            _render(f"""<div class="sw-panel sw-readout">
              <span class="sw-label">Environment</span>
              <div class="val" style="font-size:1.35rem">{trend.get('temp_avg', 0):.1f}°C / {trend.get('humidity_avg', 0):.0f}%</div>
              <div class="foot"><span class="note">Mean temp / RH</span></div>
            </div>""")

    transit = pred.get("transit")
    if transit:
        render_transit_telemetry(transit, pred, fruit_type=fruit_type)


# --------------------------------------------------------------------------- #
# 05: Transit & Physical Handling Telemetry
# --------------------------------------------------------------------------- #
def render_transit_telemetry(transit: dict, pred: dict, fruit_type: str = "banana") -> None:
    """Render physical transit telemetry with produce-calibrated bruise & tilt limits."""
    profile = get_profile(fruit_type)
    shock = float(transit.get("live_shock_g", 1.0))
    peak = float(transit.get("peak_shock_g", 1.0))
    pitch = float(transit.get("pitch_deg", 0.0))
    roll = float(transit.get("roll_deg", 0.0))
    tilt_status = transit.get("tilt_status", "LEVEL & UPRIGHT")
    road = transit.get("road_condition", "STATIONARY")
    rms = float(transit.get("vibration_rms", 0.0))
    severe_drops = int(transit.get("severe_drops", 0))
    mild_bumps = int(transit.get("mild_bumps", 0))
    penalty = float(transit.get("bruise_penalty_percent", 0.0))

    bio_score = float(pred.get("bio_freshness_score", 100.0 - float(pred.get("risk_score", 0.0))))
    handling_score = float(transit.get("handling_integrity_score", 100.0))
    composite_score = float(pred.get("composite_transit_score", round(0.6 * bio_score + 0.4 * handling_score, 1)))

    if shock >= profile.severe_drop_g:
        shock_tag = tag(f"CRITICAL DROP ({shock:.1f}g)", "crimson", dot=True, pulse=True)
    elif shock >= max(1.4, profile.severe_drop_g * 0.72):
        shock_tag = tag(f"BUMP ({shock:.1f}g)", "amber", dot=True)
    else:
        shock_tag = tag(f"Normal ({shock:.2f}g)", "lime", dot=True)

    if "INVERTED" in tilt_status or "CRITICAL" in tilt_status:
        tilt_tag = tag(tilt_status, "crimson", dot=True, pulse=True)
    elif "MODERATE" in tilt_status:
        tilt_tag = tag(tilt_status, "amber", dot=True)
    else:
        tilt_tag = tag("LEVEL & UPRIGHT", "lime")

    if road == "ROUGH_ROAD":
        road_tag = tag("ROUGH ROAD", "amber", dot=True)
    elif road == "SMOOTH_HIGHWAY":
        road_tag = tag("SMOOTH TRANSIT", "cyan", dot=True)
    else:
        road_tag = tag("STATIONARY", "lime")

    _render(f"""
    <div class="sw-panel" id="sw-transit" style="margin-top:0.2rem">
      <div class="sw-title"><span class="idx">05</span>Transit Telemetry & Bruise Protection ({_e(profile.display_name)})
        <span class="tag">{tag(f"Limit {profile.severe_drop_g:.1f}g · Peak {peak:.2f}g", "crimson" if peak >= profile.severe_drop_g else "amber" if peak >= 1.6 else "lime")}</span>
      </div>
    </div>
    """)

    m1, m2, m3, m4 = st.columns(4)
    with m1:
        _render(f"""
        <div class="sw-panel">
          <div class="sw-title"><span class="idx">⚡</span>Impact / Shock</div>
          <div class="transit-metric">
            <div class="val">{shock:.2f} <small style="font-size:1.05rem;font-weight:700">g</small></div>
            <div class="sub">Peak: <b>{peak:.2f}g</b> (Limit {profile.severe_drop_g:.1f}g)</div>
            <div style="margin-top:0.4rem">{shock_tag}</div>
            <div style="font-size:0.74rem;color:#5E584D;margin-top:0.3rem">Drops: {severe_drops} &middot; Bumps: {mild_bumps}</div>
          </div>
        </div>
        """)

    with m2:
        _render(f"""
        <div class="sw-panel">
          <div class="sw-title"><span class="idx">📐</span>Crate Incline & Tilt</div>
          <div class="transit-metric">
            <div class="val">{abs(pitch):.0f}° <small style="font-size:1.05rem;font-weight:700">pitch</small></div>
            <div class="sub">Roll: <b>{roll:+.1f}°</b></div>
            <div style="margin-top:0.4rem">{tilt_tag}</div>
            <div style="font-size:0.74rem;color:#5E584D;margin-top:0.3rem">Level MPU-6050 anti-crush guard</div>
          </div>
        </div>
        """)

    with m3:
        _render(f"""
        <div class="sw-panel">
          <div class="sw-title"><span class="idx">🚛</span>Road Vibration</div>
          <div class="transit-metric">
            <div class="val">{rms:.2f} <small style="font-size:1.05rem;font-weight:700">RMS</small></div>
            <div class="sub">Sensitivity: <b>{profile.shock_sensitivity:.2f}x</b></div>
            <div style="margin-top:0.4rem">{road_tag}</div>
            <div style="font-size:0.74rem;color:#5E584D;margin-top:0.3rem">Continuous mechanical agitation</div>
          </div>
        </div>
        """)

    with m4:
        bio_color = "#12B3A4" if bio_score >= 60 else "#FFC531" if bio_score >= 35 else "#FF5B57"
        hnd_color = "#12B3A4" if handling_score >= 75 else "#FF8C00" if handling_score >= 50 else "#FF5B57"
        _render(f"""
        <div class="sw-panel">
          <div class="sw-title"><span class="idx">🛡️</span>Dual Quality Index</div>
          <div style="padding:0.25rem 0">
            <div class="health-bar-row">
              <div class="health-bar-header"><span>{profile.emoji} {_e(profile.display_name)} Bio</span><span>{bio_score:.0f}%</span></div>
              <div class="health-bar-track"><div class="health-bar-fill" style="width:{bio_score:.0f}%;background:{bio_color}"></div></div>
            </div>
            <div class="health-bar-row">
              <div class="health-bar-header"><span>📦 Handling Integrity</span><span>{handling_score:.0f}%</span></div>
              <div class="health-bar-track"><div class="health-bar-fill" style="width:{handling_score:.0f}%;background:{hnd_color}"></div></div>
            </div>
            <div style="display:flex;justify-content:space-between;font-size:0.75rem;color:#5E584D;margin-top:0.2rem">
              <span>Bruise Penalty: <b>-{penalty:.0f}%</b></span>
              <span>Composite: <b>{composite_score:.0f}%</b></span>
            </div>
          </div>
        </div>
        """)

    incidents = transit.get("incident_log", [])
    if incidents:
        rows_html = ""
        for inc in incidents[:4]:
            t_color = "#C42F2B" if inc["level"] == "CRITICAL" else "#B85200" if inc["level"] == "WARNING" else "#8A5F00"
            rows_html += f"""
            <div class="incident-item">
              <span><b>{_e(inc['timestamp'])}</b> — {inc['icon']} {_e(inc['message'])}</span>
              <span style="color:{t_color};font-weight:800">{_e(inc['severity'])}</span>
            </div>
            """
        _render(f"""
        <div class="sw-panel" style="margin-top:0.25rem">
          <div class="sw-title"><span class="idx">⚠️</span>Recent Handling Incidents & Shock Log</div>
          <div class="incident-feed">{rows_html}</div>
        </div>
        """)


# --------------------------------------------------------------------------- #
# Backwards-compatible legacy helpers (kept for callers/tests)
# --------------------------------------------------------------------------- #
def render_assessment(specimen_id: str, model_trained: bool, timestamp: str, prediction: Optional[dict] = None, live: bool = False) -> None:
    """Assessment panel for fallback mode."""
    body = f"""
    <div class="sw-assess">
      <div class="big">{"MODEL AVAILABLE" if model_trained else "MODEL NOT TRAINED"}</div>
      <div class="sub">{"MODEL OUTPUT: " + _e(prediction["label"]).upper() if prediction else "NO VALIDATED SPOILAGE PREDICTION AVAILABLE"}</div>
    </div>
    <div class="sw-assess-grid">
      <div><span class="sw-label">Assessment status</span><div class="v">{tag("Available", "lime") if prediction else tag("Not available", "amber")}</div></div>
      <div><span class="sw-label">Model availability</span><div class="v">{tag("Available" if model_trained else "Unavailable", "lime" if model_trained else "crimson")}</div></div>
      <div><span class="sw-label">Specimen</span><div class="v">{_e(specimen_id)}</div></div>
      <div><span class="sw-label">Timestamp</span><div class="v">{_e(timestamp)}</div></div>
      <div><span class="sw-label">Prediction</span><div class="v">{_e(prediction["label"]) if prediction else "— — —"}</div></div>
      <div><span class="sw-label">Confidence</span><div class="v">{f'{prediction["confidence"]:.0%}' if prediction and prediction.get("confidence") is not None else "— — —"}</div></div>
    </div>
    """
    _render(panel("Freshness / spoilage assessment", "04", body, tag("Fallback", "amber"), "sw-assess"))


def render_system_status(states: Sequence[tuple[str, str, str]]) -> None:
    rows = "".join(
        f'<div class="sw-status-row"><span class="k">{_e(k)}</span>{tag(v, tone, dot=True)}</div>'
        for k, v, tone in states
    )
    _render(panel("System status", "05", rows))


# --------------------------------------------------------------------------- #
# 06: Multi-Sensor Signal Traces (with fruit physiological overlays)
# --------------------------------------------------------------------------- #
def _rgba(hex_color: str, a: float = 0.16) -> str:
    h = hex_color.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{a})"


def _trace(
    df: pd.DataFrame,
    column: str,
    name: str,
    color: str,
    unit: str,
    live: bool = False,
    safe_band: Optional[tuple[float, float]] = None,
    band_label: str = "",
    threshold_lines: Optional[Sequence[tuple[float, str, str]]] = None,
) -> go.Figure:
    hover_extra = "LIVE" if live else "SIMULATED"
    fig = go.Figure(
        go.Scatter(
            x=df["timestamp"],
            y=df[column],
            mode="lines",
            name=name,
            line=dict(color=color, width=3, shape="spline", smoothing=0.45),
            fill="tozeroy",
            fillcolor=_rgba(color),
            hovertemplate=f"%{{x|%Y-%m-%d %H:%M}}<br>%{{y:,.2f}} {unit}<extra>{hover_extra}</extra>",
        )
    )
    lo, hi = float(df[column].min()), float(df[column].max())
    pad = max((hi - lo) * 0.35, 1.0 if column in ("temperature_c", "humidity_percent") else 0.25 if column == "shock_g" else 20.0)
    y_min, y_max = lo - pad, hi + pad

    if safe_band is not None:
        b_lo, b_hi = safe_band
        if b_lo <= hi and b_hi >= lo or min(abs(b_lo - lo), abs(b_hi - hi)) <= 8.0:
            fig.add_hrect(
                y0=b_lo,
                y1=b_hi,
                fillcolor="rgba(18,179,164,0.15)",
                line=dict(color="#12B3A4", width=1, dash="dot"),
                annotation_text=band_label or f"Optimal {b_lo:g}–{b_hi:g}",
                annotation_position="top left",
                annotation_font=dict(color="#0B7F74", size=10),
            )
            y_min = min(y_min, b_lo - pad * 0.25) if hi - b_lo < 22 else y_min
            y_max = max(y_max, b_hi + pad * 0.25) if b_hi - lo < 22 else y_max
        else:
            direction = "above" if lo > b_hi else "below"
            fig.add_annotation(
                x=0.01,
                y=0.97,
                xref="paper",
                yref="paper",
                xanchor="left",
                yanchor="top",
                text=f"⚠ Entire trace {direction} {band_label or f'{b_lo:g}–{b_hi:g}'}",
                showarrow=False,
                bgcolor="#FFF7DE",
                bordercolor="#C42F2B",
                borderwidth=1.5,
                font=dict(color="#C42F2B", size=11),
            )

    if threshold_lines:
        for val, lbl, lcolor in threshold_lines:
            if y_min - abs(y_max - y_min) * 0.3 <= val <= y_max + abs(y_max - y_min) * 0.6:
                fig.add_hline(
                    y=val,
                    line_dash="dash",
                    line_color=lcolor,
                    line_width=2,
                    annotation_text=lbl,
                    annotation_position="top right",
                    annotation_font=dict(color=lcolor, size=10),
                )
                y_max = max(y_max, val * 1.08)

    fig.update_layout(
        height=275,
        margin=dict(l=16, r=12, t=14, b=32),
        showlegend=False,
        paper_bgcolor=T.PANEL,
        plot_bgcolor=T.PANEL,
        font=dict(family="DM Sans, Segoe UI, sans-serif", color=T.INK, size=11),
        xaxis=dict(gridcolor="#E4DCC8", linecolor=T.INK, tickfont=dict(color=T.INK), title=None, automargin=True),
        yaxis=dict(
            gridcolor="#E4DCC8",
            linecolor=T.INK,
            range=[y_min, y_max],
            tickfont=dict(color=T.INK),
            title=dict(text=unit, font=dict(color=T.INK, size=11)),
            automargin=True,
        ),
        hoverlabel=dict(bgcolor=T.MUSTARD, bordercolor=T.INK, font=dict(family="DM Sans, Segoe UI, sans-serif", color=T.INK)),
    )
    return fig


def render_signal_trace(
    df: pd.DataFrame,
    live: bool = False,
    fruit_type: str = "banana",
    pred: Optional[dict] = None,
) -> None:
    profile = get_profile(fruit_type)
    base3 = float(pred.get("baseline_mq3", 470.0)) if pred else 470.0
    base135 = float(pred.get("baseline_mq135", 450.0)) if pred else 450.0

    with st.container(key="fg_panel_signal_trace"):
        source_tag = tag("Live sensor stream", "lime") if live else tag("Physics simulation", "cyan")
        _render(
            f'<div class="sw-title" id="sw-trace" style="margin-bottom:.35rem">'
            f'<span class="idx">06</span>Multi-Sensor Signal Traces ({_e(profile.emoji)} {_e(profile.display_name)} Safe Zones)'
            f'<span class="tag">{source_tag}</span></div>'
        )
        tab_names = ["MQ-3 ETHANOL"]
        has_mq135 = "gas_mq135" in df.columns and df["gas_mq135"].notna().any()
        has_shock = "shock_g" in df.columns and df["shock_g"].notna().any()
        if has_mq135:
            tab_names.append("MQ-135 VOC/CO2")
        tab_names.extend(["TEMPERATURE", "HUMIDITY"])
        if has_shock:
            tab_names.append("IMU SHOCK (g)")

        tabs = st.tabs(tab_names)
        cfg = {"displayModeBar": False}
        idx = 0
        with tabs[idx]:
            fig_mq3 = _trace(
                df,
                "gas_raw",
                "MQ-3 raw",
                T.TEAL,
                "ADC counts",
                live,
                threshold_lines=[
                    (base3 * profile.ripening_ratio_thresh, f"Ripens ≥ {profile.ripening_ratio_thresh:.2f}x R0", "#8A5F00"),
                    (base3 * profile.spoiled_ratio_thresh, f"Spoils ≥ {profile.spoiled_ratio_thresh:.2f}x R0", "#C42F2B"),
                ],
            )
            st.plotly_chart(fig_mq3, width="stretch", config=cfg)
        idx += 1

        if has_mq135:
            with tabs[idx]:
                fig_135 = _trace(
                    df,
                    "gas_mq135",
                    "MQ-135 VOC",
                    T.VIOLET,
                    "ADC counts",
                    live,
                    threshold_lines=[
                        (base135 * profile.ripening_ratio_thresh, "VOC Ripen Thresh", "#8A5F00"),
                    ],
                )
                st.plotly_chart(fig_135, width="stretch", config=cfg)
            idx += 1

        with tabs[idx]:
            t_lo, t_hi = profile.optimal_temp_c
            fig_t = _trace(
                df,
                "temperature_c",
                "Temperature",
                T.CORAL,
                "°C",
                live,
                safe_band=profile.optimal_temp_c,
                band_label=f"{profile.display_name} Optimal {t_lo:g}–{t_hi:g}°C",
            )
            st.plotly_chart(fig_t, width="stretch", config=cfg)
        idx += 1

        with tabs[idx]:
            h_lo, h_hi = profile.optimal_humidity
            fig_h = _trace(
                df,
                "humidity_percent",
                "Humidity",
                T.SKY,
                "% RH",
                live,
                safe_band=profile.optimal_humidity,
                band_label=f"{profile.display_name} Target {h_lo:g}–{h_hi:g}% RH",
            )
            st.plotly_chart(fig_h, width="stretch", config=cfg)
        idx += 1

        if has_shock:
            with tabs[idx]:
                fig_g = _trace(
                    df,
                    "shock_g",
                    "Shock Magnitude",
                    T.MUSTARD,
                    "g",
                    live,
                    threshold_lines=[(profile.severe_drop_g, f"{profile.display_name} Drop Limit ({profile.severe_drop_g:.1f}g)", "#C42F2B")],
                )
                st.plotly_chart(fig_g, width="stretch", config=cfg)


# --------------------------------------------------------------------------- #
# 07: Observations & Export
# --------------------------------------------------------------------------- #
def render_observations(
    df: pd.DataFrame,
    limit: int = 8,
    live: bool = False,
    pred: Optional[dict] = None,
) -> None:
    recent = df.sort_values("timestamp", ascending=False).head(limit)
    has_label = "spoilage_label" in recent.columns
    has_mq135 = "gas_mq135" in recent.columns and recent["gas_mq135"].notna().any()
    has_shock = "shock_g" in recent.columns and recent["shock_g"].notna().any()

    rows = ""
    for r in recent.itertuples():
        fk = normalize_fruit_type(getattr(r, "fruit_type", "banana"))
        prof = get_profile(fk)
        mq135_cell = (
            f'<td class="num">{getattr(r, "gas_mq135", 0):,.0f}</td>'
            if has_mq135 and pd.notna(getattr(r, "gas_mq135", None))
            else ('<td class="num">—</td>' if has_mq135 else "")
        )
        shock_cell = (
            f'<td class="num">{getattr(r, "shock_g", 1.0):.2f}g</td>'
            if has_shock and pd.notna(getattr(r, "shock_g", None))
            else ('<td class="num">—</td>' if has_shock else "")
        )
        label_cell = ""
        if has_label:
            lbl = getattr(r, "spoilage_label", "")
            tone = "lime" if lbl == "FRESH" else "amber" if lbl == "RIPENING" else "crimson" if lbl == "SPOILED" else ""
            label_cell = f'<td>{tag(str(lbl), tone)}</td>'

        rows += (
            f"<tr><td>{r.timestamp:%Y-%m-%d %H:%M}</td>"
            f"<td>{prof.emoji} {_e(prof.display_name)}</td>"
            f"<td>{_e(r.specimen_id)}</td>"
            f'<td class="num">{r.gas_raw:,.0f}</td>{mq135_cell}'
            f'<td class="num">{r.temperature_c:.1f} °C</td>'
            f'<td class="num">{r.humidity_percent:.1f} %</td>{shock_cell}{label_cell}'
            f'<td class="src">{_e(r.source)}</td></tr>'
        )

    mq135_hdr = '<th class="num">MQ-135</th>' if has_mq135 else ""
    shock_hdr = '<th class="num">Shock</th>' if has_shock else ""
    label_header = "<th>AI Label</th>" if has_label else ""
    source_tag = tag("Live", "lime") if live else tag("Simulated", "cyan")

    with st.container(key="fg_panel_obs_card"):
        _render(
            f'<div class="sw-title" id="sw-obs"><span class="idx">07</span>Recent Observations & Batch Export'
            f'<span class="tag">{source_tag}</span></div>'
            f'<div class="sw-scroll"><table class="sw-table"><thead><tr><th>Timestamp</th><th>Produce</th><th>Crate / ID</th>'
            f'<th class="num">MQ-3</th>{mq135_hdr}<th class="num">Temp</th><th class="num">Humidity</th>{shock_hdr}{label_header}<th>Source</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>'
        )
        sid = str(df.iloc[-1].get("specimen_id", "CRATE"))
        exp1, exp2, _ = st.columns([1, 1, 2])
        with exp1:
            st.download_button(
                "Download Crate Telemetry CSV",
                data=df.to_csv(index=False).encode("utf-8"),
                file_name=f"freshguard_{sid}_telemetry.csv",
                mime="text/csv",
                key=f"dl_csv_{sid}",
            )
        if pred:
            with exp2:
                summary = {
                    "specimen_id": sid,
                    "fruit_type": pred.get("fruit_type"),
                    "label": pred.get("label"),
                    "confidence": pred.get("confidence"),
                    "risk_score": pred.get("risk_score"),
                    "shelf_life_days": pred.get("shelf_life_days"),
                    "calibrated": pred.get("calibrated"),
                    "alerts": pred.get("alerts", []),
                }
                st.download_button(
                    "Download AI Inspection JSON",
                    data=json.dumps(summary, indent=2, default=str).encode("utf-8"),
                    file_name=f"freshguard_{sid}_report.json",
                    mime="application/json",
                    key=f"dl_json_{sid}",
                )


# --------------------------------------------------------------------------- #
# Tab 2: Simulator & Entity AI Metrics Presentation Cards
# --------------------------------------------------------------------------- #
def render_sim_model_panel(metrics: dict) -> None:
    """Replace raw dark st.json with warm neo-brutalist v3 multi-fruit AI metrics & feature chart."""
    acc = metrics.get("classifier_cv_accuracy", 0.0) * 100.0
    mae = metrics.get("shelf_life_mae_days", 0.0)
    total_rows = metrics.get("total_readings", 0)
    total_batches = metrics.get("total_samples", 0)

    k1, k2, k3, k4 = st.columns(4)
    kpis = [
        ("v3 Model Accuracy", f"{acc:.1f}%", "5-fold GroupKFold CV", "lime"),
        ("Shelf-Life MAE", f"{mae:.2f}d", f"RMSE {metrics.get('shelf_life_rmse_days', 0.0):.2f} days", "mustard"),
        ("Training Dataset", f"{total_rows:,}", "Sensor readings", "sky"),
        ("Independent Batches", f"{total_batches}", "Zero-leakage split", "coral"),
    ]
    for col, (lbl, val, sub, tone) in zip([k1, k2, k3, k4], kpis):
        with col:
            _render(f"""
            <div class="sw-panel sw-readout fg-kpi-card {tone}" style="padding:0.75rem 0.9rem!important">
              <span class="sw-label fg-kpi-lbl">{_e(lbl)}</span>
              <div class="val" style="font-size:1.95rem;margin:0.2rem 0">{_e(val)}</div>
              <div class="foot"><span class="note">{_e(sub)}</span></div>
            </div>
            """)

    per_fruit = metrics.get("per_fruit", {})
    if per_fruit:
        st.markdown("#### Per-Entity v3 Model Performance & Physiological Limits")
        fcols = st.columns(len(SUPPORTED_FRUITS))
        for col, fkey in zip(fcols, SUPPORTED_FRUITS):
            prof = get_profile(fkey)
            vis = get_fruit_visual(fkey)
            fm = per_fruit.get(fkey, {})
            f_acc = fm.get("cv_accuracy", 0.0) * 100.0
            f_mae = fm.get("shelf_life_mae_days", 0.0)
            f_n = fm.get("samples", 0)
            t_lo, t_hi = prof.optimal_temp_c
            with col:
                _render(f"""
                <div class="fg-model-card">
                  <div style="display:flex;align-items:center;gap:0.4rem;margin-bottom:0.4rem">
                    {fruit_svg(fkey, 26)}
                    <div style="min-width:0;flex:1">
                      <div class="fg-model-title">{_e(prof.display_name)}</div>
                      <div class="sw-label">{f_n:,} rows</div>
                    </div>
                  </div>
                  <div class="fg-risk-bar"><i style="width:{f_acc:.0f}%;background:{vis.accent_hex}"></i></div>
                  <div style="font-size:0.79rem;font-weight:700;display:flex;justify-content:space-between">
                    <span>Acc {f_acc:.1f}%</span><span>MAE {f_mae:.2f}d</span>
                  </div>
                  <div class="fg-model-sub">
                    {t_lo:g}–{t_hi:g}°C &middot; {prof.severe_drop_g:.1f}g
                  </div>
                </div>
                """)

    feat_imp = metrics.get("feature_importances", {})
    if feat_imp:
        with st.container(key="fg_panel_feat_imp"):
            _render('<div class="sw-title" style="margin-bottom:0.3rem"><span class="idx">🧠</span>v3 Feature Importance Breakdown</div>')
            names = list(feat_imp.keys())[::-1]
            vals = [feat_imp[k] * 100.0 for k in names]
            fig = go.Figure(
                go.Bar(
                    x=vals,
                    y=names,
                    orientation="h",
                    marker=dict(color=T.TEAL, line=dict(color=T.INK, width=1.5)),
                    text=[f"{v:.1f}%" for v in vals],
                    textposition="outside",
                    textfont=dict(color=T.INK, size=11),
                )
            )
            fig.update_layout(
                height=250,
                margin=dict(l=10, r=36, t=8, b=30),
                paper_bgcolor=T.PANEL,
                plot_bgcolor=T.PANEL,
                font=dict(family="DM Sans, Segoe UI, sans-serif", color=T.INK, size=11),
                xaxis=dict(title=dict(text="Importance (%)", font=dict(color=T.INK, size=10)), range=[0, max(vals) * 1.24], tickfont=dict(color=T.INK), gridcolor="#E4DCC8"),
                yaxis=dict(tickfont=dict(color=T.INK, size=11), automargin=True),
            )
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


# --------------------------------------------------------------------------- #
# Tab 3: CAD & Wiring Preview (Preserved intact)
# --------------------------------------------------------------------------- #
def render_cad_preview() -> None:
    """Interactive 3D CAD viewer & downloadable 11x6x5 in DXF/SVG/STL exports."""
    from pathlib import Path
    from cad.crate_spec import CrateDimensions
    from cad.generate_crate_cad import OUTPUT_DIR, build_crate_3d_parts, generate_all

    if not (OUTPUT_DIR / "box1_master_dieline.dxf").is_file():
        generate_all()

    spec = CrateDimensions()
    parts = build_crate_3d_parts(spec)

    with st.container(key="fg_panel_cad_3d"):
        fig = go.Figure()
        for name, mesh in parts.items():
            v = mesh["vertices"]
            f = mesh["faces"]
            fig.add_trace(go.Mesh3d(
                x=v[:, 0], y=v[:, 1], z=v[:, 2],
                i=f[:, 0], j=f[:, 1], k=f[:, 2],
                name=name,
                color=mesh["color"],
                opacity=mesh["opacity"],
                flatshading=True,
                showlegend=True,
            ))
        fig.update_layout(
            title=dict(text='FreshGuard Dual 11" × 6" × 5" Corrugated Cardboard Assembly (mm)', font=dict(color=T.INK, size=14)),
            height=560,
            margin=dict(l=8, r=8, t=42, b=140),
            paper_bgcolor=T.PANEL,
            font=dict(family="DM Sans, Segoe UI, sans-serif", color=T.INK, size=11),
            legend=dict(
                font=dict(color=T.INK, size=10),
                bgcolor="rgba(255,253,247,0.94)",
                bordercolor=T.INK,
                borderwidth=1,
                orientation="h",
                yanchor="top",
                y=-0.04,
                xanchor="center",
                x=0.5,
            ),
            scene=dict(
                aspectmode="data",
                domain=dict(x=[0.0, 1.0], y=[0.18, 1.0]),
                bgcolor="#FAF5E8",
                camera=dict(eye=dict(x=0.95, y=-2.15, z=1.15), center=dict(x=0.0, y=0.0, z=-0.08)),
                xaxis=dict(title=dict(text="X (mm)", font=dict(color=T.INK)), tickfont=dict(color=T.INK), gridcolor="#D6CEBC", backgroundcolor="#FAF5E8"),
                yaxis=dict(title=dict(text="Y (mm)", font=dict(color=T.INK)), tickfont=dict(color=T.INK), gridcolor="#D6CEBC", backgroundcolor="#FAF5E8"),
                zaxis=dict(title=dict(text="Z (mm)", font=dict(color=T.INK)), tickfont=dict(color=T.INK), gridcolor="#D6CEBC", backgroundcolor="#FAF5E8"),
            ),
        )
        st.plotly_chart(fig, width="stretch", config={"scrollZoom": False})

    st.caption(
        f'Each box: 11.0" × 6.0" × 5.0" ({spec.length_mm} × {spec.width_mm} × {spec.height_mm} mm) '
        f'| 3 mm B-flute corrugated cardboard | Shared ESP32 + SIM + 2S 18650 Bay on Box 1 + 8-wire umbilical to Box 2.'
    )

    dl_files = [
        ("Box 1 Master DXF", OUTPUT_DIR / "box1_master_dieline.dxf", "application/dxf"),
        ("Box 1 Master SVG (1:1)", OUTPUT_DIR / "box1_master_dieline.svg", "image/svg+xml"),
        ("Box 2 Satellite DXF", OUTPUT_DIR / "box2_satellite_dieline.dxf", "application/dxf"),
        ("Box 2 Satellite SVG (1:1)", OUTPUT_DIR / "box2_satellite_dieline.svg", "image/svg+xml"),
        ("Electronics Bay DXF", OUTPUT_DIR / "electronics_bay_dieline.dxf", "application/dxf"),
        ("Sensor Guard Cage DXF", OUTPUT_DIR / "sensor_guard_baffle.dxf", "application/dxf"),
        ("2-Box 3D Assembly STL", OUTPUT_DIR / "freshguard_2box_assembly.stl", "application/octet-stream"),
        ("OpenSCAD Source", OUTPUT_DIR / "freshguard_crates.scad", "text/plain"),
    ]
    cols = st.columns(4)
    for i, (label, fpath, mime) in enumerate(dl_files):
        if Path(fpath).is_file():
            with cols[i % 4]:
                st.download_button(label, data=Path(fpath).read_bytes(), file_name=Path(fpath).name, mime=mime, key=f"cad_dl_{i}", width="stretch")

    st.markdown("#### 2D Cut & Fold Cardboard Blueprints (Red = Cut, Blue = Fold)")
    svg_cols = st.columns(4)
    for col, (title, svg_name) in zip(svg_cols, [
        ("Box 1 Master Die-Line", "box1_master_dieline.svg"),
        ("Box 2 Satellite Die-Line", "box2_satellite_dieline.svg"),
        ("Shared ESP32/SIM/2S Bay", "electronics_bay_dieline.svg"),
        ("Sensor Guard Hood (x2)", "sensor_guard_baffle.svg"),
    ]):
        svg_path = OUTPUT_DIR / svg_name
        if svg_path.is_file():
            with col:
                st.caption(title)
                st.image(str(svg_path), width="stretch")


# --------------------------------------------------------------------------- #
# 08: System activity & Footer
# --------------------------------------------------------------------------- #
def render_activity(events: Sequence[tuple[str, str, str, str]]) -> None:
    """events: (timestamp, level label, tone, message)."""
    rows = "".join(
        f'<div class="row"><span class="ts">{_e(ts)}</span>{tag(lvl, tone)}<span class="msg">{_e(msg)}</span></div>'
        for ts, lvl, tone, msg in events
    )
    _render(panel("System Activity Log", "08", f'<div class="sw-log">{rows}</div>', anchor="sw-activity"))


def footer_note() -> None:
    _render(
        '<div class="sw-label" style="text-align:center;margin-top:1.1rem;opacity:.85">'
        "FreshGuard · IoT Spoilage, Dual-Box Transit & AI Shelf-Life Platform · Banana · Tomato · Egg"
        "</div>"
    )
