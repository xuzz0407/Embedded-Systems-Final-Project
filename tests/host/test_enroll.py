# 現場註冊新卡（I07）
import json

from core.enroll import Enrollment
from core.monitor import Monitor
from web.api import Api
from drivers.display import result_lines, MAX_COLS
from helpers import make_service, MemoryRepo, UID1

TOKEN = "secret-123"
ADMIN = {"x-admin-token": TOKEN}
NEW = "11223344"


def test_enroll_creates_account_and_can_ride():
    svc = make_service()
    r = svc.enroll(NEW, "student", 50)
    assert r["ok"] and r["code"] == "ENROLLED" and r["passenger_id"] == "P004"
    assert r["uid_last4"] == "3344" and not r["last4_conflict"]
    tx = svc.state["transactions"][-1]
    assert tx["type"] == "ENROLL" and tx["amount"] == 50 and tx["passenger_id"] == "P004"
    b = svc.tap(NEW)
    assert b["ok"] and b["code"] == "BOARDED" and b["passenger_type"] == "student"
    assert svc.card("3344")["passenger"]["id"] == "P004"


def test_enroll_duplicate_and_validation():
    svc = make_service()
    r = svc.enroll(UID1, "regular", 100)
    assert not r["ok"] and r["code"] == "ENROLL_DUPLICATE" and r["passenger_id"] == "P001"
    assert svc.enroll(NEW, "vip", 100)["code"] == "INVALID_TYPE"
    assert svc.enroll(NEW, "regular", -1)["code"] == "INVALID_AMOUNT"
    assert svc.enroll(NEW, "regular", 5000)["code"] == "INVALID_AMOUNT"
    assert svc.enroll("XYZ", "regular", 10)["code"] == "INVALID_UID"
    assert len(svc.passengers()) == 3


def test_enroll_limit():
    svc = make_service(MAX_PASSENGERS=4)
    assert svc.enroll(NEW, "regular", 0)["ok"]
    assert svc.enroll("55667788", "regular", 0)["code"] == "PASSENGER_LIMIT"


def test_enroll_last4_conflict_flag():
    svc = make_service()
    r = svc.enroll("FFFFB2C3", "regular", 10)   # 和 P001（04A1B2C3）末 4 碼相同
    assert r["ok"] and r["last4_conflict"]


def test_enroll_save_failure_rolls_back():
    repo = MemoryRepo()
    svc = make_service(repo)
    repo.fail = True
    assert svc.enroll(NEW, "regular", 100)["code"] == "SAVE_FAILED"
    assert len(svc.passengers()) == 3
    repo.fail = False
    assert svc.enroll(NEW, "regular", 100)["passenger_id"] == "P004"


def test_enrolled_card_persists():
    repo = MemoryRepo()
    svc = make_service(repo)
    svc.enroll(NEW, "regular", 100)
    svc2 = make_service(MemoryRepo(repo.data))
    assert svc2.tap(NEW)["code"] == "BOARDED"


def test_enrollment_mode_timeout_and_take():
    e = Enrollment(timeout_ms=30000)
    assert not e.active(0) and e.take(0) is None
    e.start("regular", 100, 0)
    assert e.active(1000) and e.oled_line(1000) == "ENROLL: TAP 29s"
    assert e.take(2000) == ("regular", 100)
    assert not e.active(2000)                 # 一次只註冊一張
    e.start("student", 0, 10000)
    assert not e.active(40000)                # 逾時自動結束
    assert e.oled_line(40000) is None


def test_last_unknown_kept_60s():
    e = Enrollment()
    e.note_unknown(NEW, 0)
    assert e.last_unknown(59000) == NEW and e.view(59000)["last_unknown_last4"] == "3344"
    assert e.last_unknown(61000) is None


