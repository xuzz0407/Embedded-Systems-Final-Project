# P0：掃描 I2C1（GP14/GP15）上的裝置位址，確認 OLED 位址（通常 0x3C）。
# 用法：mpremote run tests/hardware/i2c_scan.py
from machine import I2C, Pin

i2c = I2C(1, sda=Pin(14), scl=Pin(15), freq=400_000)
found = i2c.scan()
print("I2C devices:", [hex(a) for a in found])
if not found:
    print("找不到裝置：檢查接線、供電與 SDA/SCL 是否接反")
