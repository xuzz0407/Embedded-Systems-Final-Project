# 接線示意圖

![接線示意圖](wiring.svg)

> 腳位取自 `firmware/config.py`，與 `TECHNICAL_SPEC.md` 2.2 節的建議配置一致。
> **尚未在實物上驗證**；硬體到貨後依 README 的硬體驗證步驟逐一確認。
> 圖由 `tools/gen_wiring_svg.py` 產生，改腳位時請同步修改 `config.py` 與該腳本後重新產生。

## 腳位對照表

| 模組 | 模組腳位 | Pico 2 W | 實體腳位編號 | `config.py` 常數 | 備註 |
| --- | --- | --- | ---: | --- | --- |
| RC522 | SDA (SS) | GP5 | 7 | `PIN_RFID_CS` | SPI0 片選，不是 I2C |
| RC522 | SCK | GP2 | 4 | `PIN_RFID_SCK` | SPI0 SCK |
| RC522 | MOSI | GP3 | 5 | `PIN_RFID_MOSI` | SPI0 TX |
| RC522 | MISO | GP4 | 6 | `PIN_RFID_MISO` | SPI0 RX |
| RC522 | RST | GP6 | 9 | `PIN_RFID_RST` | |
| RC522 | IRQ | 不接 | — | — | 韌體使用輪詢 |
| RC522 | 3.3V / GND | 3V3(OUT) / GND | 36 / 任一 GND | — | 不可接 5V |
| OLED (SH1106) | SDA | GP14 | 19 | `PIN_OLED_SDA` | I2C1，位址 0x3C 為暫定 |
| OLED (SH1106) | SCL | GP15 | 20 | `PIN_OLED_SCL` | I2C1 |
| OLED (SH1106) | VCC / GND | 3V3(OUT) / GND | 36 / 任一 GND | — | 確認模組支援 3.3V |
| 按鈕 | 一端 | GP16 | 21 | `PIN_BUTTON` | 內建 PULL_UP，另一端接 GND，按下讀到 0 |
| 綠 LED | 陽極（長腳） | GP18 | 24 | `PIN_LED_GREEN` | 陰極經 330 Ω 接 GND |
| 紅 LED | 陽極（長腳） | GP19 | 25 | `PIN_LED_RED` | 陰極經 330 Ω 接 GND |
| 蜂鳴器模組 | SIG | GP20 | 26 | `PIN_BUZZER` | PWM；極性見 `BUZZER_ACTIVE_HIGH` |
| 蜂鳴器模組 | VCC / GND | 3V3(OUT) / GND | 36 / 任一 GND | — | 須為附驅動電路的模組 |

Pico 的 GND 腳位：3、8、13、18、23、28、33、38，任選即可。建議把腳 36（3V3(OUT)）接到麵包板的 + 排、腳 38（GND）接到 − 排，所有模組的電源再從麵包板取。

## 圖中屬於假設的部分

- **模組排針順序**：RC522 依常見藍色板（SDA、SCK、MOSI、MISO、IRQ、GND、RST、3.3V），OLED 依常見 4 針版本（GND、VCC、SCL、SDA），蜂鳴器依 SIG、VCC、GND 繪製。不同廠商排列不同，請以實物絲印為準；只要「名稱對名稱」接到上表的 Pico 腳位即可。
- **電源**：規格未說明總電流，暫定全部由 Pico 的 3V3(OUT) 供電（RC522、OLED、蜂鳴器合計通常在數十 mA 內，實際以模組規格為準）。
- **OLED I2C 位址與蜂鳴器極性**：分別以 `tests/hardware/i2c_scan.py`、`tests/hardware/feedback_test.py` 確認。