def test_api_enroll_flow():
    svc, e, m = make_service(), Enrollment(), Monitor()
    seen = []

    def on_result(r):
        seen.append(r)
        m.record(r, 0)

    api = Api(svc, TOKEN, "/web/static", clock=lambda: 1000, enroll=e, on_result=on_result)
    assert api.handle("POST", "/api/enroll", {}, b"{}").status == 401
    assert api.handle("POST", "/api/enroll", ADMIN, b'{"type":"vip","balance":1}').status == 400
    resp = api.handle("POST", "/api/enroll", ADMIN, b'{"type":"regular","balance":100}')
    data = json.loads(resp.body)
    assert resp.status == 200 and data["active"] and data["code"] == "ENROLL_STARTED"
    st = json.loads(api.handle("GET", "/api/status", {}, b"").body)
    assert st["enroll"]["active"] and st["enroll"]["type"] == "regular"
    assert api.handle("POST", "/api/enroll/cancel", ADMIN, b"").status == 200
    assert not e.active(1000)

    # 剛剛刷過的陌生卡直接註冊
    assert api.handle("POST", "/api/enroll", ADMIN,
                      b'{"type":"student","balance":30,"use_last_unknown":true}').status == 404
    e.note_unknown(NEW, 500)
    resp = api.handle("POST", "/api/enroll", ADMIN,
                      b'{"type":"student","balance":30,"use_last_unknown":true}')
    data = json.loads(resp.body)
    assert resp.status == 200 and data["passenger_id"] == "P004"
    assert seen[-1]["code"] == "ENROLLED" and m.alerts[-1]["kind"] == "ENROLLED"
    assert e.last_unknown(1000) is None       # 註冊後就忘掉
    assert svc.tap(NEW)["code"] == "BOARDED"


def test_oled_enrolled_lines():
    svc = make_service()
    lines = result_lines(svc.enroll(NEW, "regular", 100))
    assert lines[0] == "CARD ENROLLED" and "CARD 3344" in lines
    assert all(len(x) <= MAX_COLS for x in lines)


# --- 陌生卡第一次刷卡自動開戶並上車 -------------------------------------------

def test_auto_enroll_boards_immediately():
    repo = MemoryRepo()
    svc = make_service(repo, AUTO_ENROLL_UNKNOWN=True)
    saves = repo.saves
    r = svc.tap(NEW)
    assert r["ok"] and r["code"] == "BOARDED" and r["enrolled"] and r["passenger_id"] == "P004"
    assert r["balance"] == 0 and r["passenger_type"] == "regular"
    assert repo.saves == saves + 1                  # 開戶與上車一次存檔
    assert [t["type"] for t in svc.state["transactions"]] == ["ENROLL", "BOARD"]
    assert svc.stats()["board"][0] == 1
    assert "NEW CARD" in result_lines(r)
    m = Monitor()
    m.record(r, 0)
    assert m.alerts[-1]["kind"] == "AUTO_ENROLLED"


def test_auto_enroll_then_alight_negative_then_blocked():
    svc = make_service(AUTO_ENROLL_UNKNOWN=True, ALLOW_NEGATIVE_BALANCE=True)
    svc.tap(NEW)
    svc.advance_stop()
    r = svc.tap(NEW)
    assert r["code"] == "ALIGHTED" and r["balance"] == -15
    assert svc.tap(NEW)["code"] == "LOW_BALANCE"    # 負餘額要先儲值
    assert svc.tap(NEW)["passenger_id"] == "P004"   # 不會重複開戶
    assert len(svc.passengers()) == 4


def test_auto_enroll_save_failure_leaves_nothing():
    repo = MemoryRepo()
    svc = make_service(repo, AUTO_ENROLL_UNKNOWN=True)
    before = json.dumps(repo.data)
    repo.fail = True
    r = svc.tap(NEW)
    assert r["code"] == "SAVE_FAILED"
    assert len(svc.passengers()) == 3 and svc.state["transactions"] == []
    assert svc.state["next_seq"] == 1 and svc.stats()["board"][0] == 0
    assert json.dumps(repo.data) == before


def test_auto_enroll_not_at_terminal_or_over_limit():
    svc = make_service(AUTO_ENROLL_UNKNOWN=True)
    while not svc.status()["is_terminal"]:
        svc.advance_stop()
    r = svc.tap(NEW)
    assert r["code"] == "UNKNOWN_CARD" and r["reason"] == "NO_FURTHER_STOPS"
    assert len(svc.passengers()) == 3
    svc2 = make_service(AUTO_ENROLL_UNKNOWN=True, MAX_PASSENGERS=3)
    r = svc2.tap(NEW)
    assert r["code"] == "UNKNOWN_CARD" and r["reason"] == "PASSENGER_LIMIT"


def test_auto_enroll_off_keeps_old_behavior():
    svc = make_service()
    assert svc.tap(NEW)["code"] == "UNKNOWN_CARD"
    assert len(svc.passengers()) == 3
