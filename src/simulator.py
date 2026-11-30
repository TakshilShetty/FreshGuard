"""Multi-fruit biochemical, transit-shock, battery, and cellular SIM simulator.

Models:
1. Coupled Q10 Arrhenius spoilage trajectories across 5 fruits
   (banana, mango, tomato, apple, strawberry) driving correlated MQ-3 + MQ-135 signals.
2. Per-node clean-air sensor baseline variance (R0 offset) so calibration is exercised.
3. MPU-6050 transit physics (highway vibration, bumps, severe drops, crate tilt) that
   apply bruise penalties and accelerate spoilage.
4. Shared 2S 18650 battery depletion (continuous vs MOSFET duty-cycled) and cellular
   SIM signal dropouts with local store-and-forward batch buffering.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from src.produce_profiles import (
    PRODUCE_PROFILES,
    SUPPORTED_FRUITS,
    get_profile,
    normalize_fruit_type,
    thermal_decay_multiplier,
)


@dataclass
class CrateSimState:
    specimen_id: str
    node_id: str
    fruit_type: str
    baseline_mq3: float = 470.0
    baseline_mq135: float = 450.0
    ambient_temp_c: float = 26.0
    ambient_humidity: float = 65.0
    scenario: str = "normal"  # normal | warm_chain_break | rough_transit
    day_elapsed: float = 0.0
    cumulative_bruise_load: float = 0.0
    severe_drops: int = 0
    tilt_events: int = 0
    progress: float = 0.0
    battery_pct: float = 100.0
    offline_buffer: List[Dict[str, Any]] = field(default_factory=list)


class MultiFruitSimulator:
    """Deterministic multi-crate simulator supporting live stepping and batch dataset generation."""

    def __init__(
        self,
        crates: Optional[List[CrateSimState]] = None,
        seed: int = 42,
        duty_cycled_heaters: bool = True,
        simulate_cellular_outages: bool = True,
        start_time: Optional[datetime] = None,
    ) -> None:
        self.rng = np.random.default_rng(seed)
        self.duty_cycled_heaters = duty_cycled_heaters
        self.simulate_cellular_outages = simulate_cellular_outages
        self.current_time = start_time or datetime(2026, 11, 29, 8, 0, 0)
        self.step_index = 0
        self.shared_battery_pct = 100.0

        if crates is not None:
            self.crates = crates
        else:
            self.crates = [
                CrateSimState("SIM-BANANA-01", "BOX-1", "banana", baseline_mq3=480.0, baseline_mq135=455.0, ambient_temp_c=27.0, scenario="normal"),
                CrateSimState("SIM-MANGO-02", "BOX-2", "mango", baseline_mq3=510.0, baseline_mq135=470.0, ambient_temp_c=28.5, scenario="warm_chain_break"),
                CrateSimState("SIM-TOMATO-03", "BOX-3", "tomato", baseline_mq3=460.0, baseline_mq135=490.0, ambient_temp_c=26.5, scenario="rough_transit"),
                CrateSimState("SIM-APPLE-04", "BOX-4", "apple", baseline_mq3=440.0, baseline_mq135=430.0, ambient_temp_c=24.0, scenario="normal"),
                CrateSimState("SIM-STRAWBERRY-05", "BOX-5", "strawberry", baseline_mq3=520.0, baseline_mq135=505.0, ambient_temp_c=25.5, scenario="rough_transit"),
            ]

    def _compute_step_battery(self, dt_hours: float) -> tuple[float, float]:
        """Model 2S 18650 pack (5200 mAh effective @ 7.4V) depletion."""
        avg_ma = 95.0 if self.duty_cycled_heaters else 680.0
        drain_pct = (avg_ma * dt_hours / 5200.0) * 100.0
        self.shared_battery_pct = max(2.0, self.shared_battery_pct - drain_pct)
        vbat = 6.4 + (self.shared_battery_pct / 100.0) * 2.0  # 6.4V empty -> 8.4V full
        return round(self.shared_battery_pct, 1), round(vbat, 2)

    def _cellular_status(self) -> tuple[bool, int]:
        """Simulate periodic cellular signal dead-zones (e.g., tunnel / rural highway)."""
        if not self.simulate_cellular_outages:
            return True, int(self.rng.integers(-78, -62))
        cycle = self.step_index % 24
        if cycle in (9, 10, 11):
            return False, -115
        return True, int(self.rng.integers(-88, -64))

    def step(self, dt_hours: float = 0.5) -> Dict[str, Any]:
        """Advance all simulated crates by dt_hours and return flushable packets + telemetry."""
        self.step_index += 1
        self.current_time = self.current_time + timedelta(hours=dt_hours)
        bat_pct, vbat_v = self._compute_step_battery(dt_hours)
        online, rssi = self._cellular_status()

        immediate_frames: List[Dict[str, Any]] = []
        flushed_frames: List[Dict[str, Any]] = []

        for idx, crate in enumerate(self.crates):
            profile = get_profile(crate.fruit_type)
            crate.day_elapsed += dt_hours / 24.0
            crate.battery_pct = bat_pct

            # Diurnal temperature & humidity oscillation + scenario heat stress
            diurnal = math.sin((crate.day_elapsed - 0.25) * 2.0 * math.pi)
            heat_spike = 4.5 if (crate.scenario == "warm_chain_break" and crate.day_elapsed > 1.2) else 0.0
            temp = crate.ambient_temp_c + 1.6 * diurnal + heat_spike + float(self.rng.normal(0.0, 0.25))
            hum = float(np.clip(crate.ambient_humidity + 4.0 * crate.progress + float(self.rng.normal(0.0, 0.8)), 35.0, 98.0))

            # Transit IMU events
            ax = float(self.rng.normal(0.01, 0.04))
            ay = float(self.rng.normal(-0.01, 0.04))
            az = float(self.rng.normal(0.99, 0.05))
            if crate.scenario == "rough_transit":
                ax += float(self.rng.normal(0.0, 0.18))
                ay += float(self.rng.normal(0.0, 0.18))
                az += float(self.rng.normal(0.0, 0.22))

            # Scripted & stochastic drop/bump/tilt events
            shock_g = math.sqrt(ax * ax + ay * ay + az * az)
            if crate.scenario == "rough_transit" and (self.step_index + idx * 3) % 17 == 0:
                drop_g = float(self.rng.uniform(2.6, 3.6))
                az = drop_g
                shock_g = drop_g
                crate.severe_drops += 1
                crate.cumulative_bruise_load = min(1.2, crate.cumulative_bruise_load + 0.15 * profile.shock_sensitivity)
            elif crate.scenario == "rough_transit" and (self.step_index + idx) % 7 == 0:
                bump_g = float(self.rng.uniform(1.65, 2.15))
                az = bump_g
                shock_g = bump_g
                crate.cumulative_bruise_load = min(1.2, crate.cumulative_bruise_load + 0.02 * profile.shock_sensitivity)

            pitch = math.degrees(math.atan2(-ax, math.sqrt(ay * ay + az * az)))
            roll = math.degrees(math.atan2(ay, az))
            if crate.scenario == "rough_transit" and (self.step_index + idx) % 23 == 0:
                roll = float(self.rng.choice([-42.0, 44.0]))
                crate.tilt_events += 1

            # Biochemical progress driven by Q10 + bruising
            decay_mult = thermal_decay_multiplier(profile, temp, hum)
            bruise_accel = 1.0 + 0.65 * crate.cumulative_bruise_load
            dp = (dt_hours / 24.0) * (decay_mult * bruise_accel) / profile.max_shelf_days
            crate.progress = min(1.35, crate.progress + dp)

            # Sigmoidal + exponential VOC emission curves
            p = crate.progress
            sigmoid = 1.0 / (1.0 + math.exp(-(p - 0.52) * 7.2))
            mq3_ratio = 1.0 + (profile.spoiled_ratio_thresh - 0.85) * (0.38 * p + 1.15 * sigmoid) * profile.mq3_sensitivity
            mq135_ratio = 1.0 + (profile.spoiled_ratio_thresh - 0.85) * (0.42 * p + 1.05 * sigmoid) * profile.mq135_sensitivity

            gas_mq3 = int(np.clip(crate.baseline_mq3 * mq3_ratio + float(self.rng.normal(0.0, 14.0)), 40, 4095))
            gas_mq135 = int(np.clip(crate.baseline_mq135 * mq135_ratio + float(self.rng.normal(0.0, 14.0)), 40, 4095))

            if p < 0.36:
                true_label = "FRESH"
            elif p < 0.72:
                true_label = "RIPENING"
            else:
                true_label = "SPOILED"

            remaining_days = round(max(0.0, profile.max_shelf_days * max(0.0, 0.78 - p) / max(0.4, decay_mult * bruise_accel)), 2)

            frame: Dict[str, Any] = {
                "timestamp": self.current_time.strftime("%Y-%m-%d %H:%M:%S"),
                "specimen_id": crate.specimen_id,
                "node_id": crate.node_id,
                "fruit_type": crate.fruit_type,
                "day": round(crate.day_elapsed, 3),
                "gas_raw": gas_mq3,
                "gas_mq135": gas_mq135,
                "baseline_mq3": crate.baseline_mq3,
                "baseline_mq135": crate.baseline_mq135,
                "temperature_c": round(temp, 1),
                "humidity_percent": round(hum, 1),
                "accel_x": round(ax, 2),
                "accel_y": round(ay, 2),
                "accel_z": round(az, 2),
                "shock_g": round(shock_g, 2),
                "pitch_deg": round(pitch, 1),
                "roll_deg": round(roll, 1),
                "cumulative_bruise_load": round(crate.cumulative_bruise_load, 3),
                "battery_pct": bat_pct,
                "vbat_v": vbat_v,
                "rssi_dbm": rssi,
                "conn_type": "sim_4g_lte" if online else "sim_buffered",
                "true_label": true_label,
                "true_remaining_days": remaining_days,
                "source": "synthetic_physics_v3",
            }
            immediate_frames.append(frame)

            if online:
                if crate.offline_buffer:
                    for buffered in crate.offline_buffer:
                        buffered["conn_type"] = "sim_4g_buffered"
                        flushed_frames.append(buffered)
                    crate.offline_buffer.clear()
                flushed_frames.append(frame)
            else:
                if len(crate.offline_buffer) < 100:
                    crate.offline_buffer.append(frame)

        return {
            "step": self.step_index,
            "timestamp": self.current_time.isoformat(),
            "online": online,
            "rssi_dbm": rssi,
            "battery_pct": bat_pct,
            "vbat_v": vbat_v,
            "generated": immediate_frames,
            "transmitted": flushed_frames,
            "buffered_count": sum(len(c.offline_buffer) for c in self.crates),
        }


def generate_multi_fruit_dataset(
    fruits: tuple[str, ...] = SUPPORTED_FRUITS,
    batches_per_fruit: int = 16,
    steps_per_batch: int = 48,
    seed: int = 2026,
) -> pd.DataFrame:
    """Generate a balanced multi-fruit dataset across varied temperatures, baselines, and transit shocks."""
    rng = np.random.default_rng(seed)
    all_rows: List[Dict[str, Any]] = []

    scenarios = ("normal", "warm_chain_break", "rough_transit")
    for fruit in fruits:
        norm_fruit = normalize_fruit_type(fruit)
        profile = get_profile(norm_fruit)
        dt_hours = max(1.0, (profile.max_shelf_days * 1.15 * 24.0) / steps_per_batch)

        for b in range(batches_per_fruit):
            scenario = scenarios[b % len(scenarios)]
            base_mq3 = float(rng.uniform(380.0, 2400.0))
            base_mq135 = float(base_mq3 * rng.uniform(0.82, 1.15))
            amb_temp = float(rng.uniform(18.0, 32.0))
            amb_hum = float(rng.uniform(50.0, 82.0))
            sid = f"{norm_fruit.upper()}-SIM-{b + 1:02d}"

            crate = CrateSimState(
                specimen_id=sid,
                node_id=f"SIM-{norm_fruit.upper()}",
                fruit_type=norm_fruit,
                baseline_mq3=round(base_mq3, 1),
                baseline_mq135=round(base_mq135, 1),
                ambient_temp_c=amb_temp,
                ambient_humidity=amb_hum,
                scenario=scenario,
            )
            sim = MultiFruitSimulator(
                crates=[crate],
                seed=seed + profile.fruit_code * 100 + b,
                simulate_cellular_outages=False,
            )
            for s in range(steps_per_batch):
                res = sim.step(dt_hours=dt_hours)
                row = res["generated"][0]
                row["sample_id"] = f"{sid}-{s:04d}"
                row["group_id"] = sid
                row["spoilage_label"] = row.pop("true_label")
                row["remaining_days"] = row.pop("true_remaining_days")
                all_rows.append(row)

    return pd.DataFrame(all_rows)
