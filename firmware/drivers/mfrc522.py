# MFRC522（RC522）最小 SPI 驅動，只做「讀取 UID」所需的指令。
#
# 本檔為本組自行撰寫，依據 NXP MFRC522 資料手冊與 ISO/IEC 14443-3 Type A
# 的 REQA/WUPA、防碰撞、SELECT、HLTA 流程，未複製第三方程式碼。
# 支援 cascade level 1–3，因此可讀 4、7、10 位元組 UID。
# 不處理多張卡同時在場的碰撞解析（遇到碰撞回傳 None），也不做 MIFARE 認證與讀寫區塊。
#
# 尚未實機測試：硬體到貨後先執行 tests/hardware/read_uid.py 驗證。
# 若實測不穩，可改用經驗證的第三方驅動並記錄於 lib/THIRD_PARTY.md（Q12）。

# 暫存器
_CommandReg = 0x01
_ComIrqReg = 0x04
_DivIrqReg = 0x05
_ErrorReg = 0x06
_FIFODataReg = 0x09
_FIFOLevelReg = 0x0A
_ControlReg = 0x0C
_BitFramingReg = 0x0D
_CollReg = 0x0E
_ModeReg = 0x11
_TxControlReg = 0x14
_TxASKReg = 0x15
_CRCResultRegH = 0x21
_CRCResultRegL = 0x22
_TModeReg = 0x2A
_TPrescalerReg = 0x2B
_TReloadRegH = 0x2C
_TReloadRegL = 0x2D
_VersionReg = 0x37

# 指令
_CMD_IDLE = 0x00
_CMD_CALC_CRC = 0x03
_CMD_TRANSCEIVE = 0x0C
_CMD_SOFT_RESET = 0x0F

# PICC 指令
_PICC_WUPA = 0x52
_PICC_HLTA = 0x50
_PICC_SEL = (0x93, 0x95, 0x97)
_CASCADE_TAG = 0x88

_MAX_WAIT_LOOPS = 2000


