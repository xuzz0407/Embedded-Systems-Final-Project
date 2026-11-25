# SH1106 128×64 I2C OLED 最小驅動。
#
# 本檔為本組自行撰寫，依據 SH1106 資料手冊的頁定址模式，以 MicroPython 內建
# framebuf 繪圖；未複製第三方程式碼。
# SH1106 內部 RAM 為 132 欄，常見 1.3 吋模組需要 2 像素水平偏移（config.OLED_COLUMN_OFFSET）。
#
# 尚未實機測試：硬體到貨後先執行 tests/hardware/i2c_scan.py 與 oled_test.py。

import framebuf


class SH1106(framebuf.FrameBuffer):
    def __init__(self, i2c, addr=0x3C, width=128, height=64, col_offset=2):
        self.i2c = i2c
        self.addr = addr
        self.width = width
        self.height = height
        self.pages = height // 8
        self.col_offset = col_offset
        self.buffer = bytearray(self.pages * width)
        self._mv = memoryview(self.buffer)
        super().__init__(self.buffer, width, height, framebuf.MONO_VLSB)
        self.init_display()

    def _cmd(self, *cmds):
        for c in cmds:
            self.i2c.writeto(self.addr, bytes([0x80, c]))

    def init_display(self):
        self._cmd(
            0xAE,        # 關閉顯示
            0xD5, 0x80,  # 時脈
            0xA8, self.height - 1,  # multiplex
            0xD3, 0x00,  # 顯示偏移
            0x40,        # 起始行
            0xAD, 0x8B,  # 內建 DC-DC 開啟
            0xA1,        # 段重映射（左右翻轉）
            0xC8,        # COM 掃描方向（上下翻轉）
            0xDA, 0x12,  # COM 腳位配置
            0x81, 0x80,  # 對比
            0xD9, 0x22,  # pre-charge
            0xDB, 0x35,  # VCOMH
            0xA4,        # 依 RAM 內容顯示
            0xA6,        # 正常（非反白）
        )
        self.fill(0)
        self.show()
        self._cmd(0xAF)  # 開啟顯示

    def poweroff(self):
        self._cmd(0xAE)

    def contrast(self, value):
        self._cmd(0x81, value & 0xFF)

    def show(self):
        w = self.width
        col = self.col_offset
        for page in range(self.pages):
            self._cmd(0xB0 | page, 0x00 | (col & 0x0F), 0x10 | (col >> 4))
            self.i2c.writevto(self.addr, (b"\x40", self._mv[page * w:(page + 1) * w]))
