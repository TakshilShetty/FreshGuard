import struct
import xml.etree.ElementTree as ET

from cad.crate_spec import CrateDimensions
from cad.generate_crate_cad import build_crate_3d_parts, generate_all
from src.produce_profiles import SUPPORTED_FRUITS
from src.simulator import CrateSimState, MultiFruitSimulator, generate_multi_fruit_dataset


def test_simulator_battery_and_cellular_buffering():
    sim_cont = MultiFruitSimulator(
        crates=[CrateSimState("C1", "BOX-1", "banana")],
        seed=10,
        duty_cycled_heaters=False,
        simulate_cellular_outages=True,
    )
    sim_duty = MultiFruitSimulator(
        crates=[CrateSimState("C1", "BOX-1", "banana")],
        seed=10,
        duty_cycled_heaters=True,
        simulate_cellular_outages=True,
    )

    seen_outage = False
    seen_buffered_flush = False
    for _ in range(15):
        sim_cont.step(dt_hours=1.0)
        tick = sim_duty.step(dt_hours=1.0)
        if not tick["online"]:
            seen_outage = True
            assert tick["transmitted"] == []
            assert tick["buffered_count"] > 0
        elif seen_outage and any(f["conn_type"] == "sim_4g_buffered" for f in tick["transmitted"]):
            seen_buffered_flush = True

    assert seen_outage is True
    assert seen_buffered_flush is True
    # Duty-cycled heaters conserve significantly more battery than continuous heating
    assert sim_duty.shared_battery_pct > sim_cont.shared_battery_pct


def test_generate_multi_fruit_dataset_covers_all_entities():
    df = generate_multi_fruit_dataset(fruits=SUPPORTED_FRUITS, batches_per_fruit=3, steps_per_batch=10, seed=99)
    assert len(df) == len(SUPPORTED_FRUITS) * 3 * 10
    assert set(df["fruit_type"].unique()) == set(SUPPORTED_FRUITS)
    assert set(df["spoilage_label"].unique()).issubset({"FRESH", "RIPENING", "SPOILED"})
    assert (df["source"] == "synthetic_physics_v3").all()
    assert df["gas_mq135"].notna().all()


def test_cad_generator_produces_valid_11x6x5_dxf_svg_stl_scad(tmp_path):
    spec = CrateDimensions()
    # 11" x 6" x 5" in millimeters
    assert spec.length_mm == 279.4
    assert spec.width_mm == 152.4
    assert spec.height_mm == 127.0

    files = generate_all(spec=spec, out_dir=tmp_path)
    assert len(files) >= 10
    assert "sensor_guard_baffle_dxf" in files

    # Verify DXF structure & layers
    dxf_text = files["box1_master_dieline_dxf"].read_text(encoding="utf-8")
    assert "SECTION" in dxf_text
    assert "ENTITIES" in dxf_text
    assert "CUT" in dxf_text
    assert "SCORE_FOLD" in dxf_text
    assert dxf_text.strip().endswith("EOF")

    # Verify SVG is valid XML containing dimensions
    svg_text = files["box2_satellite_dieline_svg"].read_text(encoding="utf-8")
    root = ET.fromstring(svg_text)
    assert root.tag.endswith("svg")
    assert "279.4" in svg_text

    # Verify binary STL header + valid triangle count matching file size
    stl_bytes = files["assembly_stl"].read_bytes()
    tri_count = struct.unpack("<I", stl_bytes[80:84])[0]
    assert tri_count > 0
    assert len(stl_bytes) == 84 + tri_count * 50

    # Verify 3D parts dictionary contains shells, guard hoods, probes, leveled IMUs, electronics & wires
    parts = build_crate_3d_parts(spec)
    assert len(parts) == 8
    assert any("MPU-6050" in k for k in parts)
    assert any("Guard" in k for k in parts)
    scad_text = files["scad"].read_text(encoding="utf-8")
    assert "279.4" in scad_text and "152.4" in scad_text and "127.0" in scad_text
