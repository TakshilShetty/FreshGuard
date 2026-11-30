"""Parametric 2D Die-Line (DXF + SVG) and Detailed 3D CAD (STL + OpenSCAD) Generator.

Physical Engineering Layout (each box 11" x 6" x 5" = 279.4 x 152.4 x 127.0 mm):
- Fruit stays inside the main chamber (with bottom drip pad).
- MQ-3, MQ-135 sensing barrels (Ø18mm) and DHT22 face protrude through the LEFT bulkhead at
  Z = 94 mm (upper headspace) behind a perforated cardboard guard cage so fruit cannot crush or
  wet them, while their PCBs & resistors remain dry inside the sealed side bay/pod.
- Both MPU-6050 gyro/accel modules mount strictly HORIZONTAL (+Z up, 0° pitch/roll) onto
  reinforced leveled shelves inside Box 1's Dry Bay (0x68) and Box 2's Dry Pod (0x69).
- An 8-wire umbilical harness links Box 1 Dry Bay -> Box 2 Dry Pod (5V, 3.3V, GND, SDA, SCL,
  MQ3_B2, MQ135_B2, DHT22_B2).

Usage:
    python cad/generate_crate_cad.py
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple
from xml.sax.saxutils import escape

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cad.crate_spec import CrateDimensions

OUTPUT_DIR = Path(__file__).resolve().parent / "outputs"


# ---------------------------------------------------------------------------
# 2D Vector Geometry Primitives (DXF + SVG)
# ---------------------------------------------------------------------------
class Drawing2D:
    """Collects CUT, SCORE_FOLD, and ANNOTATIONS primitives in millimeters."""

    def __init__(self, title: str) -> None:
        self.title = title
        self.lines: List[Tuple[str, float, float, float, float]] = []
        self.rects: List[Tuple[str, float, float, float, float]] = []
        self.circles: List[Tuple[str, float, float, float]] = []
        self.texts: List[Tuple[str, float, float, str, float]] = []

    def add_line(self, layer: str, x1: float, y1: float, x2: float, y2: float) -> None:
        self.lines.append((layer, x1, y1, x2, y2))

    def add_rect(self, layer: str, x: float, y: float, w: float, h: float) -> None:
        self.rects.append((layer, x, y, w, h))
        for x1, y1, x2, y2 in (
            (x, y, x + w, y),
            (x + w, y, x + w, y + h),
            (x + w, y + h, x, y + h),
            (x, y + h, x, y),
        ):
            self.add_line(layer, x1, y1, x2, y2)

    def add_circle(self, layer: str, cx: float, cy: float, r: float) -> None:
        self.circles.append((layer, cx, cy, r))

    def add_text(self, layer: str, x: float, y: float, text: str, size: float = 5.0) -> None:
        self.texts.append((layer, x, y, text, size))

    def bounds(self) -> Tuple[float, float, float, float]:
        xs: List[float] = []
        ys: List[float] = []
        for _, x1, y1, x2, y2 in self.lines:
            xs.extend((x1, x2))
            ys.extend((y1, y2))
        for _, cx, cy, r in self.circles:
            xs.extend((cx - r, cx + r))
            ys.extend((cy - r, cy + r))
        if not xs:
            return (0.0, 0.0, 100.0, 100.0)
        return (min(xs), min(ys), max(xs), max(ys))

    def to_dxf(self) -> str:
        """Export AutoCAD R12-compatible ASCII DXF in millimeters."""
        layer_colors = {"CUT": 1, "SCORE_FOLD": 5, "ANNOTATIONS": 3}
        out = [
            "0", "SECTION",
            "2", "HEADER",
            "9", "$ACADVER", "1", "AC1009",
            "9", "$INSUNITS", "70", "4",
            "0", "ENDSEC",
            "0", "SECTION",
            "2", "TABLES",
            "0", "TABLE",
            "2", "LAYER",
            "70", str(len(layer_colors)),
        ]
        for lname, color in layer_colors.items():
            out.extend([
                "0", "LAYER",
                "2", lname,
                "70", "0",
                "62", str(color),
                "6", "DASHED" if lname == "SCORE_FOLD" else "CONTINUOUS",
            ])
        out.extend(["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"])

        for layer, x1, y1, x2, y2 in self.lines:
            out.extend([
                "0", "LINE", "8", layer,
                "10", f"{x1:.3f}", "20", f"{y1:.3f}", "30", "0.0",
                "11", f"{x2:.3f}", "21", f"{y2:.3f}", "31", "0.0",
            ])
        for layer, cx, cy, r in self.circles:
            out.extend([
                "0", "CIRCLE", "8", layer,
                "10", f"{cx:.3f}", "20", f"{cy:.3f}", "30", "0.0",
                "40", f"{r:.3f}",
            ])
        for layer, x, y, text, size in self.texts:
            out.extend([
                "0", "TEXT", "8", layer,
                "10", f"{x:.3f}", "20", f"{y:.3f}", "30", "0.0",
                "40", f"{size:.2f}",
                "1", text,
            ])

        out.extend(["0", "ENDSEC", "0", "EOF"])
        return "\n".join(out) + "\n"

    def to_svg(self, pad: float = 15.0) -> str:
        """Export 1:1 millimeter SVG vector sheet."""
        min_x, min_y, max_x, max_y = self.bounds()
        vb_x, vb_y = min_x - pad, min_y - pad
        vb_w, vb_h = (max_x - min_x) + 2 * pad, (max_y - min_y) + 2 * pad

        styles = {
            "CUT": 'stroke="#D92B2B" stroke-width="0.6" fill="none"',
            "SCORE_FOLD": 'stroke="#1B6EF3" stroke-width="0.5" stroke-dasharray="4 3" fill="none"',
            "ANNOTATIONS": 'stroke="#1F7A4C" stroke-width="0.35" fill="none"',
        }
        parts = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{vb_w:.2f}mm" height="{vb_h:.2f}mm" '
            f'viewBox="{vb_x:.2f} {vb_y:.2f} {vb_w:.2f} {vb_h:.2f}">',
            f'  <title>{escape(self.title)}</title>',
            f'  <rect x="{vb_x:.2f}" y="{vb_y:.2f}" width="{vb_w:.2f}" height="{vb_h:.2f}" fill="#FFFDF7" stroke="none"/>',
        ]
        for layer, x1, y1, x2, y2 in self.lines:
            sy1, sy2 = max_y - (y1 - min_y), max_y - (y2 - min_y)
            parts.append(f'  <line x1="{x1:.2f}" y1="{sy1:.2f}" x2="{x2:.2f}" y2="{sy2:.2f}" {styles.get(layer, styles["CUT"])}/>')
        for layer, cx, cy, r in self.circles:
            scy = max_y - (cy - min_y)
            parts.append(f'  <circle cx="{cx:.2f}" cy="{scy:.2f}" r="{r:.2f}" {styles.get(layer, styles["CUT"])}/>')
        for layer, x, y, text, size in self.texts:
            sy = max_y - (y - min_y)
            parts.append(
                f'  <text x="{x:.2f}" y="{sy:.2f}" font-family="monospace" font-size="{size:.1f}" '
                f'fill="#17140D">{escape(text)}</text>'
            )
        parts.append("</svg>")
        return "\n".join(parts) + "\n"


def _add_bulkhead_sensor_ports(d: Drawing2D, x_wall_base: float, y_center: float, z_from_base: float, x_dir: float = -1.0) -> None:
    """Place MQ-3 (Ø18mm), DHT22 (16x13mm), and MQ-135 (Ø18mm) ports on the upper bulkhead."""
    px = x_wall_base + x_dir * z_from_base
    # MQ-3 barrel cutout (Ø18mm)
    d.add_circle("CUT", px, y_center - 30.0, 9.0)
    d.add_text("ANNOTATIONS", px - 10.0, y_center - 44.0, "MQ-3 (18mm)", 3.0)
    # DHT22 grid window (16x13mm)
    d.add_rect("CUT", px - 6.5, y_center - 8.0, 13.0, 16.0)
    d.add_text("ANNOTATIONS", px - 12.0, y_center + 11.0, "DHT22", 3.0)
    # MQ-135 barrel cutout (Ø18mm)
    d.add_circle("CUT", px, y_center + 30.0, 9.0)
    d.add_text("ANNOTATIONS", px - 12.0, y_center + 42.0, "MQ-135 (18mm)", 3.0)


def _build_box_dieline(spec: CrateDimensions, is_master: bool) -> Drawing2D:
    """Build unfolded cruciform + tuck-lid 2D dieline for an 11x6x5 in crate."""
    L, W, H = spec.length_mm, spec.width_mm, spec.height_mm
    flap, tuck = spec.flap_w_mm, spec.lid_tuck_mm
    tag = "BOX 1 MASTER (SHARED BAY + GUARD)" if is_master else "BOX 2 SATELLITE (SENSOR POD + GUARD)"
    d = Drawing2D(f"FreshGuard 11x6x5in Crate - {tag}")

    # Fold lines
    d.add_line("SCORE_FOLD", 0, 0, L, 0)
    d.add_line("SCORE_FOLD", 0, W, L, W)
    d.add_line("SCORE_FOLD", 0, 0, 0, W)
    d.add_line("SCORE_FOLD", L, 0, L, W)
    d.add_line("SCORE_FOLD", 0, W + H, L, W + H)
    d.add_line("SCORE_FOLD", 0, W + H + W, L, W + H + W)
    d.add_line("SCORE_FOLD", 0, 0, -H, 0)
    d.add_line("SCORE_FOLD", 0, W, -H, W)
    d.add_line("SCORE_FOLD", L, 0, L + H, 0)
    d.add_line("SCORE_FOLD", L, W, L + H, W)

    # Outer Cut Perimeter + dust-flap relief cuts
    d.add_line("CUT", -H, -flap, 0, -flap)
    d.add_line("CUT", -H, -flap, -H, W + flap)
    d.add_line("CUT", -H, W + flap, 0, W + flap)
    d.add_line("CUT", 0, -flap, 0, 0)
    d.add_line("CUT", 0, W, 0, W + flap)
    d.add_line("CUT", 0, 0, 0, -H)
    d.add_line("CUT", 0, -H, L, -H)
    d.add_line("CUT", L, -H, L, 0)
    d.add_line("CUT", L, -flap, L + H, -flap)
    d.add_line("CUT", L + H, -flap, L + H, W + flap)
    d.add_line("CUT", L + H, W + flap, L, W + flap)
    d.add_line("CUT", L, -flap, L, 0)
    d.add_line("CUT", L, W, L, W + H + W)
    d.add_line("CUT", 0, W + flap, 0, W + H + W)
    d.add_line("CUT", L, W + flap, L, W + H + W)
    d.add_line("CUT", L, W + H + W, L - 10, W + H + W + tuck)
    d.add_line("CUT", L - 10, W + H + W + tuck, 10, W + H + W + tuck)
    d.add_line("CUT", 10, W + H + W + tuck, 0, W + H + W)

    # Upper Headspace Sensor Ports on Left End Wall (Z = 94mm above Base)
    # Note: Left wall folds upward along X=0, so distance from X=0 in -X is Z height!
    _add_bulkhead_sensor_ports(d, x_wall_base=0.0, y_center=W / 2.0, z_from_base=spec.sniff_z_mm, x_dir=-1.0)

    # Perforated Guard Cage mounting tab slots on Left Wall (below & around sensor ports)
    d.add_rect("CUT", -spec.sniff_z_mm - 20.0, W / 2.0 - 52.0, 4.0, 12.0)
    d.add_rect("CUT", -spec.sniff_z_mm - 20.0, W / 2.0 + 40.0, 4.0, 12.0)
    d.add_text("ANNOTATIONS", -spec.sniff_z_mm - 22.0, W / 2.0 + 56.0, "GUARD TABS", 3.2)

    # Ventilation louvers on Front & Back walls
    for wall_y in (-H + 22.0, W + H - 30.0):
        for i in range(4):
            d.add_rect("CUT", 28.0 + i * 62.0, wall_y, 40.0, 8.0)

    # Umbilical wire pass-through slot
    if is_master:
        umb_x = -26.0  # Lower edge of Left Wall into Dry Bay (no wire crosses fruit chamber!)
        umb_y = 18.0
        d.add_rect("CUT", umb_x, umb_y, 14.0, 18.0)
        d.add_text("ANNOTATIONS", umb_x - 8, umb_y - 7, "DRY BAY HARNESS", 3.2)
    else:
        umb_x = -26.0
        umb_y = 18.0
        d.add_rect("CUT", umb_x, umb_y, 14.0, 18.0)
        d.add_text("ANNOTATIONS", umb_x - 8, umb_y - 7, "8-WIRE UMBILICAL IN", 3.2)

    d.add_text("ANNOTATIONS", 12, W / 2.0 + 16, tag, 4.8)
    d.add_text("ANNOTATIONS", 12, W / 2.0 + 7, f'FRUIT CHAMBER ONLY: 11" x 6" x 5" ({L:.1f} x {W:.1f} x {H:.1f} mm)', 4.0)
    d.add_text("ANNOTATIONS", 12, W / 2.0 - 2, "NO ELECTRONICS INSIDE CHAMBER — GUARDED SENSOR HEADS @ Z=94mm", 3.6)
    d.add_text("ANNOTATIONS", 12, W + H + W / 2.0, "TOP HINGED LID (SCORE & TUCK)", 4.6)
    return d


def _build_electronics_bay_dieline(spec: CrateDimensions) -> Drawing2D:
    """Build 2D dieline for Box 1 Dry Bay (Shared ESP32, SIM, 2S 18650, Bucks, Leveled MPU-6050)."""
    BL, BD, BH = spec.bay_length_mm, spec.bay_depth_mm, spec.bay_height_mm
    d = Drawing2D("Box 1 Dry Bay (ESP32 + SIM + 2S 18650 + Leveled MPU-6050 0x68)")

    d.add_line("SCORE_FOLD", 0, 0, BL, 0)
    d.add_line("SCORE_FOLD", 0, BH, BL, BH)
    d.add_line("SCORE_FOLD", 0, 0, 0, BH)
    d.add_line("SCORE_FOLD", BL, 0, BL, BH)
    d.add_line("SCORE_FOLD", 0, BH + BD, BL, BH + BD)
    for x1, y1, x2, y2 in (
        (-BD, 0, -BD, BH), (-BD, BH, 0, BH),
        (0, BH, 0, BH + BD + 18), (0, BH + BD + 18, BL, BH + BD + 18), (BL, BH + BD + 18, BL, BH),
        (BL, BH, BL + BD, BH), (BL + BD, BH, BL + BD, 0), (BL + BD, 0, BL, 0),
        (BL, 0, BL, -BD), (BL, -BD, 0, -BD), (0, -BD, 0, 0), (0, 0, -BD, 0),
    ):
        d.add_line("CUT", x1, y1, x2, y2)

    # Sensor bulkhead ports at Z=94mm (matching Box 1 Left Wall!)
    sz = spec.sniff_z_mm
    d.add_circle("CUT", BL / 2.0 - 30.0, sz, 9.0)
    d.add_rect("CUT", BL / 2.0 - 8.0, sz - 6.5, 16.0, 13.0)
    d.add_circle("CUT", BL / 2.0 + 30.0, sz, 9.0)
    d.add_text("ANNOTATIONS", 32.0, sz + 13.0, "MQ-3 (18mm)   DHT22   MQ-135 (18mm)", 3.2)

    # Leveled Horizontal Floor Shelf [0, BL] x [-BD, 0]: MPU-6050 (0x68) + 2S 18650 Pack
    imu_x, imu_y = 124.0, -BD / 2.0
    for dx in (-10.0, 10.0):
        for dy in (-7.5, 7.5):
            d.add_circle("CUT", imu_x + dx, imu_y + dy, 1.6)
    d.add_text("ANNOTATIONS", imu_x - 22.0, imu_y - 16.0, "LEVELED MPU-6050 (0x68) 0deg", 3.0)
    d.add_text("ANNOTATIONS", 12.0, -BD + 14.0, "2S 18650 PACK ZONE (STRAPPED FLAT)", 3.2)

    # Top Flap: SMA 4G Antenna Hole (Ø6.5mm)
    d.add_circle("CUT", 26.0, BH + BD / 2.0, 3.25)
    d.add_text("ANNOTATIONS", 12.0, BH + BD / 2.0 - 11.0, "SMA ANTENNA (6.5mm)", 3.2)

    # Right Side Flap: 8-Wire Umbilical Exit + USB/Charge Slot + LED/Buzzer
    d.add_rect("CUT", BL + 12.0, 18.0, 18.0, 12.0)
    d.add_text("ANNOTATIONS", BL + 8.0, 10.0, "8-WIRE UMBILICAL OUT", 2.8)
    d.add_rect("CUT", BL + 40.0, 42.0, 16.0, 10.0)
    d.add_circle("CUT", BL + 48.0, 74.0, 4.0)
    d.add_text("ANNOTATIONS", BL + 32.0, 82.0, "CHG + LED/BUZZ", 2.8)
    return d


def _build_sensor_guard_dieline(spec: CrateDimensions) -> Drawing2D:
    """Build perforated U-channel guard shield dieline protecting MQ/DHT heads inside fruit chamber."""
    GW, GD, GH = spec.guard_width_mm, spec.guard_depth_mm, spec.guard_height_mm
    d = Drawing2D("Perforated Fruit-Chamber Sensor Guard Cage (2x Cut One Per Box)")

    # Front face [0, GW] x [0, GH], Bottom [0, GW] x [-GD, 0], Top [0, GW] x [GH, GH+GD], Side tabs
    d.add_line("SCORE_FOLD", 0, 0, GW, 0)
    d.add_line("SCORE_FOLD", 0, GH, GW, GH)
    d.add_line("SCORE_FOLD", 0, 0, 0, GH)
    d.add_line("SCORE_FOLD", GW, 0, GW, GH)
    for x1, y1, x2, y2 in (
        (-GD, 0, -GD, GH), (-GD, GH, 0, GH),
        (0, GH, 0, GH + GD), (0, GH + GD, GW, GH + GD), (GW, GH + GD, GW, GH),
        (GW, GH, GW + GD, GH), (GW + GD, GH, GW + GD, 0), (GW + GD, 0, GW, 0),
        (GW, 0, GW, -GD), (GW, -GD, 0, -GD), (0, -GD, 0, 0), (0, 0, -GD, 0),
    ):
        d.add_line("CUT", x1, y1, x2, y2)

    # Perforated VOC diffusion slots (keep fruit out while letting gas & humidity circulate)
    for row_z in (10.0, 26.0):
        for col_x in (10.0, 30.0, 50.0, 70.0):
            d.add_rect("CUT", col_x, row_z, 14.0, 8.0)
    d.add_text("ANNOTATIONS", 4.0, -GD + 8.0, f"PERF GUARD ({GW:.0f}x{GD:.0f}x{GH:.0f}mm) PROTECTS MQ3/MQ135/DHT22", 2.8)
    return d


# ---------------------------------------------------------------------------
# 3D Solid Mesh Builders (Crate + Partition + Guard + Sensors + Leveled IMU + Wires)
# ---------------------------------------------------------------------------
def _box_triangles(x0: float, y0: float, z0: float, dx: float, dy: float, dz: float) -> Tuple[np.ndarray, np.ndarray]:
    verts = np.array([
        [x0,      y0,      z0],
        [x0 + dx, y0,      z0],
        [x0 + dx, y0 + dy, z0],
        [x0,      y0 + dy, z0],
        [x0,      y0,      z0 + dz],
        [x0 + dx, y0,      z0 + dz],
        [x0 + dx, y0 + dy, z0 + dz],
        [x0,      y0 + dy, z0 + dz],
    ], dtype=float)
    faces = np.array([
        [0, 2, 1], [0, 3, 2],
        [4, 5, 6], [4, 6, 7],
        [0, 1, 5], [0, 5, 4],
        [2, 3, 7], [2, 7, 6],
        [0, 4, 7], [0, 7, 3],
        [1, 2, 6], [1, 6, 5],
    ], dtype=int)
    return verts, faces


def _merge_parts(parts: List[Tuple[np.ndarray, np.ndarray]]) -> Tuple[np.ndarray, np.ndarray]:
    all_v, all_f = [], []
    offset = 0
    for v, f in parts:
        all_v.append(v)
        all_f.append(f + offset)
        offset += len(v)
    return np.vstack(all_v), np.vstack(all_f)


def build_crate_3d_parts(spec: CrateDimensions) -> Dict[str, Dict[str, Any]]:
    """Build detailed 3D assembly including dry bays, guard cages, leveled IMUs, electronics & wires."""
    L, W, H, t = spec.length_mm, spec.width_mm, spec.height_mm, spec.wall_t_mm
    gap = 105.0
    b2_ox = L + gap
    sz = spec.sniff_z_mm

    def open_crate_shell(ox: float) -> Tuple[np.ndarray, np.ndarray]:
        # Cutaway front wall low + transparent-friendly open top so internal guard/sensors are clearly visible
        return _merge_parts([
            _box_triangles(ox, 0.0, 0.0, L, W, t),                          # base
            _box_triangles(ox, 0.0, t, L, t, 36.0),                         # cutaway front lip
            _box_triangles(ox, W - t, t, L, t, H - t),                      # back wall
            _box_triangles(ox, t, t, t, W - 2 * t, H - t),                  # left bulkhead
            _box_triangles(ox + L - t, t, t, t, W - 2 * t, H - t),          # right wall
        ])

    def dry_shell(ox: float, depth: float, length: float, height: float) -> Tuple[np.ndarray, np.ndarray]:
        oy = (W - length) / 2.0
        return _merge_parts([
            _box_triangles(ox, oy, 0.0, depth, length, t),                  # dry floor
            _box_triangles(ox, oy, t, t, length, height - t),               # outer end
            _box_triangles(ox + t, oy + length - t, t, depth - t, t, height - t),  # back side
        ])

    # Cardboard shells & guard hoods
    b1_shell = open_crate_shell(0.0)
    b2_shell = open_crate_shell(b2_ox)
    bay_shell = dry_shell(-spec.bay_depth_mm, spec.bay_depth_mm, spec.bay_length_mm, spec.bay_height_mm)
    pod_shell = dry_shell(b2_ox - spec.pod_depth_mm, spec.pod_depth_mm, spec.pod_length_mm, spec.pod_height_mm)

    guard1 = _box_triangles(t, W / 2.0 - spec.guard_width_mm / 2.0, sz - 22.0, spec.guard_depth_mm, spec.guard_width_mm, spec.guard_height_mm)
    guard2 = _box_triangles(b2_ox + t, W / 2.0 - spec.guard_width_mm / 2.0, sz - 22.0, spec.guard_depth_mm, spec.guard_width_mm, spec.guard_height_mm)

    # Leveled Horizontal MPU-6050 Shelves + IMUs (Z = 8mm, 0 deg pitch/roll inside dry bays!)
    imu_shelf1 = _box_triangles(-46.0, 108.0, 3.0, 38.0, 34.0, 5.0)
    imu1 = _box_triangles(-38.0, 114.0, 8.0, 21.0, 16.0, 3.5)
    imu_shelf2 = _box_triangles(b2_ox - 42.0, W / 2.0 - 18.0, 3.0, 36.0, 36.0, 5.0)
    imu2 = _box_triangles(b2_ox - 34.0, W / 2.0 - 10.0, 8.0, 21.0, 16.0, 3.5)

    # Gas & Temp/Humidity Sensors (Barrels poke through bulkhead into guard; PCBs stay on dry side!)
    mq3_1 = _box_triangles(-16.0, W / 2.0 - 39.0, sz - 9.0, 32.0, 18.0, 18.0)
    mq135_1 = _box_triangles(-16.0, W / 2.0 + 21.0, sz - 9.0, 32.0, 18.0, 18.0)
    dht_1 = _box_triangles(-10.0, W / 2.0 - 8.0, sz - 6.5, 18.0, 16.0, 13.0)

    mq3_2 = _box_triangles(b2_ox - 16.0, W / 2.0 - 39.0, sz - 9.0, 32.0, 18.0, 18.0)
    mq135_2 = _box_triangles(b2_ox - 16.0, W / 2.0 + 21.0, sz - 9.0, 32.0, 18.0, 18.0)
    dht_2 = _box_triangles(b2_ox - 10.0, W / 2.0 - 8.0, sz - 6.5, 18.0, 16.0, 13.0)

    # Box 1 Dry Bay Core Electronics: 2S 18650 Pack, 2x Bucks, ESP32, SIM + Antenna
    bat_2s = _box_triangles(-70.0, 18.0, 6.0, 42.0, 74.0, 22.0)
    bucks = _box_triangles(-68.0, 18.0, 34.0, 26.0, 46.0, 14.0)
    esp32 = _box_triangles(-58.0, 56.0, 52.0, 28.0, 54.0, 8.0)
    sim_mod = _box_triangles(-66.0, 16.0, 76.0, 38.0, 46.0, 10.0)
    sim_ant = _box_triangles(-56.0, 26.0, 86.0, 8.0, 8.0, 44.0)

    # Color-coded Wire Harnesses + 8-Wire Umbilical Cable (Box 1 Dry Bay -> Box 2 Dry Pod)
    pwr_wires = _merge_parts([
        _box_triangles(-56.0, 36.0, 28.0, 4.0, 4.0, 24.0),   # 2S -> Bucks -> ESP32
        _box_triangles(-56.0, 36.0, 48.0, 4.0, 4.0, 28.0),   # Buck2 -> SIM 4.0V
    ])
    sensor_wires_b1 = _merge_parts([
        _box_triangles(-30.0, 56.0, 56.0, 14.0, 4.0, 36.0),  # ESP32 -> Box1 MQ/DHT
        _box_triangles(-34.0, 86.0, 11.5, 4.0, 30.0, 42.0),  # ESP32 -> Leveled IMU1
    ])
    umbilical_cable = _merge_parts([
        # Routed neatly around front/base dry channel from Box 1 Dry Bay -> Box 2 Dry Pod
        _box_triangles(-12.0, 8.0, 18.0, 294.0, 8.0, 6.0),
        _box_triangles(282.0, 8.0, 18.0, 58.0, W / 2.0 - 20.0, 6.0),
    ])

    return {
        "Box 1 & 2 Cardboard Shells (11x6x5 in)": {"vertices": _merge_parts([b1_shell, b2_shell])[0], "faces": _merge_parts([b1_shell, b2_shell])[1], "color": "#D4A36A", "opacity": 0.42},
        "Dry Bay & Pod Walls (Sealed from Fruit)": {"vertices": _merge_parts([bay_shell, pod_shell])[0], "faces": _merge_parts([bay_shell, pod_shell])[1], "color": "#B8864D", "opacity": 0.55},
        "Perforated Guard Hoods (Protect MQ/DHT)": {"vertices": _merge_parts([guard1, guard2])[0], "faces": _merge_parts([guard1, guard2])[1], "color": "#FFC531", "opacity": 0.45},
        "MQ-3 + MQ-135 + DHT22 (Headspace Probes)": {"vertices": _merge_parts([mq3_1, mq135_1, dht_1, mq3_2, mq135_2, dht_2])[0], "faces": _merge_parts([mq3_1, mq135_1, dht_1, mq3_2, mq135_2, dht_2])[1], "color": "#12B3A4", "opacity": 0.95},
        "Leveled MPU-6050 Shelves (0 deg, 0x68 & 0x69)": {"vertices": _merge_parts([imu_shelf1, imu1, imu_shelf2, imu2])[0], "faces": _merge_parts([imu_shelf1, imu1, imu_shelf2, imu2])[1], "color": "#6B5BE6", "opacity": 0.98},
        "ESP32 + A7670C SIM + Antenna (Dry Bay)": {"vertices": _merge_parts([esp32, sim_mod, sim_ant])[0], "faces": _merge_parts([esp32, sim_mod, sim_ant])[1], "color": "#2066B0", "opacity": 0.95},
        "2S 18650 Battery + Dual LM2596 Bucks": {"vertices": _merge_parts([bat_2s, bucks])[0], "faces": _merge_parts([bat_2s, bucks])[1], "color": "#2E8B57", "opacity": 0.95},
        "Power + Sensor + 8-Wire Umbilical": {"vertices": _merge_parts([pwr_wires, sensor_wires_b1, umbilical_cable])[0], "faces": _merge_parts([pwr_wires, sensor_wires_b1, umbilical_cable])[1], "color": "#E03C31", "opacity": 0.98},
    }


def write_binary_stl(path: Path, vertices: np.ndarray, faces: np.ndarray, header_text: str = "FreshGuard CAD") -> None:
    header = header_text.encode("ascii", errors="ignore")[:80].ljust(80, b" ")
    with path.open("wb") as f:
        f.write(header)
        f.write(struct.pack("<I", len(faces)))
        for tri in faces:
            v0, v1, v2 = vertices[tri[0]], vertices[tri[1]], vertices[tri[2]]
            normal = np.cross(v1 - v0, v2 - v0)
            norm = float(np.linalg.norm(normal))
            normal = (normal / norm) if norm > 1e-9 else np.array([0.0, 0.0, 1.0])
            f.write(struct.pack("<12fH", *normal, *v0, *v1, *v2, 0))


def build_openscad_source(spec: CrateDimensions) -> str:
    return f"""// FreshGuard Dual 11" x 6" x 5" Cardboard Assembly with Internal Layout (mm)
