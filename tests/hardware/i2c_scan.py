# P0：掃描 I2C1（GP14/GP15）上的裝置位址，確認 OLED 位址（通常 0x3C）。
# 用法：mpremote run tests/hardware/i2c_scan.py
from machine import SoftI2C, Pin

# 實機上硬體 I2C1 寫入 OLED 會失敗，掃描也改用 SoftI2C，與韌體一致。
i2c = SoftI2C(sda=Pin(14, pull=Pin.PULL_UP), scl=Pin(15, pull=Pin.PULL_UP), freq=400_000)
found = i2c.scan()
print("I2C devices:", [hex(a) for a in found])
if not found:
    print("找不到裝置：檢查接線、供電與 SDA/SCL 是否接反")