class MFRC522:
    def __init__(self, spi, cs, rst=None):
        """spi：已設定好的 machine.SPI；cs、rst：machine.Pin（輸出）。"""
        self.spi = spi
        self.cs = cs
        self.rst = rst
        self.cs.value(1)
        if self.rst is not None:
            self.rst.value(1)
        self.init()

    # --- 低階 SPI ---------------------------------------------------------
    def _write(self, reg, val):
        self.cs.value(0)
        self.spi.write(bytearray([(reg << 1) & 0x7E, val & 0xFF]))
        self.cs.value(1)

    def _read(self, reg):
        self.cs.value(0)
        self.spi.write(bytearray([((reg << 1) & 0x7E) | 0x80]))
        val = self.spi.read(1)
        self.cs.value(1)
        return val[0]

    def _set_bits(self, reg, mask):
        self._write(reg, self._read(reg) | mask)

    def _clear_bits(self, reg, mask):
        self._write(reg, self._read(reg) & (~mask & 0xFF))

    # --- 初始化 -----------------------------------------------------------
    def init(self):
        self._write(_CommandReg, _CMD_SOFT_RESET)
        for _ in range(_MAX_WAIT_LOOPS):
            if not (self._read(_CommandReg) & 0x10):  # PowerDown 位元清除代表重置完成
                break
        # 計時器：f = 13.56 MHz / (2*0xA9+1) ≈ 40 kHz；reload 400 ≈ 10 ms 逾時（暫定）
        self._write(_TModeReg, 0x80)
        self._write(_TPrescalerReg, 0xA9)
        self._write(_TReloadRegH, 0x01)
        self._write(_TReloadRegL, 0x90)
        self._write(_TxASKReg, 0x40)   # 100% ASK
        self._write(_ModeReg, 0x3D)    # CRC 初值 0x6363
        self.antenna_on()

    def antenna_on(self):
        if (self._read(_TxControlReg) & 0x03) != 0x03:
            self._set_bits(_TxControlReg, 0x03)

    def version(self):
        """常見值 0x91 / 0x92；仿製晶片可能回傳 0x12 或 0x88 等。"""
        return self._read(_VersionReg)

    # --- 傳輸 -------------------------------------------------------------
    def _transceive(self, data, tx_last_bits=0):
        """回傳 (ok, 收到的 bytes, 最後一個 byte 的有效位元數)。"""
        self._write(_CommandReg, _CMD_IDLE)
        self._write(_ComIrqReg, 0x7F)
        self._write(_FIFOLevelReg, 0x80)  # 清空 FIFO
        for b in data:
            self._write(_FIFODataReg, b)
        self._write(_BitFramingReg, tx_last_bits & 0x07)
        self._write(_CommandReg, _CMD_TRANSCEIVE)
        self._set_bits(_BitFramingReg, 0x80)  # StartSend

        ok = False
        for _ in range(_MAX_WAIT_LOOPS):
            irq = self._read(_ComIrqReg)
            if irq & 0x30:   # RxIRq 或 IdleIRq
                ok = True
                break
            if irq & 0x01:   # TimerIRq：逾時，沒有卡片回應
                break
        self._clear_bits(_BitFramingReg, 0x80)
        if not ok:
            return False, b"", 0
        if self._read(_ErrorReg) & 0x1B:  # BufferOvfl、CollErr、ParityErr、ProtocolErr
            return False, b"", 0
        n = self._read(_FIFOLevelReg)
        out = bytearray()
        for _ in range(n):
            out.append(self._read(_FIFODataReg))
        last_bits = self._read(_ControlReg) & 0x07
        return True, bytes(out), last_bits

    def _crc(self, data):
        self._write(_CommandReg, _CMD_IDLE)
        self._write(_DivIrqReg, 0x04)
        self._write(_FIFOLevelReg, 0x80)
        for b in data:
            self._write(_FIFODataReg, b)
        self._write(_CommandReg, _CMD_CALC_CRC)
        for _ in range(_MAX_WAIT_LOOPS):
            if self._read(_DivIrqReg) & 0x04:
                break
        else:
            return None
        self._write(_CommandReg, _CMD_IDLE)
        return bytes([self._read(_CRCResultRegL), self._read(_CRCResultRegH)])

    # --- PICC 流程 --------------------------------------------------------
    def _wakeup(self):
        # 使用 WUPA 而非 REQA：讀完 UID 後會送 HLTA，WUPA 可以再喚醒 HALT 狀態的卡片，
        # 讓持續貼著的卡每次輪詢都能讀到，交給上層判斷「是否同一次感應」。
        ok, data, bits = self._transceive([_PICC_WUPA], 7)
        return ok and len(data) == 2

    def _halt(self):
        crc = self._crc([_PICC_HLTA, 0x00])
        if crc is None:
            return
        self._transceive([_PICC_HLTA, 0x00, crc[0], crc[1]])  # 正常情況卡片不回應

    def read_uid(self):
        """讀取一張卡的完整 UID，回傳 bytes；沒有卡或讀取失敗回傳 None。"""
        if not self._wakeup():
            return None
        uid = bytearray()
        for level in range(3):
            sel = _PICC_SEL[level]
            self._clear_bits(_CollReg, 0x80)
            ok, data, _ = self._transceive([sel, 0x20])
            if not ok or len(data) != 5:
                return None
            if data[0] ^ data[1] ^ data[2] ^ data[3] != data[4]:
                return None  # BCC 錯誤
            frame = [sel, 0x70, data[0], data[1], data[2], data[3], data[4]]
            crc = self._crc(frame)
            if crc is None:
                return None
            ok, sak, _ = self._transceive(frame + [crc[0], crc[1]])
            if not ok or len(sak) != 3:
                return None
            if data[0] == _CASCADE_TAG:
                uid.extend(data[1:4])
            else:
                uid.extend(data[0:4])
            if not (sak[0] & 0x04):  # UID 已完整
                self._halt()
                return bytes(uid)
        return None
