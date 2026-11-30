"""Parametric physical specifications for FreshGuard dual 11" x 6" x 5" cardboard crates.

Physical zoning per 11" x 6" x 5" (279.4 x 152.4 x 127.0 mm) box:
1. Fruit Chamber:        Main volume, separated from sensors by a perforated upper guard cage.
2. Sensor Sniff Zone:    Upper headspace (Z = 72..116 mm) — only MQ-3, MQ-135 barrels and DHT22
                         face protrude through the bulkhead behind a protective perforated shield.
3. Sealed Dry Pod / Bay: Houses ESP32, A7670C/SIM, 2S 18650 battery, dual LM2596 bucks,
                         1000uF cap, sensor PCBs, and the leveled horizontal MPU-6050 shelf.
"""
from __future__ import annotations

from dataclasses import dataclass

INCH_TO_MM = 25.4


@dataclass(frozen=True)
class CrateDimensions:
    length_mm: float = round(11.0 * INCH_TO_MM, 1)  # 279.4 mm
    width_mm: float = round(6.0 * INCH_TO_MM, 1)    # 152.4 mm
    height_mm: float = round(5.0 * INCH_TO_MM, 1)   # 127.0 mm
    wall_t_mm: float = 3.0
    kerf_mm: float = 0.2
    bend_allowance_mm: float = 1.5
    flap_w_mm: float = 28.0
    lid_tuck_mm: float = 24.0

    # Box 1 Shared Dry Electronics, SIM & 2S 18650 Bay (full 6" x 5" profile on left end X < 0)
    bay_length_mm: float = 152.4
    bay_depth_mm: float = 78.0
    bay_height_mm: float = 124.0

    # Box 2 Compact Dry Sensor Pod (mounted on Box 2 left end, holds sensor PCBs + leveled IMU)
    pod_length_mm: float = 104.0
    pod_depth_mm: float = 48.0
    pod_height_mm: float = 114.0

    # Perforated Fruit-Guard Hood inside chamber protecting MQ-3, MQ-135, DHT22 heads
    guard_width_mm: float = 96.0
    guard_depth_mm: float = 30.0
    guard_height_mm: float = 44.0
    sniff_z_mm: float = 94.0  # Upper headspace height (away from fruit juice at bottom)

    # Leveled Horizontal MPU-6050 Shelf height inside Dry Bay / Pod (0 deg pitch/roll)
    imu_shelf_z_mm: float = 8.0

    @property
    def interior_length_mm(self) -> float:
        return round(self.length_mm - 2 * self.wall_t_mm, 1)

    @property
    def interior_width_mm(self) -> float:
        return round(self.width_mm - 2 * self.wall_t_mm, 1)

    @property
    def interior_height_mm(self) -> float:
        return round(self.height_mm - 2 * self.wall_t_mm, 1)
