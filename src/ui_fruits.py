"""Banana / Tomato / Egg visual identity, custom SVGs, and target-fit helpers."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from src.produce_profiles import SUPPORTED_FRUITS, get_profile, normalize_fruit_type


@dataclass(frozen=True)
class FruitVisual:
    """Visual styling tokens and copy tailored to one supported produce item."""

    key: str
    accent_hex: str
    blob_bg: str
    soft_bg: str
    badge_tone: str
    tagline: str
    monitoring_focus: str
    category: str


FRUIT_VISUALS: Dict[str, FruitVisual] = {
    "banana": FruitVisual(
        key="banana",
        accent_hex="#F4B400",
        blob_bg="#FFC531",
        soft_bg="#FFF5D2",
        badge_tone="amber",
        tagline="Ethanol & starch-to-sugar respiratory climber",
        monitoring_focus="MQ-3 ethanol slope + warm-chain spikes",
        category="Fruit",
    ),
    "tomato": FruitVisual(
        key="tomato",
        accent_hex="#E5483F",
        blob_bg="#FF7D6B",
        soft_bg="#FFE4DF",
        badge_tone="crimson",
        tagline="CO2/VOC-heavy climacteric crop vulnerable to bruising",
        monitoring_focus="MQ-135 broad-VOC load + IMU impact monitoring",
        category="Vegetable",
    ),
    "egg": FruitVisual(
        key="egg",
        accent_hex="#D97706",
        blob_bg="#FDE68A",
        soft_bg="#FEF3C7",
        badge_tone="amber",
        tagline="Moisture & H2S/NH3 degradation egg crate",
        monitoring_focus="HX711 weight loss + MQ-135 H2S/NH3 + shell shock guard",
        category="Protein",
    ),
}

_HARVEST_SVG = (
    '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" role="img" aria-hidden="true">'
    '<circle cx="60" cy="60" r="52" fill="#FFFDF7" stroke="#17140D" stroke-width="6"/>'
    # Egg (back right)
    '<path d="M80 30 C70 30, 64 46, 64 60 C64 73, 71 80, 80 80 C89 80, 96 73, 96 60 C96 46, 90 30, 80 30 Z" fill="#FFF8E7" stroke="#17140D" stroke-width="5" stroke-linejoin="round"/>'
    # Tomato (back left)
    '<circle cx="42" cy="58" r="21" fill="#FF5B57" stroke="#17140D" stroke-width="5"/>'
    '<path d="M42 38 L34 32 L41 36 L42 28 L45 36 L52 32 L42 38 Z" fill="#12B3A4" stroke="#17140D" stroke-width="3.5" stroke-linejoin="round"/>'
    # Banana crescent (front)
    '<path d="M26 78 C42 100, 79 100, 97 76 C84 86, 50 87, 32 72 Z" fill="#FFC531" stroke="#17140D" stroke-width="5" stroke-linejoin="round"/>'
    '</svg>'
)

_FRUIT_SVGS: Dict[str, str] = {
    "banana": (
        '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" role="img" aria-hidden="true">'
        '<path d="M27 25 C25 65, 58 98, 102 88 C105 87, 105 82, 102 80 '
        'C68 78, 44 55, 37 26 C35 20, 27 21, 27 25 Z" '
        'fill="#FFC531" stroke="#17140D" stroke-width="6" stroke-linejoin="round"/>'
        '<path d="M29 24 L35 19 L40 25" fill="#7D5A18" stroke="#17140D" stroke-width="5" stroke-linejoin="round"/>'
        '<path d="M36 42 C41 64, 59 79, 86 82" fill="none" stroke="#FFF2AE" stroke-width="4.5" stroke-linecap="round"/>'
        '<path d="M97 82 L104 86" stroke="#17140D" stroke-width="5" stroke-linecap="round"/>'
        '</svg>'
    ),
    "tomato": (
        '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" role="img" aria-hidden="true">'
        '<path d="M60 32 C85 30, 102 46, 101 69 C100 89, 82 100, 60 99 C38 100, 20 89, 19 69 C18 46, 35 30, 60 32 Z" '
        'fill="#FF5B57" stroke="#17140D" stroke-width="6" stroke-linejoin="round"/>'
        '<path d="M35 53 C32 62, 33 73, 39 80" fill="none" stroke="#FFD6D4" stroke-width="5" stroke-linecap="round"/>'
        '<path d="M60 34 L45 24 L56 30 L60 17 L64 30 L75 24 L60 34 L77 37 L63 39 L43 37 Z" '
        'fill="#12B3A4" stroke="#17140D" stroke-width="4.5" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "egg": (
        '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" role="img" aria-hidden="true">'
        '<path d="M60 22 C44 22, 34 50, 34 74 C34 96, 45 108, 60 108 C75 108, 86 96, 86 74 C86 50, 76 22, 60 22 Z" '
        'fill="#FFF8E7" stroke="#17140D" stroke-width="6" stroke-linejoin="round"/>'
        '<path d="M48 44 C44 54, 44 68, 47 78" fill="none" stroke="#FFE4BA" stroke-width="4.5" stroke-linecap="round"/>'
        '</svg>'
    ),
}

_BACKDROP_SLOTS = (
    ("banana", "6%", "10%", "70px", "0.09", "-14deg"),
    ("egg", "86%", "12%", "66px", "0.10", "18deg"),
    ("tomato", "91%", "48%", "66px", "0.08", "-12deg"),
    ("egg", "4%", "54%", "60px", "0.09", "16deg"),
    ("tomato", "88%", "82%", "64px", "0.09", "-18deg"),
    ("banana", "7%", "86%", "62px", "0.08", "22deg"),
)


def get_fruit_visual(fruit_type: str | None) -> FruitVisual:
    """Return neo-brutalist color/tagline visual tokens for a supported produce type."""
    key = normalize_fruit_type(fruit_type)
    return FRUIT_VISUALS.get(key, FRUIT_VISUALS["banana"])


def fruit_svg(fruit_type: str | None, width: int = 120) -> str:
    """Return a crisp, self-contained inline SVG artwork string for the requested fruit."""
    key = normalize_fruit_type(fruit_type)
    raw = _FRUIT_SVGS.get(key, _FRUIT_SVGS["banana"])
    return raw.replace("<svg ", f'<svg style="width:{width}px;height:{width}px;flex-shrink:0" ', 1)


def harvest_emblem_svg(width: int = 54) -> str:
    """Return the FreshGuard header emblem (banana + tomato + egg)."""
    return _HARVEST_SVG.replace("<svg ", f'<svg style="width:{width}px;height:{width}px;flex-shrink:0" ', 1)


def multi_fruit_background_layer() -> str:
    """Subtle non-intrusive corner/edge watermarks of the monitored entities."""
    items = []
    for fruit_key, x, y, size, opacity, rot in _BACKDROP_SLOTS:
        svg = _FRUIT_SVGS[fruit_key]
        items.append(
            f'<div class="fg-bg-item" style="--x:{x};--y:{y};--s:{size};--o:{opacity};--r:{rot}">{svg}</div>'
        )
    return f'<div class="fg-bg-flow" aria-hidden="true">{"".join(items)}</div>'


def format_duration_hours(hours: Optional[float]) -> str:
    """Format remaining hours cleanly with proper singular/plural agreement."""
    if hours is None:
        return ""
    rounded = int(round(hours))
    unit = "hour" if rounded == 1 else "hours"
    return f"≈ {rounded} {unit}"


def evaluate_environment_fit(
    fruit_type: str | None,
    temp_c: Optional[float] = None,
    humidity_pct: Optional[float] = None,
    shock_g: Optional[float] = None,
    gas_ratio: Optional[float] = None,
) -> dict:
    """Compare live measurements against produce-specific physiological safe thresholds."""
    prof = get_profile(fruit_type)
    t_lo, t_hi = prof.optimal_temp_c
    h_lo, h_hi = prof.optimal_humidity

    if temp_c is None:
        temp_status, temp_tone = "Unavailable", "amber"
        temp_delta = "No temperature data"
    elif t_lo <= temp_c <= t_hi:
        temp_status, temp_tone = f"Optimal ({t_lo:g}–{t_hi:g}°C)", "lime"
        temp_delta = f"In cold-chain band ({t_lo:g}–{t_hi:g}°C)"
    elif temp_c > t_hi:
        excess = temp_c - t_hi
        temp_status = f"+{excess:.1f}°C Warm"
        temp_tone = "crimson" if excess >= 6.0 else "amber"
        temp_delta = f"+{excess:.1f}°C above {t_lo:g}–{t_hi:g}°C target"
    else:
        deficit = t_lo - temp_c
        temp_status = f"-{deficit:.1f}°C Chilled"
        temp_tone = "cyan"
        temp_delta = f"{deficit:.1f}°C below {t_lo:g}–{t_hi:g}°C target"

    if humidity_pct is None:
        rh_status, rh_tone = "Unavailable", "amber"
        rh_delta = "No humidity data"
    elif h_lo <= humidity_pct <= h_hi:
        rh_status, rh_tone = f"Optimal ({h_lo:g}–{h_hi:g}%)", "lime"
        rh_delta = f"In RH target ({h_lo:g}–{h_hi:g}%)"
    elif humidity_pct < h_lo:
        rh_status, rh_tone = f"Dry ({humidity_pct:.0f}% < {h_lo:g}%)", "amber"
        rh_delta = f"Below {h_lo:g}–{h_hi:g}% RH band"
    else:
        rh_status, rh_tone = f"High Moisture ({humidity_pct:.0f}%)", "crimson"
        rh_delta = f"Above {h_hi:g}% mold-risk threshold"

    if shock_g is None:
        shock_status, shock_tone = f"Drop limit {prof.severe_drop_g:.1f}g", "cyan"
    elif shock_g >= prof.severe_drop_g:
        shock_status, shock_tone = f"Impact {shock_g:.2f}g > {prof.severe_drop_g:.1f}g", "crimson"
    elif shock_g >= max(1.4, prof.severe_drop_g * 0.72):
        shock_status, shock_tone = f"Bump {shock_g:.2f}g (limit {prof.severe_drop_g:.1f}g)", "amber"
    else:
        shock_status, shock_tone = f"Safe < {prof.severe_drop_g:.1f}g", "lime"

    if gas_ratio is None:
        gas_status, gas_tone = "R0 pending", "cyan"
    elif gas_ratio >= prof.spoiled_ratio_thresh:
        gas_status, gas_tone = f"{gas_ratio:.2f}x R0 (>= {prof.spoiled_ratio_thresh:.2f}x spoil)", "crimson"
    elif gas_ratio >= prof.ripening_ratio_thresh:
        gas_status, gas_tone = f"{gas_ratio:.2f}x R0 (>= {prof.ripening_ratio_thresh:.2f}x ripen)", "amber"
    else:
        gas_status, gas_tone = f"{gas_ratio:.2f}x R0 (baseline)", "lime"

    return {
        "fruit_key": prof.key,
        "display_name": prof.display_name,
        "temp_status": temp_status,
        "temp_tone": temp_tone,
        "temp_delta": temp_delta,
        "rh_status": rh_status,
        "rh_tone": rh_tone,
        "rh_delta": rh_delta,
        "shock_status": shock_status,
        "shock_tone": shock_tone,
        "gas_status": gas_status,
        "gas_tone": gas_tone,
        "supported_count": len(SUPPORTED_FRUITS),
    }
