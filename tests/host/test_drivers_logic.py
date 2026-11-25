# 驅動層中的純邏輯：讀卡防重複、按鈕防彈跳、OLED 畫面文字（T05、T16 的電腦端部分）
from drivers.rfid import CardPresenceTracker, RfidReader
from drivers.feedback import ButtonDebouncer
from drivers.display import idle_lines, result_lines, Display, MAX_COLS
from helpers import make_service, UID1


def test_card_held_counts_once():
    t = CardPresenceTracker(absent_polls=3)
    assert t.update("AA") == "AA"
    for _ in range(10):
        assert t.update("AA") is None


def test_card_must_leave_before_retrigger():
    t = CardPresenceTracker(absent_polls=3)
    t.update("AA")
    t.update(None)
    t.update(None)
    assert t.update("AA") is None   # 只漏讀 2 次，仍視為同一次感應
    t.update(None)
    t.update(None)
    t.update(None)
    assert t.update("AA") == "AA"


def test_different_card_triggers():
    t = CardPresenceTracker(absent_polls=3)
    t.update("AA")
    assert t.update("BB") == "BB"


class FakeDriver:
    def __init__(self, seq):
        self.seq = list(seq)

    def read_uid(self):
        v = self.seq.pop(0)
        if isinstance(v, Exception):
            raise v
        return v


def test_reader_swallows_errors():
    r = RfidReader(FakeDriver([OSError("spi"), bytes([1, 2, 3, 4]), None]), 2)
    assert r.poll() is None
    assert r.poll() == "01020304"
    assert r.poll() is None
    assert r.errors == 1


def test_button_debounce():
    b = ButtonDebouncer(50)
    assert not b.update(True, 0)
    assert not b.update(False, 10)    # 彈跳
    assert not b.update(True, 20)
    assert not b.update(True, 60)
    assert b.update(True, 70)         # 穩定 50 ms → 一次按下
    assert not b.update(True, 200)    # 持續按住不重複觸發
    assert not b.update(False, 210)
    assert not b.update(False, 300)   # 放開不觸發
    assert not b.update(True, 310)
    assert b.update(True, 400)


def test_idle_lines_fit():
    svc = make_service()
    lines = idle_lines(svc.status(), "192.168.43.10")
    assert "STOP: A" in lines
    assert len(lines) <= 8
    assert all(len(x) <= MAX_COLS for x in lines)


def test_result_lines():
    svc = make_service()
    svc.tap(UID1)
    svc.advance_stop()
    lines = result_lines(svc.tap(UID1))
    assert lines[0] == "ALIGHT OK"
    assert "FARE: 15" in lines and "BAL: 85" in lines
    assert all(len(x) <= MAX_COLS for x in lines)


class FakeOled:
    def __init__(self):
        self.shows = 0
        self.texts = []

    def fill(self, c):
        self.texts = []

    def text(self, s, x, y, c):
        self.texts.append(s)

    def show(self):
        self.shows += 1


def test_display_returns_to_idle_and_skips_redundant_redraw():
    svc = make_service()
    oled = FakeOled()
    d = Display(oled, result_ms=3000)
    d.tick(0, svc.status())
    d.tick(100, svc.status())
    assert oled.shows == 1
    d.show_result(svc.tap(UID1), 200)
    assert oled.texts[0] == "BOARD OK"
    d.tick(1000, svc.status())
    assert oled.texts[0] == "BOARD OK"
    d.tick(3300, svc.status())
    assert oled.texts[0].startswith("BUS")
