"""產生 docs/wiring.svg（Pico 2 W 接線示意圖）。

用法：python3 tools/gen_wiring_svg.py docs/wiring.svg
腳位改動時請同步修改 firmware/config.py 與本檔，再重新產生。
"""
import sys

W, H = 1400, 1000
FONT = "'Noto Sans TC','PingFang TC','Microsoft JhengHei','WenQuanYi Zen Hei',sans-serif"
out = []
a = out.append

LEFT = ["GP0", "GP1", "GND", "GP2", "GP3", "GP4", "GP5", "GND", "GP6", "GP7",
        "GP8", "GP9", "GND", "GP10", "GP11", "GP12", "GP13", "GND", "GP14", "GP15"]
RIGHT = {21: "GP16", 22: "GP17", 23: "GND", 24: "GP18", 25: "GP19", 26: "GP20",
         27: "GP21", 28: "GND", 29: "GP22", 30: "RUN", 31: "GP26", 32: "GP27",
         33: "GND", 34: "GP28", 35: "ADC_VREF", 36: "3V3(OUT)", 37: "3V3_EN",
         38: "GND", 39: "VSYS", 40: "VBUS"}

TOP, STEP = 200, 30
PX_L, PX_R = 560, 760          # 腳位圓點 x
BODY_L, BODY_R = 575, 745


def py(pin):
    return TOP + (pin - 1) * STEP if pin <= 20 else TOP + (40 - pin) * STEP


USED = {4: "#e67e22", 5: "#2980b9", 6: "#8e44ad", 7: "#16a085", 9: "#7f8c8d",
        19: "#27ae60", 20: "#f1c40f", 21: "#5d6d7e", 24: "#2ecc71", 25: "#e74c3c",
        26: "#d35400", 36: "#c0392b", 38: "#555555"}


def text(x, y, s, size=13, anchor="start", weight="normal", fill="var(--fg)", extra=""):
    a(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" '
      f'font-weight="{weight}" fill="{fill}" {extra}>{s}</text>')


def wire(points, color, width=3):
    d = " ".join(f"{x},{y}" for x, y in points)
    a(f'<polyline points="{d}" fill="none" stroke="{color}" stroke-width="{width}" '
      f'stroke-linejoin="round" stroke-linecap="round"/>')


def dot(x, y, color):
    a(f'<circle cx="{x}" cy="{y}" r="4.5" fill="{color}"/>')


def tag_3v3(x, y, direction):
    """3V3 網路標籤；direction=1 往右，-1 往左。"""
    x2 = x + 40 * direction
    wire([(x, y), (x2, y)], "#c0392b")
    w = 46
    rx = x2 if direction > 0 else x2 - w
    a(f'<rect x="{rx}" y="{y-11}" width="{w}" height="22" rx="4" fill="#c0392b"/>')
    text(rx + w / 2, y + 5, "3V3", 12, "middle", "bold", "#fff")


def tag_gnd(x, y, direction):
    x2 = x + 40 * direction
    wire([(x, y), (x2, y)], "var(--gnd)")
    w = 46
    rx = x2 if direction > 0 else x2 - w
    a(f'<rect x="{rx}" y="{y-11}" width="{w}" height="22" rx="4" fill="var(--gnd)"/>')
    text(rx + w / 2, y + 5, "GND", 12, "middle", "bold", "var(--bg)")


def module(x, y, w, h, title, subtitle, pins, side):
    """pins: [(名稱, y)]；side='right' 腳位在右緣，'left' 在左緣。"""
    a(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="var(--mod)" '
      f'stroke="var(--line)" stroke-width="1.5"/>')
    tx = x + 14 if side == "right" else x + w - 14
    anc = "start" if side == "right" else "end"
    text(tx, y + 24, title, 15, anc, "bold")
    text(tx, y + 42, subtitle, 11, anc, fill="var(--muted)")
    px = x + w if side == "right" else x
    for name, yy in pins:
        a(f'<circle cx="{px}" cy="{yy}" r="4" fill="var(--bg)" stroke="var(--fg)" stroke-width="1.5"/>')
        lx = px - 10 if side == "right" else px + 10
        text(lx, yy + 4, name, 12, "end" if side == "right" else "start")


