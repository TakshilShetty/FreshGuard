"""Multi-fruit visual identity, custom botanical SVGs, and target-fit helpers."""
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


FRUIT_VISUALS: Dict[str, FruitVisual] = {
    "banana": FruitVisual(
        key="banana",
        accent_hex="#F4B400",
        blob_bg="#FFC531",
        soft_bg="#FFF5D2",
        badge_tone="amber",
        tagline="Ethanol & starch-to-sugar respiratory climber",
        monitoring_focus="MQ-3 ethanol slope + warm-chain spikes",
    ),
    "mango": FruitVisual(
        key="mango",
        accent_hex="#FF7A2F",
        blob_bg="#FFB347",
        soft_bg="#FFEBD6",
        badge_tone="amber",
        tagline="High-ester climacteric shipper sensitive above 28°C",
        monitoring_focus="MQ-3 + MQ-135 ester surge + cold-chain breaks",
    ),
    "tomato": FruitVisual(
        key="tomato",
        accent_hex="#E5483F",
        blob_bg="#FF7D6B",
        soft_bg="#FFE4DF",
        badge_tone="crimson",
        tagline="CO2/VOC-heavy climacteric crop vulnerable to bruising",
        monitoring_focus="MQ-135 broad-VOC load + IMU impact monitoring",
    ),
    "apple": FruitVisual(
        key="apple",
        accent_hex="#C93B3B",
        blob_bg="#F26B5B",
        soft_bg="#FCE4E1",
        badge_tone="crimson",
        tagline="Long-haul cold-chain fruit tracked for impact browning",
        monitoring_focus="Cold-storage excursion + 2.7g impact guard",
    ),
    "strawberry": FruitVisual(
        key="strawberry",
        accent_hex="#D92D6A",
        blob_bg="#FF6B93",
        soft_bg="#FFE1EB",
        badge_tone="crimson",
        tagline="Delicate non-climacteric berry needing strict 0–8°C transit",
        monitoring_focus="Rapid humidity/mold guard + 1.8g micro-shock alerts",
    ),
    "egg": FruitVisual(
        key="egg",
        accent_hex="#D97706",
        blob_bg="#FDE68A",
        soft_bg="#FEF3C7",
        badge_tone="amber",
        tagline="Moisture & H2S/NH3 degradation egg crate",
        monitoring_focus="HX711 weight loss + MQ-135 H2S/NH3 + shell shock guard",
    ),
}

_HARVEST_SVG = (
    '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" role="img" aria-hidden="true">'
    '<circle cx="60" cy="60" r="52" fill="#FFFDF7" stroke="#17140D" stroke-width="6"/>'
    # Apple / Tomato orb (left)
    '<circle cx="42" cy="66" r="21" fill="#FF5B57" stroke="#17140D" stroke-width="5"/>'
    '<path d="M40 44 C41 34, 49 32, 54 36" fill="none" stroke="#12B3A4" stroke-width="5" stroke-linecap="round"/>'
    # Golden Mango orb (right)
    '<ellipse cx="78" cy="66" rx="19" ry="23" transform="rotate(-18 78 66)" fill="#FFB347" stroke="#17140D" stroke-width="5"/>'
    # Banana crescent (front bottom)
    '<path d="M30 78 C46 98, 79 98, 95 75 C83 84, 51 85, 36 72 Z" fill="#FFC531" stroke="#17140D" stroke-width="5" stroke-linejoin="round"/>'
    # Strawberry accent (top center)
    '<path d="M60 28 C71 28, 76 41, 60 54 C44 41, 49 28, 60 28 Z" fill="#D92D6A" stroke="#17140D" stroke-width="4.5" stroke-linejoin="round"/>'
    '<path d="M51 30 L60 22 L69 30" fill="none" stroke="#12B3A4" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>'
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
    "mango": (
        '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" role="img" aria-hidden="true">'
        '<defs><linearGradient id="fgMangoGrad" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#FF5B57"/><stop offset="52%" stop-color="#FF9B38"/><stop offset="100%" stop-color="#FFC531"/>'
        '</linearGradient></defs>'
        '<path d="M68 25 C90 25, 100 45, 95 69 C89 92, 69 102, 49 97 C32 93, 25 76, 32 58 C38 42, 47 25, 68 25 Z" '
        'fill="url(#fgMangoGrad)" stroke="#17140D" stroke-width="6" stroke-linejoin="round"/>'
        '<path d="M64 25 C65 16, 72 13, 82 15 C78 24, 70 27, 64 25 Z" fill="#12B3A4" stroke="#17140D" stroke-width="4.5" stroke-linejoin="round"/>'
        '<path d="M44 49 C40 61, 40 73, 47 82" fill="none" stroke="#FFFDF7" stroke-width="4.5" stroke-linecap="round" opacity="0.8"/>'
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
    "apple": (
        '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" role="img" aria-hidden="true">'
        '<path d="M60 36 C49 27, 25 32, 23 58 C21 82, 37 101, 52 99 C57 98, 59 95, 60 95 '
        'C61 95, 63 98, 68 99 C83 101, 99 82, 97 58 C95 32, 71 27, 60 36 Z" '
        'fill="#E03E3E" stroke="#17140D" stroke-width="6" stroke-linejoin="round"/>'
        '<path d="M60 36 C60 24, 64 17, 69 14" fill="none" stroke="#17140D" stroke-width="5.5" stroke-linecap="round"/>'
        '<path d="M62 24 C73 14, 86 17, 88 26 C78 31, 68 29, 62 24 Z" fill="#12B3A4" stroke="#17140D" stroke-width="4.5" stroke-linejoin="round"/>'
        '<path d="M36 51 C33 60, 34 70, 39 77" fill="none" stroke="#FFE2E0" stroke-width="5" stroke-linecap="round"/>'
        '</svg>'
    ),
    "strawberry": (
        '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" role="img" aria-hidden="true">'
        '<path d="M60 32 C84 32, 97 48, 88 70 C80 88, 68 102, 60 102 C52 102, 40 88, 32 70 C23 48, 36 32, 60 32 Z" '
        'fill="#E8386F" stroke="#17140D" stroke-width="6" stroke-linejoin="round"/>'
        '<path d="M40 34 L50 22 L60 30 L70 22 L80 34 L67 37 L60 28 L53 37 Z" '
        'fill="#12B3A4" stroke="#17140D" stroke-width="4.5" stroke-linejoin="round"/>'
        '<circle cx="47" cy="54" r="2.6" fill="#FFE793"/><circle cx="62" cy="52" r="2.6" fill="#FFE793"/>'
        '<circle cx="74" cy="56" r="2.6" fill="#FFE793"/><circle cx="52" cy="69" r="2.6" fill="#FFE793"/>'
        '<circle cx="68" cy="70" r="2.6" fill="#FFE793"/><circle cx="60" cy="84" r="2.6" fill="#FFE793"/>'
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
    ("mango", "86%", "12%", "78px", "0.09", "18deg"),
    ("tomato", "91%", "48%", "66px", "0.08", "-12deg"),
    ("apple", "4%", "54%", "74px", "0.09", "16deg"),
    ("strawberry", "88%", "82%", "64px", "0.09", "-18deg"),
    ("mango", "7%", "86%", "62px", "0.08", "22deg"),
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
    """Return the multi-fruit FreshGuard header brand emblem SVG."""
    return _HARVEST_SVG.replace("<svg ", f'<svg style="width:{width}px;height:{width}px;flex-shrink:0" ', 1)


def multi_fruit_background_layer() -> str:
    """Subtle non-intrusive botanical corner/edge watermarks covering all 5 produce entities."""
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
