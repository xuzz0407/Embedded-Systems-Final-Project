# P0：OLED 顯示測試。四角畫點與外框可檢查 SH1106 水平偏移是否正確。
# 若畫面左右各有 2 像素被切掉或出現雜訊欄，調整 config.OLED_COLUMN_OFFSET。
import time
from machine import I2C, SoftI2C, Pin

import config
from drivers.sh1106 import SH1106

if getattr(config, "OLED_SOFT_I2C", False):
    i2c = SoftI2C(sda=Pin(config.PIN_OLED_SDA, pull=Pin.PULL_UP),
                  scl=Pin(config.PIN_OLED_SCL, pull=Pin.PULL_UP), freq=config.OLED_I2C_FREQ)
else:
    i2c = I2C(config.OLED_I2C_ID, sda=Pin(config.PIN_OLED_SDA), scl=Pin(config.PIN_OLED_SCL),
              freq=config.OLED_I2C_FREQ)
oled = SH1106(i2c, config.OLED_I2C_ADDR, config.OLED_WIDTH, config.OLED_HEIGHT, config.OLED_COLUMN_OFFSET)
oled.fill(0)
oled.rect(0, 0, 128, 64, 1)
oled.text("SH1106 TEST", 8, 8, 1)
oled.text("0123456789ABCDEF", 0, 24, 1)
oled.text("offset=%d" % config.OLED_COLUMN_OFFSET, 8, 40, 1)
t0 = time.ticks_ms()
oled.show()
print("show() 耗時", time.ticks_diff(time.ticks_ms(), t0), "ms")