# ---------------------------------------------------------------------------
a(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="{FONT}">')
a("""<style>
svg{--bg:#ffffff;--fg:#1f2933;--muted:#6b7680;--line:#9aa5b1;--mod:#f4f6f8;--pcb:#1e7f4f;--gnd:#222222;--dim:#b8c1c9}
@media (prefers-color-scheme: dark){svg{--bg:#0f1418;--fg:#e6edf3;--muted:#9aa7b4;--line:#55616d;--mod:#1a222a;--pcb:#15603b;--gnd:#d0d7de;--dim:#4a5560}}
</style>""")
a(f'<rect width="{W}" height="{H}" fill="var(--bg)"/>')

text(40, 48, "RFID 公車票證系統｜接線示意圖", 24, weight="bold")
text(40, 74, "依 firmware/config.py 與 TECHNICAL_SPEC.md 2.2 節建議配置繪製（兩者一致），尚未在實物上驗證", 13, fill="var(--muted)")

# --- Pico 本體 ---
a(f'<rect x="{BODY_L}" y="{TOP-80}" width="{BODY_R-BODY_L}" height="{19*STEP+120}" rx="10" fill="var(--pcb)"/>')
a(f'<rect x="{(BODY_L+BODY_R)/2-28}" y="{TOP-98}" width="56" height="26" rx="4" fill="#9aa5b1"/>')
text((BODY_L + BODY_R) / 2, TOP - 104, "USB", 11, "middle", fill="var(--muted)")
text((BODY_L + BODY_R) / 2, TOP - 46, "Raspberry Pi Pico 2 W", 12, "middle", "bold", "#fff")
text((BODY_L + BODY_R) / 2, TOP - 28, "俯視，USB 朝上", 10, "middle", fill="#d5f5e3")

for i, name in enumerate(LEFT, start=1):
    y = py(i)
    used = i in USED
    a(f'<circle cx="{PX_L}" cy="{y}" r="5" fill="{USED[i] if used else "var(--dim)"}" stroke="var(--bg)" stroke-width="1"/>')
    text(BODY_L + 8, y + 4, str(i), 9, fill="#bfe8cf")
    text(BODY_L + 26, y + 4, name, 11, weight="bold" if used else "normal", fill="#fff" if used else "#a9d9bd")
for pin, name in RIGHT.items():
    y = py(pin)
    used = pin in USED
    a(f'<circle cx="{PX_R}" cy="{y}" r="5" fill="{USED[pin] if used else "var(--dim)"}" stroke="var(--bg)" stroke-width="1"/>')
    text(BODY_R - 8, y + 4, str(pin), 9, "end", fill="#bfe8cf")
    text(BODY_R - 26, y + 4, name, 11, "end", "bold" if used else "normal", "#fff" if used else "#a9d9bd")

# --- RC522（左上） ---
rc_pins = [("SDA(SS)", 260), ("SCK", 290), ("MOSI", 320), ("MISO", 350),
           ("IRQ", 380), ("GND", 410), ("RST", 440), ("3.3V", 470)]
module(80, 200, 220, 300, "RC522 RFID", "MFRC522・SPI・3.3V", rc_pins, "right")
# SCK/MOSI/MISO/RST 幾乎水平；SDA 要往下跨到 GP5
for (src, dst, lane, col) in [(290, py(4), 470, USED[4]), (320, py(5), 450, USED[5]),
                              (350, py(6), 430, USED[6]), (440, py(9), 470, USED[9]),
                              (260, py(7), 510, USED[7])]:
    wire([(300, src), (lane, src), (lane, dst), (PX_L, dst)], col)
# IRQ 不接
a('<line x1="300" y1="380" x2="330" y2="380" stroke="var(--muted)" stroke-width="2" stroke-dasharray="4 3"/>')
text(338, 384, "不接（輪詢）", 11, fill="var(--muted)")
tag_gnd(300, 410, 1)
tag_3v3(300, 470, 1)

# --- OLED（左下） ---
ol_pins = [("GND", 670), ("VCC", 700), ("SCL", 730), ("SDA", 760)]
module(80, 600, 220, 190, "OLED 1.3 吋", "SH1106・128×64・I2C", ol_pins, "right")
tag_gnd(300, 670, 1)
tag_3v3(300, 700, 1)
wire([(300, 730), (530, 730), (530, py(20)), (PX_L, py(20))], USED[20])   # SCL → GP15
wire([(300, 760), (450, 760), (450, py(19)), (PX_L, py(19))], USED[19])   # SDA → GP14

# --- Pico 電源腳 ---
tag_3v3(PX_R, py(36), 1)
tag_gnd(PX_R, py(38), 1)
text(PX_R + 100, py(36) + 4, "← 接麵包板 + 排，供給 RC522 / OLED / 蜂鳴器", 11, fill="var(--muted)")
text(PX_R + 100, py(38) + 4, "← 接麵包板 − 排，所有模組共地", 11, fill="var(--muted)")

# --- 蜂鳴器（右） ---
bz_pins = [("SIG", 500), ("VCC", 530), ("GND", 560)]
module(1100, 465, 230, 115, "蜂鳴器模組", "無源・附驅動電路・PWM", bz_pins, "left")
wire([(PX_R, py(26)), (820, py(26)), (820, 500), (1100, 500)], USED[26])
tag_3v3(1100, 530, -1)
tag_gnd(1100, 560, -1)


def resistor(x, y, color):
    """水平電阻，x 為左端，長 60。"""
    wire([(x, y), (x + 10, y)], color)
    a(f'<rect x="{x+10}" y="{y-8}" width="40" height="16" rx="3" fill="#e8d9b5" stroke="#8a6d3b" stroke-width="1.5"/>')
    wire([(x + 50, y), (x + 60, y)], color)
    text(x + 30, y - 13, "330 Ω", 11, "middle")


def led(x, y, fill, label):
    """二極體符號，陽極在左（x），陰極在右（x+30）。"""
    a(f'<polygon points="{x},{y-11} {x},{y+11} {x+22},{y}" fill="{fill}" stroke="var(--fg)" stroke-width="1.5"/>')
    a(f'<line x1="{x+22}" y1="{y-11}" x2="{x+22}" y2="{y+11}" stroke="var(--fg)" stroke-width="2"/>')
    a(f'<path d="M{x+12},{y-14} l7,-9 M{x+17},{y-12} l7,-9" stroke="{fill}" stroke-width="2" fill="none"/>')
    text(x + 11, y + 28, label, 11, "middle")
    text(x - 4, y - 14, "+", 12, "end", "bold")


# --- 紅燈 GP19（腳 25） ---
y_red = 640
wire([(PX_R, py(25)), (840, py(25)), (840, y_red), (960, y_red)], USED[25])
led(960, y_red, "#e74c3c", "紅 LED")
wire([(982, y_red), (1020, y_red)], USED[25])
resistor(1020, y_red, USED[25])
tag_gnd(1080, y_red, 1)

# --- 綠燈 GP18（腳 24） ---
y_green = 720
wire([(PX_R, py(24)), (860, py(24)), (860, y_green), (960, y_green)], USED[24])
led(960, y_green, "#2ecc71", "綠 LED")
wire([(982, y_green), (1020, y_green)], USED[24])
resistor(1020, y_green, USED[24])
tag_gnd(1080, y_green, 1)

# --- 按鈕 GP16（腳 21） ---
y_btn = 820
wire([(PX_R, py(21)), (800, py(21)), (800, y_btn), (980, y_btn)], USED[21])
a(f'<circle cx="980" cy="{y_btn}" r="4" fill="var(--bg)" stroke="var(--fg)" stroke-width="2"/>')
a(f'<circle cx="1040" cy="{y_btn}" r="4" fill="var(--bg)" stroke="var(--fg)" stroke-width="2"/>')
a(f'<line x1="976" y1="{y_btn-14}" x2="1044" y2="{y_btn-14}" stroke="var(--fg)" stroke-width="2.5"/>')
a(f'<line x1="1010" y1="{y_btn-14}" x2="1010" y2="{y_btn-26}" stroke="var(--fg)" stroke-width="2.5"/>')
text(1010, y_btn + 26, "按鈕（推進站點）", 11, "middle")
wire([(1044, y_btn), (1080, y_btn)], USED[21])
tag_gnd(1080, y_btn, 1)
text(800 + 8, y_btn + 44, "內建 PULL_UP：放開 = 1，按下 = 0", 11, fill="var(--muted)")

# --- 圖例與注意事項 ---
ny = 900
text(40, ny, "注意事項", 14, weight="bold")
notes = [
    "1. 紅色「3V3」標籤全部接在一起（Pico 腳 36 的 3V3(OUT)）；黑色「GND」標籤全部接在一起。請勿使用 VBUS / VSYS（5V）供電給模組，Pico GPIO 不耐 5V。",
    "2. RC522 的 SDA 腳是 SPI 片選（SS），不是 I2C。RC522 與 OLED 模組的排針順序依廠商而異，接線前請對照實物絲印；圖中排列為常見版本（假設）。",
    "3. 線條交叉處沒有圓點即不相連。LED 長腳（+，陽極）接 GPIO，短腳經 330 Ω 接 GND；兩顆 LED 各用一顆電阻。蜂鳴器觸發極性依實物確認（BUZZER_ACTIVE_HIGH）。",
]
for i, n in enumerate(notes):
    text(40, ny + 22 + i * 20, n, 12, fill="var(--muted)")

a("</svg>")
open(sys.argv[1], "w", encoding="utf-8").write("\n".join(out))
