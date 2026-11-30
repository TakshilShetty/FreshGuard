// FreshGuard Dual 11" x 6" x 5" Cardboard Assembly with Internal Layout (mm)
L = 279.4; W = 152.4; H = 127.0; t = 3.0;
sz = 94.0;

module box_shell() {
    difference() {
        cube([L, W, H]);
        translate([t, t, t]) cube([L - 2*t, W - 2*t, H]);
        // Upper Headspace Sensor Bulkhead Holes (MQ-3, DHT22, MQ-135)
        translate([-1, W/2 - 30, sz]) rotate([0, 90, 0]) cylinder(h=t+2, r=9, $fn=32);
        translate([-1, W/2 - 8, sz - 6.5]) cube([t+2, 16, 13]);
        translate([-1, W/2 + 30, sz]) rotate([0, 90, 0]) cylinder(h=t+2, r=9, $fn=32);
    }
}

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
translate([L + 105, 0, 0]) {
    color("Tan", 0.5) box_shell();
    color("Gold", 0.45) translate([t, W/2 - 48, sz - 22]) cube([30, 96, 44]);
    color("SlateBlue") translate([-34, W/2 - 10, 8]) cube([21, 16, 3.5]); // Leveled 0x69 IMU
}