L = {spec.length_mm}; W = {spec.width_mm}; H = {spec.height_mm}; t = {spec.wall_t_mm};
sz = {spec.sniff_z_mm};

module box_shell() {{
    difference() {{
        cube([L, W, H]);
        translate([t, t, t]) cube([L - 2*t, W - 2*t, H]);
        // Upper Headspace Sensor Bulkhead Holes (MQ-3, DHT22, MQ-135)
        translate([-1, W/2 - 30, sz]) rotate([0, 90, 0]) cylinder(h=t+2, r=9, $fn=32);
        translate([-1, W/2 - 8, sz - 6.5]) cube([t+2, 16, 13]);
        translate([-1, W/2 + 30, sz]) rotate([0, 90, 0]) cylinder(h=t+2, r=9, $fn=32);
    }}
}}

// Box 1 + Dry Bay + Guard + Leveled IMU (0x68)
color("BurlyWood", 0.5) box_shell();
color("Gold", 0.45) translate([t, W/2 - 48, sz - 22]) cube([30, 96, 44]);
color("Teal") translate([-16, W/2 - 30, sz]) rotate([0, 90, 0]) cylinder(h=32, r=8.5, $fn=24);
color("Teal") translate([-16, W/2 + 30, sz]) rotate([0, 90, 0]) cylinder(h=32, r=8.5, $fn=24);
color("SlateBlue") translate([-38, 114, 8]) cube([21, 16, 3.5]); // Leveled 0x68 IMU
color("SeaGreen") translate([-70, 18, 6]) cube([42, 74, 22]);   // 2S 18650 Pack
color("RoyalBlue") translate([-58, 56, 52]) cube([28, 54, 8]);   // ESP32
color("SteelBlue") translate([-66, 16, 76]) cube([38, 46, 10]);  // SIM Module

