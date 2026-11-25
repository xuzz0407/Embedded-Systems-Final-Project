# P0：讀取 RC522 版本與卡片 UID（T01 前半）。
# 需先把 firmware/ 上傳到 Pico（至少 core/、drivers/、config.py）。
# 用法：mpremote run tests/hardware/read_uid.py ，貼卡後把印出的 UID 填入 config.SEED_PASSENGERS。
import time
from machine import Pin, SPI

import config
from drivers.mfrc522 import MFRC522
from drivers.rfid import RfidReader

spi = SPI(config.RFID_SPI_ID, baudrate=config.RFID_SPI_BAUDRATE, polarity=0, phase=0,
          sck=Pin(config.PIN_RFID_SCK), mosi=Pin(config.PIN_RFID_MOSI), miso=Pin(config.PIN_RFID_MISO))
dev = MFRC522(spi, Pin(config.PIN_RFID_CS, Pin.OUT), Pin(config.PIN_RFID_RST, Pin.OUT))
print("RC522 VersionReg = 0x%02X（常見 0x91/0x92；0x00 或 0xFF 多半是接線問題）" % dev.version())

reader = RfidReader(dev, config.RFID_ABSENT_POLLS)
print("請貼卡（Ctrl-C 結束）。持續貼著應只印一次，移開再貼才會再印。")
while True:
    t0 = time.ticks_ms()
    uid = reader.poll()
    cost = time.ticks_diff(time.ticks_ms(), t0)
    if uid:
        print("UID:", uid, "長度", len(uid) // 2, "bytes，本次輪詢耗時", cost, "ms")
    time.sleep_ms(config.RFID_POLL_MS)
