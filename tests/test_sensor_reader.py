import pandas as pd
from src.data_manager import save_dataset
from src.data_validator import validate_sensor_data
from src.sensor_reader import StreamParser, build_dataframe, parse_line


def test_parse_good_line():
    assert parse_line("1850,26.4,61.2\r\n") == {"gas_raw": 1850, "temperature_c": 26.4, "humidity_percent": 61.2}


def test_parse_rejects_garbage():
    for bad in ["", "gas_raw,temperature_c,humidity_percent", "1,2", "a,b,c", "9999,25,50", "1800,25,150", "1800,nan,50"]:
        assert parse_line(bad) is None


def test_parse_10_field_imu_line():
    # ms,gas,temp,hum,ax,ay,az,gx,gy,gz  (accel in g, at rest ~1 g)
    r = parse_line("158000,1500,28.90,60.20,0.02,-0.01,1.00,-0.052,0.126,0.044")
    assert r["gas_raw"] == 1500 and r["temperature_c"] == 28.9 and r["humidity_percent"] == 60.2
    assert abs(r["shock_g"] - 1.0) < 0.05 and r["gyro_z"] == 0.044


def test_parse_json_line_from_dual_box_firmware():
    line = ('{"node_id":"BOX-1","fruit_type":"banana","gas_raw":1500,"temperature_c":28.9,'
            '"humidity_percent":60.2,"accel_x":0.02,"accel_y":-0.01,"accel_z":1.0,'
            '"gyro_x":-0.5,"gyro_y":0.1,"gyro_z":0.2,"shock_g":1.0,"pitch_deg":-1.1,"roll_deg":0.6,'
            '"conn_type":"usb_serial"}')
    r = parse_line(line)
    assert r["node_id"] == "BOX-1" and r["fruit_type"] == "banana" and r["gas_raw"] == 1500
    assert r["gyro_x"] == -0.5 and r["shock_g"] == 1.0 and r["conn_type"] == "usb_serial"
    assert "gas_mq135" not in r  # MQ-135 not wired in phase 1
    assert parse_line("# [BOX-1] I2C 0x68 | WHO_AM_I=0x70") is None


def test_parse_json_line_with_mq135_and_colour():
    line = ('{"node_id":"BOX-1","fruit_type":"banana","gas_raw":3357,"temperature_c":30.1,'
            '"humidity_percent":55.7,"gas_mq135":736,"lux":28.7,"color_r":37,"color_g":35,'
            '"color_b":31,"color_c":81,"conn_type":"usb_serial"}')
    r = parse_line(line)
    assert r["gas_mq135"] == 736 and r["lux"] == 28.7
    assert (r["color_r"], r["color_g"], r["color_b"], r["color_c"]) == (37, 35, 31, 81)


def test_real_rows_validate_and_save(tmp_path):
    rows = [{"timestamp": f"2026-10-29 10:00:{i:02d}", "gas_raw": 1800 + i, "temperature_c": 26.0, "humidity_percent": 60.0} for i in range(5)]
    df = build_dataframe(rows, "BANANA-001")
    assert "spoilage_label" not in df.columns
    assert validate_sensor_data(df, expected_origin="real").is_valid
    assert save_dataset(df, tmp_path / "data" / "raw" / "t.csv", origin="real").saved


def test_stream_parser_csv_and_multiline():
    parser = StreamParser()
    # Test CSV parsing
    csv_row = parser.feed("1920,25.4,62.1\n")
    assert csv_row == {"gas_raw": 1920, "temperature_c": 25.4, "humidity_percent": 62.1}

    # Test multiline block parsing
    assert parser.feed("-------------------------\n") is None
    assert parser.feed("MQ-3 Sensor Value: 914\n") is None
    assert parser.feed("Temperature: 28.80 °C\n") is None
    res = parser.feed("Humidity: 52.30 %\n")
    assert res == {"gas_raw": 914, "temperature_c": 28.8, "humidity_percent": 52.3}

