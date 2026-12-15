# 異常交易偵測（I05）與班次摘要（E26）
import json

from core.monitor import Monitor
from web.api import Api
from helpers import make_service, advance_to, MemoryRepo, UID1, UID2, UID3

TOKEN = "secret-123"
ADMIN = {"x-admin-token": TOKEN}


def kinds(m):
    return [a["kind"] for a in m.alerts]


def test_unknown_card_repeat_alert():
    svc, m = make_service(), Monitor(repeat_n=3, repeat_window_ms=30000)
    for t in (0, 1000, 2000):
        m.record(svc.tap("DEADBEEF"), t)
    assert kinds(m) == ["UNKNOWN_CARD", "UNKNOWN_REPEAT"]
    assert m.alerts[-1]["uid_last4"] == "BEEF" and m.alerts[-1]["count"] == 3
    assert m.counts["UNKNOWN_CARD"] == 3


def test_unknown_card_outside_window_restarts():
    svc, m = make_service(), Monitor(repeat_n=3, repeat_window_ms=5000)
    m.record(svc.tap("DEADBEEF"), 0)
    m.record(svc.tap("DEADBEEF"), 1000)
    m.record(svc.tap("DEADBEEF"), 9000)   # 超過時間窗：重新計算
    assert "UNKNOWN_REPEAT" not in kinds(m)


def test_unknown_card_sequence_broken_by_other_card():
    svc, m = make_service(), Monitor(repeat_n=3)
    m.record(svc.tap("DEADBEEF"), 0)
    m.record(svc.tap("DEADBEEF"), 100)
    m.record(svc.tap(UID1), 200)
    m.record(svc.tap("DEADBEEF"), 300)
    assert "UNKNOWN_REPEAT" not in kinds(m)


def test_low_balance_and_negative_alerts():
    svc, m = make_service(ALLOW_NEGATIVE_BALANCE=True), Monitor()
    m.record(svc.tap(UID3), 0)            # P003 餘額 20 上車
    advance_to(svc, 4)
    r = svc.tap(UID3)                     # A→E 30 元 → 餘額 -10
    m.record(r, 10)
    assert m.alerts[-1]["kind"] == "NEGATIVE_BALANCE" and m.alerts[-1]["balance"] == -10
    svc.advance_stop()
    m.record(svc.tap(UID3), 20)           # 負餘額不能上車
    a = m.alerts[-1]
    assert a["kind"] == "BLOCKED_LOW_BALANCE" and a["passenger_id"] == "P003" and a["level"] == "warn"


def test_repeat_tap_and_auto_alight_alerts():
    svc, m = make_service(ALLOW_NEGATIVE_BALANCE=True), Monitor()
    svc.tap(UID1)
    m.record(svc.tap(UID1), 0)            # 同站重複刷卡
    assert m.alerts[-1]["kind"] == "REPEAT_TAP"
    advance_to(svc, 4)
    r = svc.advance_stop()                # 終點清車
    new = m.record(r, 10)
    assert [a["kind"] for a in new] == ["AUTO_ALIGHT"]
    assert new[0]["passenger_id"] == "P001" and new[0]["stop"] == "E" and new[0]["level"] == "info"


def test_read_errors_and_save_failure():
    svc, m = make_service(), Monitor(repeat_n=3)
    for t in (0, 10, 20):
        m.record(svc.tap(""), t)
    assert "READ_UNSTABLE" in kinds(m)
    m.record({"ok": False, "code": "SAVE_FAILED", "error": "x"}, 30)
    assert m.alerts[-1]["level"] == "error"


def test_successful_taps_make_no_alerts():
    svc, m = make_service(), Monitor()
    m.record(svc.tap(UID1), 0)
    advance_to(svc, 1)
    m.record(svc.tap(UID1), 10)
    assert m.alerts == [] and m.counts == {}


def test_alerts_bounded_and_view_newest_first():
    m = Monitor(max_alerts=5)
    for i in range(12):
        m.record({"ok": False, "code": "ALREADY_BOARDED", "passenger_id": "P001"}, i)
    v = m.view(100)
    assert len(v["alerts"]) == 5 and v["total"] == 12
    assert v["alerts"][0]["id"] == 12 and v["alerts"][0]["age_ms"] == 100 - 11
    m.clear()
    assert m.view(0)["alerts"] == []


def test_api_alerts():
    svc, m = make_service(), Monitor()
    m.record(svc.tap("DEADBEEF"), 0)
    api = Api(svc, TOKEN, "/web/static", 20, 50, m, lambda: 5000)
    assert api.handle("GET", "/api/alerts", {}, b"").status == 401
    data = json.loads(api.handle("GET", "/api/alerts", ADMIN, b"").body)
    assert data["alerts"][0]["kind"] == "UNKNOWN_CARD" and data["alerts"][0]["age_ms"] == 5000
    assert api.handle("POST", "/api/alerts/clear", ADMIN, b"").status == 200
    assert json.loads(api.handle("GET", "/api/alerts", ADMIN, b"").body)["alerts"] == []
    plain = Api(svc, TOKEN, "/web/static")  # 沒有 monitor 也能回應
    assert json.loads(plain.handle("GET", "/api/alerts", ADMIN, b"").body)["alerts"] == []


# --- 班次摘要（E26） ---------------------------------------------------------

def test_run_summary_recorded_at_new_run():
    svc = make_service(ALLOW_NEGATIVE_BALANCE=True)
    svc.tap(UID1)
    svc.tap(UID2)
    advance_to(svc, 2)
    svc.tap(UID1)                         # 自己下車 20
    advance_to(svc, 4)
    svc.advance_stop()                    # P002 自動結算 A→E 學生 24
    s = svc.stats()
    assert s["recent_runs"] == [{"run_id": 1, "board": 2, "alight": 1, "auto": 1, "revenue": 44}]
    assert s["cur_run"] == {"run_id": 2, "board": 0, "alight": 0, "auto": 0, "revenue": 0}


def test_recent_runs_bounded():
    svc = make_service()
    for _ in range(7):
        advance_to(svc, 4)
        svc.advance_stop()
    runs = svc.stats()["recent_runs"]
    assert [r["run_id"] for r in runs] == [3, 4, 5, 6, 7]


def test_run_summary_rolls_back():
    repo = MemoryRepo()
    svc = make_service(repo)
    svc.tap(UID1)
    advance_to(svc, 4)
    before = svc.stats()
    repo.fail = True
    assert svc.advance_stop()["code"] == "SAVE_FAILED"
    assert svc.stats() == before
    repo.fail = False
    assert svc.advance_stop()["code"] == "NEW_RUN"
    assert len(svc.stats()["recent_runs"]) == 1


def test_stats_without_run_fields_upgrade():
    repo = MemoryRepo()
    svc = make_service(repo)
    svc.tap(UID1)
    old = json.loads(json.dumps(repo.data))
    del old["stats"]["cur_run"]
    del old["stats"]["recent_runs"]
    svc2 = make_service(MemoryRepo(old))
    s = svc2.stats()
    assert s["board"][0] == 1             # 其他統計保留
    assert s["cur_run"]["run_id"] == 1 and s["recent_runs"] == []
