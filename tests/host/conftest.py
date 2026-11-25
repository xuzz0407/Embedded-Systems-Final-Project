# pytest 設定：把 firmware/ 與本目錄加入匯入路徑，模擬 Pico 上的根目錄結構。
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FIRMWARE = os.path.join(HERE, "..", "..", "firmware")
for p in (FIRMWARE, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)
