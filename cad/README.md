# FreshGuard Dual `11" × 6" × 5"` Cardboard CAD Package

Parametric 2D die-lines (`.dxf` + 1:1 `.svg`) and 3D solid CAD meshes (`.stl` + `.scad`) for the **2-Box Shared ESP32 + SIM + 2S 18650 Battery** enclosure in **3 mm B-flute corrugated cardboard**.

## Dimensions (Per Box)
- **Outer Box Size:** `11.0" × 6.0" × 5.0"` (`279.4 mm × 152.4 mm × 127.0 mm`)
- **Interior Clear Space:** `273.4 mm × 146.4 mm × 121.0 mm` (for `3.0 mm` cardboard)
- **Box 1 Master Electronics/Battery Bay:** `152.4 mm × 64.0 mm × 52.0 mm` (isolated from fruit moisture)
- **Box 2 Satellite Sensor Pod:** `76.0 mm × 42.0 mm × 38.0 mm`

## Generated Files (`cad/outputs/`)
| File | Format | Purpose |
| :--- | :--- | :--- |
| `box1_master_dieline.dxf` / `.svg` | DXF + 1:1 SVG | Master crate with MPU-6050 (`0x68`) mount, sniffing port, louvers & 8-wire umbilical exit |
| `box2_satellite_dieline.dxf` / `.svg` | DXF + 1:1 SVG | Satellite crate with MPU-6050 (`0x69`) mount, sniffing port, louvers & umbilical entry |
| `electronics_bay_dieline.dxf` / `.svg` | DXF + 1:1 SVG | Shared bay for ESP32, A7670C/SIM, 2S 18650 pack, SMA antenna & charging port |
| `box1_master_3d.stl`, `box2_satellite_3d.stl`, `freshguard_2box_assembly.stl` | Binary STL | 3D CAD assembly & individual sub-assemblies |
| `freshguard_crates.scad` | OpenSCAD | Parametric 3D source |

## Fabrication Steps
1. **Laser Cut / Print 1:1:** Open `.dxf` in LaserGRBL / LightBurn / AutoCAD (`CUT` = Red solid, `SCORE_FOLD` = Blue dashed), or tile/print `.svg` at 100% scale on A4/A3 sheets and spray-mount onto 3 mm corrugated cardboard.
2. **Score & Fold:** Lightly score along blue dashed creases (do not cut all the way through the outer liner) and fold walls `90°` upward.
3. **Mount Hardware:**
   - Zip-tie or M3-bolt Box 1 `MPU-6050 (AD0=GND, 0x68)` and Box 2 `MPU-6050 (AD0=3.3V, 0x69)` flat onto the base floor mount holes (`+Z` up).
   - Seat `MQ-3`, `MQ-135`, and `DHT22` facing the `32 × 32 mm` sniffing grilles.
   - Route the 8-wire umbilical (`≤ 0.6 m`) through the `18 × 12 mm` pass-through slots with zip-tie strain relief.

## Regenerating Custom Dimensions
```bash
python cad/generate_crate_cad.py --length 279.4 --width 152.4 --height 127.0 --thickness 3.0
```
