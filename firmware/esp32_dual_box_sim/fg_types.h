#pragma once
#include <stdint.h>
#include <Adafruit_MPU6050.h>

enum ImuDriverMode { IMU_NONE = 0, IMU_ADAFRUIT = 1, IMU_RAW_CLONE = 2 };
enum HeaterState   { H_CONTINUOUS = 0, H_SLEEP = 1, H_WARMING = 2 };

struct BoxImu {
  uint8_t addr;
  uint8_t who_am_i;
  ImuDriverMode mode;
  Adafruit_MPU6050 dev;
  float ax, ay, az;
  float gx, gy, gz;
  float shock_g;
  float peak_shock_g;
  float raw_pitch_deg, raw_roll_deg;
  float pitch_zero_deg, roll_zero_deg;
  float pitch_deg, roll_deg;
};

struct BoxReading {
  const char* node_id;
  char fruit[16];
  bool has_mq135;
  int gas_mq3;
  int gas_mq135;
  float temp_c;
  float hum_pct;
  bool has_imu;
  float ax, ay, az;
  float gx, gy, gz;
  float shock_g;
  float pitch_deg, roll_deg;
  bool has_vbat;
  float vbat_v;
  float battery_pct;
  bool has_rssi;
  int rssi_dbm;
};
