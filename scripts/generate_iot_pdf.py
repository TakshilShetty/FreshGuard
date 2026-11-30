"""Generate professional, high-impact IoT Wiring and Warnings PDF guide for FreshGuard hardware teammates."""
import os
import sys
from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether, HRFlowable
)
from reportlab.pdfgen import canvas

class NumberedCanvas(canvas.Canvas):
    """Canvas for adding running headers and 'Page X of Y' footers."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_page_decorations(num_pages)
            super().showPage()
        super().save()

    def draw_page_decorations(self, page_count):
        self.saveState()
        # Top running header (except page 1)
        if self._pageNumber > 1:
            self.setFont("Helvetica", 8)
            self.setFillColor(colors.HexColor("#64748b"))
            self.drawString(40, 810, "FreshGuard IoT Smart Crate — Hardware Assembly & Wiring Guide")
            self.drawRightString(555, 810, "CONFIDENTIAL / HARDWARE LAB ONLY")
            self.setStrokeColor(colors.HexColor("#cbd5e1"))
            self.setLineWidth(0.5)
            self.line(40, 804, 555, 804)

        # Bottom footer
        self.setFont("Helvetica-Bold", 8)
        self.setFillColor(colors.HexColor("#0f766e"))
        self.drawString(40, 25, "FreshGuard v2.0 | Dual-Box IoT Telemetry (Banana + Egg)")
        self.setFont("Helvetica", 8)
        self.setFillColor(colors.HexColor("#64748b"))
        self.drawRightString(555, 25, f"Page {self._pageNumber} of {page_count}")
        self.setStrokeColor(colors.HexColor("#cbd5e1"))
        self.setLineWidth(0.5)
        self.line(40, 35, 555, 35)
        self.restoreState()


def build_pdf(output_path: str):
    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=46,
        bottomMargin=46,
    )

    styles = getSampleStyleSheet()
    
    # Custom Palette
    c_primary = colors.HexColor("#0f172a")     # Dark slate
    c_danger_bg = colors.HexColor("#fef2f2")   # Light red
    c_danger_bd = colors.HexColor("#dc2626")   # Bold red
    c_warn_bg = colors.HexColor("#fffbeb")     # Light amber
    c_warn_bd = colors.HexColor("#d97706")     # Amber
    c_teal_bg = colors.HexColor("#f0fdfa")     # Light teal
    c_teal_bd = colors.HexColor("#0d9488")     # Teal
    c_border = colors.HexColor("#e2e8f0")

    # Typography Styles
    title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=20,
        leading=24,
        textColor=c_primary,
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "DocSub",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=14,
        textColor=colors.HexColor("#0f766e"),
        spaceAfter=12,
    )
    h1_style = ParagraphStyle(
        "Heading1_Custom",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=17,
        textColor=colors.HexColor("#1e293b"),
        spaceBefore=10,
        spaceAfter=6,
    )
    h2_style = ParagraphStyle(
        "Heading2_Custom",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=14,
        textColor=colors.HexColor("#0f766e"),
        spaceBefore=8,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "Body_Custom",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor("#334155"),
    )
    body_bold = ParagraphStyle(
        "Body_Bold",
        parent=body_style,
        fontName="Helvetica-Bold",
    )
    danger_title = ParagraphStyle(
        "DangerTitle",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=12,
        textColor=colors.HexColor("#b91c1c"),
    )
    danger_body = ParagraphStyle(
        "DangerBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor("#7f1d1d"),
    )
    code_style = ParagraphStyle(
        "CodeText",
        parent=styles["Normal"],
        fontName="Courier",
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#0f172a"),
    )
    table_header = ParagraphStyle(
        "TableHead",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        textColor=colors.white,
        alignment=1, # Center
    )
    table_cell = ParagraphStyle(
        "TableCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7.5,
        leading=9.5,
        textColor=colors.HexColor("#1e293b"),
    )
    table_cell_bold = ParagraphStyle(
        "TableCellBold",
        parent=table_cell,
        fontName="Helvetica-Bold",
    )

    story = []

    # Title & Metadata
    story.append(Paragraph("FRESHGUARD IoT HARDWARE & WIRING GUIDE", title_style))
    story.append(Paragraph("DUAL-COMPARTMENT SMART CRATE (BANANA + EGG + TRANSIT) | LAB ASSEMBLY MANUAL", subtitle_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#0f766e"), spaceAfter=8))

    # SECTION: CRITICAL WARNINGS (THE "SHIT YOU WILL BREAK" SECTION)
    story.append(Paragraph("🚨 CRITICAL WARNINGS — READ BEFORE TOUCHING ANY WIRE!", h1_style))
    
    warning_data = [
        [
            Paragraph("<b>FATAL TRAP #1: DIRECT 5V ON SIM800L DESTROYS IT IMMEDIATELY</b>", danger_title),
        ],
        [
            Paragraph(
                "• <b>Absolute Max Voltage for SIM800L is 4.4V</b>. If you connect it directly to the 5V power bank or ESP32 5V rail, the SIM800L chipset will burn out permanently.<br/>"
                "• <b>ESP32 3.3V Pin CANNOT power it either</b>: When the SIM module transmits to the cellular tower, it draws up to <b>2.0A peak spikes</b>. The ESP32 3.3V regulator maxes out at 500mA–800mA and will immediately brown out / reboot in an infinite boot loop.<br/>"
                "• <b>CORRECT METHOD:</b> Power the SIM800L strictly from the <b>LM2596 Buck Converter tuned to 3.9V – 4.0V</b>.",
                danger_body,
            )
        ],
        [
            Paragraph("<b>FATAL TRAP #2: TUNE LM2596 VOLTAGE BEFORE PLUGGING IN SIM800L</b>", danger_title),
        ],
        [
            Paragraph(
                "• Out of the box, blue LM2596 buck converters are often set to 12V or 5V by default.<br/>"
                "• <b>MANDATORY STEP:</b> Connect Power Bank 5V to LM2596 IN+ and IN-. Put your multimeter probes on OUT+ and OUT-. Turn the brass screw counter-clockwise until your multimeter reads <b>3.95V – 4.00V</b>. <u>ONLY AFTER VERIFYING 4.0V on multimeter</u> should you solder/wire OUT+ to SIM800L VCC!",
                danger_body,
            )
        ],
        [
            Paragraph("<b>FATAL TRAP #3: COMMON GROUND RULE (CONNECT ALL GNDs TOGETHER)</b>", danger_title),
        ],
        [
            Paragraph(
                "• All grounds MUST be tied together: <b>Power Bank GND = LM2596 IN- = LM2596 OUT- = ESP32 GND = Sensor GNDs</b>.<br/>"
                "• If SIM800L GND is isolated from ESP32 GND, the UART serial signals (GPIO16/17) will float, garble, and fail to send AT commands.",
                danger_body,
            )
        ],
        [
            Paragraph("<b>FATAL TRAP #4: MQ SENSOR ANALOG DIVIDER & ADC1 PIN ENFORCEMENT</b>", danger_title),
        ],
        [
            Paragraph(
                "• MQ-3 and MQ-135 analog outputs (AO) swing up to 5.0V. <b>ESP32 ADC pins accept max 3.3V</b>. Direct 5V connection degrades the ESP32 ADC. Use the included 10k/20k resistor voltage dividers.<br/>"
                "• <b>ADC2 TRAP:</b> Do NOT use pins on ADC2 (GPIO 2, 4, 12, 13, 14, 15, 25, 26, 27) for analog reads because ESP32 hardware disables ADC2 when Wi-Fi is active. You MUST use <b>GPIO34 (MQ-3)</b> and <b>GPIO35 (MQ-135)</b> on ADC1!",
                danger_body,
            )
        ],
    ]
    
    t_warn = Table(warning_data, colWidths=[522])
    t_warn.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), c_danger_bg),
        ("BOX", (0, 0), (-1, -1), 1.5, c_danger_bd),
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, c_danger_bd),
        ("LINEBELOW", (0, 1), (-1, 1), 1, c_danger_bd),
        ("LINEBELOW", (0, 2), (-1, 2), 0.5, c_danger_bd),
        ("LINEBELOW", (0, 3), (-1, 3), 1, c_danger_bd),
        ("LINEBELOW", (0, 4), (-1, 4), 0.5, c_danger_bd),
        ("LINEBELOW", (0, 5), (-1, 5), 1, c_danger_bd),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(t_warn)
    story.append(Spacer(1, 8))

    # SECTION: POWER DISTRIBUTION ARCHITECTURE
    story.append(Paragraph("⚡ POWER DISTRIBUTION SCHEMATIC (10,000 mAh POWER BANK)", h1_style))
    p_power = Paragraph(
        "The system runs entirely off a standard 10,000 mAh USB Power Bank (5.0V). Dual rails are created: a <b>5.0V Main Rail</b> for ESP32 and MQ heaters, and an isolated high-current <b>4.0V Rail</b> via LM2596 for the SIM800L module.",
        body_style,
    )
    story.append(p_power)
    story.append(Spacer(1, 4))

    power_flow = [
        [
            Paragraph("<b>SOURCE:</b> 10,000 mAh Power Bank (5.0V USB)", table_cell_bold),
            Paragraph("<b>BRANCH 1: 5.0V Direct Rail</b><br/>• ESP32 'VIN' (or 5V) Pin<br/>• MQ-3 VCC (Heater)<br/>• MQ-135 VCC (Heater)", table_cell),
            Paragraph("<b>BRANCH 2: LM2596 Step-Down (4.0V Rail)</b><br/>• LM2596 IN+ ← Power Bank 5V<br/>• LM2596 OUT+ (4.0V) → SIM800L VCC<br/>• Common GND across entire system", table_cell),
        ]
    ]
    t_power = Table(power_flow, colWidths=[160, 180, 182])
    t_power.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), c_teal_bg),
        ("BOX", (0, 0), (-1, -1), 1, c_teal_bd),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, c_teal_bd),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t_power)
    story.append(Spacer(1, 8))

    # SECTION: RESISTOR ALLOCATION
    story.append(Paragraph("🧮 EXACT ALLOCATION OF THE 6 RESISTORS", h1_style))
    resistor_rows = [
        [
            Paragraph("<b>Resistor</b>", table_header),
            Paragraph("<b>Target Circuit</b>", table_header),
            Paragraph("<b>Recommended Value</b>", table_header),
            Paragraph("<b>Wiring Function & Placement</b>", table_header),
        ],
        [
            Paragraph("<b>R1 & R2</b>", table_cell_bold),
            Paragraph("MQ-3 Analog Divider", table_cell),
            Paragraph("10 kΩ + 20 kΩ<br/><i>(or two 10 kΩ)</i>", table_cell),
            Paragraph("MQ-3 AO (0-5V) → R1 → <b>GPIO34</b> → R2 → GND.<br/>Scales 5V down to 3.3V (or 2.5V) safe for ESP32 ADC1.", table_cell),
        ],
        [
            Paragraph("<b>R3 & R4</b>", table_cell_bold),
            Paragraph("MQ-135 Analog Divider", table_cell),
            Paragraph("10 kΩ + 20 kΩ<br/><i>(or two 10 kΩ)</i>", table_cell),
            Paragraph("MQ-135 AO (0-5V) → R3 → <b>GPIO35</b> → R4 → GND.<br/>Scales 5V down to 3.3V (or 2.5V) safe for ESP32 ADC1.", table_cell),
        ],
        [
            Paragraph("<b>R5</b>", table_cell_bold),
            Paragraph("DHT Temp/Humidity", table_cell),
            Paragraph("4.7 kΩ to 10 kΩ", table_cell),
            Paragraph("Pull-up resistor placed between DHT DATA line (<b>GPIO4</b>) and ESP32 3.3V rail. Prevents signal float.", table_cell),
        ],
        [
            Paragraph("<b>R6</b>", table_cell_bold),
            Paragraph("SIM800L RX Protection", table_cell),
            Paragraph("1 kΩ to 2.2 kΩ", table_cell),
            Paragraph("Series resistor between ESP32 TX2 (<b>GPIO17</b>) and SIM800L RXD pin. Protects SIM800L 2.8V logic.", table_cell),
        ],
    ]
    t_res = Table(resistor_rows, colWidths=[55, 110, 100, 257])
    t_res.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, c_border),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_res)

    # PAGE 2: COMPLETE MASTER WIRING TABLE & TESTING
    story.append(PageBreak())

    story.append(Paragraph("📌 COMPLETE MASTER PINOUT & CONNECTION TABLE", h1_style))
    story.append(Paragraph("Wire all 14 components strictly to the designated ESP32 pins below. All grounds tie together.", body_style))
    story.append(Spacer(1, 4))

    pin_rows = [
        [
            Paragraph("<b>Module / Part</b>", table_header),
            Paragraph("<b>Module Pin</b>", table_header),
            Paragraph("<b>ESP32 Pin / Power Rail</b>", table_header),
            Paragraph("<b>Compartment</b>", table_header),
            Paragraph("<b>Signal Role / Engineering Note</b>", table_header),
        ],
        [
            Paragraph("<b>MQ-3 Gas</b>", table_cell_bold),
            Paragraph("VCC<br/>GND<br/>AO", table_cell),
            Paragraph("5.0V Rail<br/>Common GND<br/><b>GPIO34 (ADC1_CH6)</b>", table_cell_bold),
            Paragraph("Box 1 (Banana)", table_cell),
            Paragraph("Heater needs 5V. AO through 10k/20k voltage divider to GPIO34. Tracks fermentation alcohol.", table_cell),
        ],
        [
            Paragraph("<b>TCS34725 Color</b>", table_cell_bold),
            Paragraph("VIN<br/>GND<br/>SDA<br/>SCL<br/>LED", table_cell),
            Paragraph("<b>3.3V Rail</b><br/>Common GND<br/><b>GPIO21</b> (SDA)<br/><b>GPIO22</b> (SCL)<br/>3.3V (or open)", table_cell_bold),
            Paragraph("Box 1 (Banana)", table_cell),
            Paragraph("Hardware I²C. Face sensor at banana peel inside crate. LED illuminates peel for true RGB readings.", table_cell),
        ],
        [
            Paragraph("<b>MQ-135 Gas</b>", table_cell_bold),
            Paragraph("VCC<br/>GND<br/>AO", table_cell),
            Paragraph("5.0V Rail<br/>Common GND<br/><b>GPIO35 (ADC1_CH7)</b>", table_cell_bold),
            Paragraph("Box 2 (Egg)", table_cell),
            Paragraph("Heater needs 5V. AO through 10k/20k voltage divider to GPIO35. Measures H2S & NH3 rotten egg gas.", table_cell),
        ],
        [
            Paragraph("<b>Load Cell (Egg)</b>", table_cell_bold),
            Paragraph("Red / Black<br/>White / Green", table_cell),
            Paragraph("HX711 E+ / E-<br/>HX711 A- / A+", table_cell_bold),
            Paragraph("Box 2 (Egg)", table_cell),
            Paragraph("Wheatstone strain gauge. Red=Exc+, Black=Exc-, White=Sig-, Green=Sig+. Mount under egg tray.", table_cell),
        ],
        [
            Paragraph("<b>HX711 Amplifier</b>", table_cell_bold),
            Paragraph("VCC / GND<br/>DT (Data)<br/>SCK (Clock)", table_cell),
            Paragraph("3.3V / GND<br/><b>GPIO18</b><br/><b>GPIO19</b>", table_cell_bold),
            Paragraph("Box 2 (Egg)", table_cell),
            Paragraph("24-bit ADC amplifier. Reads micro-weight changes (moisture evaporation & egg breakage).", table_cell),
        ],
        [
            Paragraph("<b>DHT11 / DHT22</b>", table_cell_bold),
            Paragraph("VCC / GND<br/>DATA", table_cell),
            Paragraph("3.3V / GND<br/><b>GPIO4</b> (with 4.7kΩ)", table_cell_bold),
            Paragraph("Shared Partition", table_cell),
            Paragraph("Ambient crate microclimate. Temperature drives biochemical Arrhenius spoilage acceleration.", table_cell),
        ],
        [
            Paragraph("<b>SW-420 Vibration</b>", table_cell_bold),
            Paragraph("VCC / GND<br/>DO (Digital)", table_cell),
            Paragraph("3.3V / GND<br/><b>GPIO23</b> (Interrupt)", table_cell_bold),
            Paragraph("Crate Chassis", table_cell),
            Paragraph("Digital shock sensor. Hardware interrupt counts transit road bumps, potholes, and drops.", table_cell),
        ],
        [
            Paragraph("<b>SIM800L GSM</b>", table_cell_bold),
            Paragraph("VCC<br/>GND<br/>TXD<br/>RXD<br/>Antenna", table_cell),
            Paragraph("<b>LM2596 OUT+ (4.0V)</b><br/>Common GND<br/><b>GPIO16 (RX2)</b><br/><b>GPIO17 (TX2)</b><br/>SMA/Spring rod", table_cell_bold),
            Paragraph("Electronics Bay", table_cell),
            Paragraph("Hardware UART2 (9600 baud). Cellular GPRS uploads JSON directly to freshguard.xqv91.shop.", table_cell),
        ],
        [
            Paragraph("<b>Airtel SIM</b>", table_cell_bold),
            Paragraph("Micro-SIM slot", table_cell),
            Paragraph("SIM800L Holder", table_cell_bold),
            Paragraph("SIM800L Module", table_cell),
            Paragraph("APN: <b>airtelgprs.com</b>. Insert with gold contacts down, notched corner matching silkscreen.", table_cell),
        ],
    ]
    t_pin = Table(pin_rows, colWidths=[85, 75, 115, 75, 172])
    t_pin.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, c_border),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(t_pin)
    story.append(Spacer(1, 8))

    # SECTION: STEP-BY-STEP BENCH TESTING & TROUBLESHOOTING
    story.append(Paragraph("🧪 3-PHASE BENCH TESTING & DIAGNOSTIC CHECKLIST", h1_style))
    
    test_boxes = [
        [
            Paragraph("<b>PHASE 1: USB BENCH TEST (ZERO SIM / ZERO WI-FI REQUIRED)</b>", table_cell_bold),
            Paragraph(
                "1. Connect ESP32 to PC via USB cable. Open Arduino IDE.<br/>"
                "2. Open <b>firmware/esp32_freshguard_iot/esp32_freshguard_iot.ino</b>.<br/>"
                "3. Select board <b>ESP32 Dev Module</b> and your COM port. Click <b>Upload</b>.<br/>"
                "4. Open <b>Serial Monitor at 115200 baud</b>. You will see live diagnostic logs and formatted JSON packets every 15s.<br/>"
                "5. Blow gently on the MQ-3 / MQ-135: watch ADC counts rise. Wave your hand over TCS34725: watch RGB change.",
                body_style,
            )
        ],
        [
            Paragraph("<b>PHASE 2: CELLULAR SIM800L & AIRTEL GPRS VERIFICATION</b>", table_cell_bold),
            Paragraph(
                "1. Verify LM2596 reads <b>3.95V – 4.00V</b> on multimeter. Connect to SIM800L VCC and GND.<br/>"
                "2. Insert Airtel SIM. Ensure the external antenna is screwed on tight.<br/>"
                "3. Watch the SIM800L onboard Netlight LED:<br/>"
                "   • <b>Fast blink (1 second interval):</b> Modem is searching for Airtel cellular network.<br/>"
                "   • <b>Slow blink (every 3 seconds):</b> SUCCESS! Locked onto Airtel 2G/GPRS network.<br/>"
                "4. The ESP32 will issue HTTP POST payloads to <b>https://freshguard.xqv91.shop/api/ingest</b>.",
                body_style,
            )
        ],
        [
            Paragraph("<b>PHASE 3: FIELD DEPLOYMENT IN TWO-COMPARTMENT CRATE</b>", table_cell_bold),
            Paragraph(
                "1. Place Banana in Compartment 1; aim the TCS34725 white LED directly at the peel.<br/>"
                "2. Place Egg in Compartment 2 on the 3D-printed load cell cradle.<br/>"
                "3. Turn on the 10,000 mAh Power Bank. The blue ESP32 LED will pulse on every successful telemetry transmission.",
                body_style,
            )
        ],
    ]
    t_test = Table(test_boxes, colWidths=[150, 372])
    t_test.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1f5f9")),
        ("BACKGROUND", (1, 0), (1, -1), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, c_border),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_test)

    # Build the document
    doc.build(story, canvasmaker=NumberedCanvas)
    print(f"[OK] Generated high-impact PDF at: {output_path}")

if __name__ == "__main__":
    out_dir = Path(r"c:\Users\divye\Desktop\grind\EL-SEM-3\FreshGuard\firmware")
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_target = str(out_dir / "FreshGuard_IoT_Wiring_And_Warnings_Guide.pdf")
    build_pdf(pdf_target)
    
    # Also place a copy directly in the workspace root for instant access
    root_pdf = str(Path(r"c:\Users\divye\Desktop\grind\EL-SEM-3") / "FreshGuard_IoT_Wiring_And_Warnings_Guide.pdf")
    import shutil
    shutil.copy2(pdf_target, root_pdf)
    print(f"[OK] Copied to workspace root: {root_pdf}")
