"""Multi-commodity biochemical, environmental, and transit-handling profiles.

Primary active commodities:
- banana      (Fruit: climacteric, strong ethanol surge & peel pigmentation change, ~6d @ 25 C)
- egg         (Perishable/Protein: sensitive to H2S/ammonia MQ-135 off-gas, shell cracking & weight loss)
- tomato      (Vegetable: climacteric/acidic, higher MQ-135 CO2/VOC share & bruise mold, ~7.5d @ 25 C)

Archived commodities (preserved for research & extended testing):
- mango       (climacteric, high ester/ethanol + humidity sensitivity, ~6.5d @ 25 C)
- apple       (slow climacteric, long shelf life, moderate VOC + bruising, ~14d @ 25 C)
- strawberry  (non-climacteric, rapid fungal/ethanol decay, ~3d @ 25 C)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple


@dataclass(frozen=True)
class ProduceProfile:
    key: str
    display_name: str
    emoji: str
    fruit_code: int
    respiration_type: str
    max_shelf_days: float
    q10_factor: float
    optimal_temp_c: Tuple[float, float]
    optimal_humidity: Tuple[float, float]
    mq3_sensitivity: float        # Relative ethanol/alcohol off-gassing multiplier
    mq135_sensitivity: float      # Relative broad-VOC/CO2/NH3 off-gassing multiplier
    ripening_ratio_thresh: float  # Normalized gas ratio (gas/R0) entering RIPENING
    spoiled_ratio_thresh: float   # Normalized gas ratio (gas/R0) entering SPOILED
    shock_sensitivity: float      # Bruise penalty multiplier (>1.0 = softer fruit)
    severe_drop_g: float          # Threshold in g that counts as severe bruise impact
    notes: str


PRODUCE_PROFILES: Dict[str, ProduceProfile] = {
    "banana": ProduceProfile(
        key="banana",
        display_name="Banana",
        emoji="🍌",
        fruit_code=0,
        respiration_type="Climacteric",
        max_shelf_days=6.0,
        q10_factor=2.1,
        optimal_temp_c=(13.0, 20.0),
        optimal_humidity=(85.0, 95.0),
        mq3_sensitivity=1.15,
        mq135_sensitivity=0.95,
        ripening_ratio_thresh=1.45,
        spoiled_ratio_thresh=2.35,
        shock_sensitivity=1.0,
        severe_drop_g=2.5,
        notes="Strong ethanol/ester surge during sugar fermentation and late ripening.",
    ),
    "mango": ProduceProfile(
        key="mango",
        display_name="Mango",
        emoji="🥭",
        fruit_code=1,
        respiration_type="Climacteric",
        max_shelf_days=6.5,
        q10_factor=2.2,
        optimal_temp_c=(12.0, 18.0),
        optimal_humidity=(80.0, 90.0),
        mq3_sensitivity=1.25,
        mq135_sensitivity=1.05,
        ripening_ratio_thresh=1.40,
        spoiled_ratio_thresh=2.25,
        shock_sensitivity=1.15,
        severe_drop_g=2.3,
        notes="High aromatic ester/ethanol emission; accelerates rapidly above 28 C.",
    ),
    "tomato": ProduceProfile(
        key="tomato",
        display_name="Tomato",
        emoji="🍅",
        fruit_code=2,
        respiration_type="Climacteric",
        max_shelf_days=7.5,
        q10_factor=1.9,
        optimal_temp_c=(12.5, 21.0),
        optimal_humidity=(80.0, 90.0),
        mq3_sensitivity=0.80,
        mq135_sensitivity=1.30,
        ripening_ratio_thresh=1.35,
        spoiled_ratio_thresh=2.10,
        shock_sensitivity=1.35,
        severe_drop_g=2.1,
        notes="Emits stronger CO2/broad-VOC (MQ-135) than ethanol early; bruises easily.",
    ),
    "apple": ProduceProfile(
        key="apple",
        display_name="Apple",
        emoji="🍎",
        fruit_code=3,
        respiration_type="Slow Climacteric",
        max_shelf_days=14.0,
        q10_factor=1.7,
        optimal_temp_c=(1.0, 10.0),
        optimal_humidity=(85.0, 95.0),
        mq3_sensitivity=0.90,
        mq135_sensitivity=0.85,
        ripening_ratio_thresh=1.55,
        spoiled_ratio_thresh=2.55,
        shock_sensitivity=0.85,
        severe_drop_g=2.7,
        notes="Slow baseline respiration; internal browning accelerates after hard impacts.",
    ),
    "strawberry": ProduceProfile(
        key="strawberry",
        display_name="Strawberry",
        emoji="🍓",
        fruit_code=4,
        respiration_type="Non-Climacteric",
        max_shelf_days=3.0,
        q10_factor=2.5,
        optimal_temp_c=(0.0, 8.0),
        optimal_humidity=(85.0, 95.0),
        mq3_sensitivity=1.35,
        mq135_sensitivity=1.40,
        ripening_ratio_thresh=1.25,
        spoiled_ratio_thresh=1.85,
        shock_sensitivity=1.60,
        severe_drop_g=1.8,
        notes="Very short shelf life; high humidity/bruising triggers rapid fungal + ethanol decay.",
    ),
    "egg": ProduceProfile(
        key="egg",
        display_name="Egg",
        emoji="🥚",
        fruit_code=5,
        respiration_type="Perishable / Avian Protein",
        max_shelf_days=21.0,
        q10_factor=1.8,
        optimal_temp_c=(4.0, 15.0),
        optimal_humidity=(70.0, 80.0),
        mq3_sensitivity=0.20,
        mq135_sensitivity=2.40,
        ripening_ratio_thresh=1.30,
        spoiled_ratio_thresh=2.20,
        shock_sensitivity=2.50,
        severe_drop_g=1.4,
        notes="High sensitivity to H2S/ammonia (MQ-135). Shell is highly brittle to transit drops; load cell measures moisture transpiration.",
    ),
}

# Active target commodities for dual-box crate hardware
ACTIVE_COMMODITIES: Tuple[str, ...] = ("banana", "egg", "tomato")

# Preserved/archived commodities from multi-fruit R&D phase
ARCHIVED_COMMODITIES: Tuple[str, ...] = ("mango", "apple", "strawberry")

# Retained for existing UI backwards compatibility (no UI changes)
SUPPORTED_FRUITS: Tuple[str, ...] = ("banana", "mango", "tomato", "apple", "strawberry")
ALL_COMMODITIES: Tuple[str, ...] = tuple(PRODUCE_PROFILES.keys())
DEFAULT_FRUIT = "banana"


def normalize_fruit_type(fruit_type: str | None) -> str:
    """Normalize fruit/commodity name to a supported key, defaulting to 'banana'."""
    if not fruit_type:
        return DEFAULT_FRUIT
    cleaned = str(fruit_type).strip().lower()
    aliases = {
        "bananas": "banana",
        "egg": "egg",
        "eggs": "egg",
        "tomato": "tomato",
        "tomatoes": "tomato",
        "vegetable": "tomato",
        "veggie": "tomato",
        "vegetables": "tomato",
        "mangos": "mango",
        "mangoes": "mango",
        "apples": "apple",
        "strawberries": "strawberry",
    }
    cleaned = aliases.get(cleaned, cleaned)
    return cleaned if cleaned in PRODUCE_PROFILES else DEFAULT_FRUIT


def get_profile(fruit_type: str | None) -> ProduceProfile:
    """Return the ProduceProfile for the requested produce entity."""
    return PRODUCE_PROFILES[normalize_fruit_type(fruit_type)]


def thermal_decay_multiplier(profile: ProduceProfile, temp_c: float, humidity_pct: float) -> float:
    """Compute Q10-based spoilage rate multiplier relative to 25 C / 65% RH."""
    q10_mult = profile.q10_factor ** ((temp_c - 25.0) / 10.0)
    hum_excess = max(0.0, humidity_pct - 75.0) / 100.0
    hum_mult = 1.0 + hum_excess * (1.2 if profile.key == "strawberry" else 0.6)
    return max(0.25, min(4.0, q10_mult * hum_mult))