// Box 2 + Dry Pod + Leveled IMU (0x69)
translate([L + 105, 0, 0]) {{
    color("Tan", 0.5) box_shell();
    color("Gold", 0.45) translate([t, W/2 - 48, sz - 22]) cube([30, 96, 44]);
    color("SlateBlue") translate([-34, W/2 - 10, 8]) cube([21, 16, 3.5]); // Leveled 0x69 IMU
}}
"""


def generate_all(spec: CrateDimensions | None = None, out_dir: Path = OUTPUT_DIR) -> Dict[str, Path]:
    spec = spec or CrateDimensions()
    out_dir.mkdir(parents=True, exist_ok=True)

    d_box1 = _build_box_dieline(spec, is_master=True)
    d_box2 = _build_box_dieline(spec, is_master=False)
    d_bay = _build_electronics_bay_dieline(spec)
    d_guard = _build_sensor_guard_dieline(spec)

    files: Dict[str, Path] = {}
    for name, drawing in (
        ("box1_master_dieline", d_box1),
        ("box2_satellite_dieline", d_box2),
        ("electronics_bay_dieline", d_bay),
        ("sensor_guard_baffle", d_guard),
    ):
        dxf_p = out_dir / f"{name}.dxf"
        svg_p = out_dir / f"{name}.svg"
        dxf_p.write_text(drawing.to_dxf(), encoding="utf-8")
        svg_p.write_text(drawing.to_svg(), encoding="utf-8")
        files[f"{name}_dxf"] = dxf_p
        files[f"{name}_svg"] = svg_p

    parts = build_crate_3d_parts(spec)
    all_v, all_f = _merge_parts([(p["vertices"], p["faces"]) for p in parts.values()])

    for fname, subkeys in (
        ("box1_master_3d.stl", ("Box 1 & 2 Cardboard Shells (11x6x5 in)", "Dry Bay & Pod Walls (Sealed from Fruit)", "MQ-3 + MQ-135 + DHT22 (Headspace Probes)", "Leveled MPU-6050 Shelves (0 deg, 0x68 & 0x69)")),
        ("box2_satellite_3d.stl", ("Box 1 & 2 Cardboard Shells (11x6x5 in)", "Perforated Guard Hoods (Protect MQ/DHT)")),
    ):
        sub_v, sub_f = _merge_parts([(parts[k]["vertices"], parts[k]["faces"]) for k in subkeys])
        p = out_dir / fname
        write_binary_stl(p, sub_v, sub_f, f"FreshGuard {fname}")
        files[fname.replace(".stl", "").replace("_3d", "_stl")] = p

    asm_stl = out_dir / "freshguard_2box_assembly.stl"
    write_binary_stl(asm_stl, all_v, all_f, "FreshGuard Detailed 2-Box Assembly")
    files["assembly_stl"] = asm_stl

    scad_p = out_dir / "freshguard_crates.scad"
    scad_p.write_text(build_openscad_source(spec), encoding="utf-8")
    files["scad"] = scad_p

    return files


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate FreshGuard 11x6x5 in dual-box CAD files")
    ap.add_argument("--length", type=float, default=279.4)
    ap.add_argument("--width", type=float, default=152.4)
    ap.add_argument("--height", type=float, default=127.0)
    ap.add_argument("--thickness", type=float, default=3.0)
    args = ap.parse_args()

    spec = CrateDimensions(length_mm=args.length, width_mm=args.width, height_mm=args.height, wall_t_mm=args.thickness)
    files = generate_all(spec)
    print("Generated detailed FreshGuard 11x6x5in CAD artifacts:")
    for k, p in files.items():
        print(f"  - {k}: {p}")


if __name__ == "__main__":
    main()
