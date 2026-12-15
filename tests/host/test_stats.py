# 營運統計（OD 矩陣、各站上下車、車資收入）與擁擠度
import json

from web.api import Api
from drivers.display import idle_lines, result_lines, load_line, MAX_COLS
from helpers import make_service, advance_to, MemoryRepo, UID1, UID2, UID3

TOKEN = "secret-123"
ADMIN = {"x-admin-token": TOKEN}


def total(m):
    return sum(sum(row) for row in m)


def test_new_state_has_zero_stats():
    s = make_service().stats()
    assert s["stops"] == ["A", "B", "C", "D", "E"]
    assert total(s["od"]) == 0 and total(s["od_auto"]) == 0
    assert s["board"] == [0] * 5 and s["alight"] == [0] * 5
    assert s["revenue"] == 0 and s["runs"] == 0 and s["peak_load"] == 0


def test_self_alight_counts_od_and_revenue():
    svc = make_service()
    svc.tap(UID1)                  # A 上車
    advance_to(svc, 2)
    r = svc.tap(UID1)              # C 下車，一般 20 元
    s = svc.stats()
    assert s["od"][0][2] == 1 and total(s["od"]) == 1
    assert total(s["od_auto"]) == 0
    assert s["board"][0] == 1 and s["alight"][2] == 1
    assert s["revenue"] == r["fare"] == 20


def test_terminal_auto_alight_counts_separately():
    svc = make_service()
    svc.tap(UID1)                  # P001 A 上車
    advance_to(svc, 1)
    svc.tap(UID2)                  # P002 B 上車
    advance_to(svc, 4)
    svc.tap(UID2)                  # P002 自己在 E 下車
    r = svc.advance_stop()         # 終點清車：P001 自動結算
    assert r["code"] == "NEW_RUN"
    s = svc.stats()
    assert s["od"][1][4] == 1 and total(s["od"]) == 1
    assert s["od_auto"][0][4] == 1 and total(s["od_auto"]) == 1
    assert s["alight"][4] == 2
    assert s["runs"] == 1
    fares = -sum(t["amount"] for t in svc.state["transactions"] if t["type"] == "FARE")
    assert s["revenue"] == fares


def test_rejected_taps_not_counted():
    svc = make_service()
    svc.tap("DEADBEEF")            # 陌生卡
    svc.tap(UID1)
    svc.tap(UID1)                  # 同站重複刷卡
    s = svc.stats()
    assert s["board"] == [1, 0, 0, 0, 0]
    assert total(s["od"]) == 0 and s["revenue"] == 0


def test_topup_not_revenue():
    svc = make_service()
    assert svc.topup("P001", 50, "r1")["ok"]
    assert svc.stats()["revenue"] == 0


def test_pending_fare_counted_when_settled():
    svc = make_service(ALLOW_NEGATIVE_BALANCE=False, SETTLE_PENDING_ON_TOPUP=True)
    svc.tap(UID3)                  # P003 餘額 20，A 上車
    advance_to(svc, 4)
    r = svc.tap(UID3)              # A→E 一般 30 元，不足 → PENDING
    assert r["code"] == "INSUFFICIENT_BALANCE"
    s = svc.stats()
    assert s["od"][0][4] == 1 and s["revenue"] == 0
    svc.topup("P003", 100, "r1")   # 儲值後自動補扣
    assert svc.stats()["revenue"] == 30


def test_peak_load_and_full_flag():
    svc = make_service(BUS_CAPACITY=3)
    r1 = svc.tap(UID1)
    assert r1["load"] == 1 and r1["capacity"] == 3 and r1["full"] is False
    svc.tap(UID2)
    r3 = svc.tap(UID3)             # 第 3 人：滿載但仍可上車
    assert r3["ok"] and r3["code"] == "BOARDED"
    assert r3["full"] is True and r3["load"] == 3
    assert svc.stats()["peak_load"] == 3
    assert svc.status()["capacity"] == 3


def test_no_capacity_no_load_fields():
    r = make_service().tap(UID1)
    assert "full" not in r and "load" not in r


def test_save_failure_rolls_back_stats():
    repo = MemoryRepo()
    svc = make_service(repo)
    svc.tap(UID1)
    advance_to(svc, 2)
    before = svc.stats()
    repo.fail = True
    assert svc.tap(UID1)["code"] == "SAVE_FAILED"
    assert svc.stats() == before
    advance_to_fail = svc.advance_stop()
    assert advance_to_fail["code"] == "SAVE_FAILED"
    assert svc.stats() == before
    repo.fail = False
    assert svc.tap(UID1)["ok"]
    assert svc.stats()["od"][0][2] == 1


def test_terminal_clear_rolls_back_stats():
    repo = MemoryRepo()
    svc = make_service(repo)
    svc.tap(UID1)
    advance_to(svc, 4)
    before = svc.stats()
    repo.fail = True
    assert svc.advance_stop()["code"] == "SAVE_FAILED"
    assert svc.stats() == before


def test_old_snapshot_without_stats_loads():
    repo = MemoryRepo()
    svc = make_service(repo)
    svc.tap(UID1)
    advance_to(svc, 1)
    svc.tap(UID1)
    old = json.loads(json.dumps(repo.data))
    del old["stats"]               # 模擬 12-15 以前的快照
    svc2 = make_service(MemoryRepo(old))
    s = svc2.stats()
    assert total(s["od"]) == 0 and s["since_seq"] == old["next_seq"]
    assert svc2.passengers()[0]["balance"] == svc.passengers()[0]["balance"]
    svc2.tap(UID1)                 # 之後照常累計並保存
    assert svc2.stats()["board"][1] == 1


def test_stats_persist_across_restart():
    repo = MemoryRepo()
    svc = make_service(repo)
    svc.tap(UID1)
    advance_to(svc, 3)
    svc.tap(UID1)
    svc2 = make_service(MemoryRepo(repo.data))
    assert svc2.stats()["od"][0][3] == 1


def test_reset_keeps_balances_and_transactions():
    svc = make_service()
    svc.tap(UID1)
    advance_to(svc, 2)
    svc.tap(UID1)
    n_tx = len(svc.state["transactions"])
    bal = svc.passengers()[0]["balance"]
    r = svc.reset_stats()
    assert r["ok"] and r["since_seq"] == svc.state["next_seq"]
    s = svc.stats()
    assert total(s["od"]) == 0 and s["revenue"] == 0 and s["since_seq"] == r["since_seq"]
    assert len(svc.state["transactions"]) == n_tx
    assert svc.passengers()[0]["balance"] == bal


def test_reset_save_failure():
    repo = MemoryRepo()
    svc = make_service(repo)
    svc.tap(UID1)
    repo.fail = True
    assert svc.reset_stats()["code"] == "SAVE_FAILED"
    assert svc.stats()["board"][0] == 1


def test_stats_view_is_a_copy():
    svc = make_service()
    s = svc.stats()
    s["od"][0][1] = 99
    assert svc.stats()["od"][0][1] == 0


def test_api_stats_and_reset():
    api = Api(make_service(BUS_CAPACITY=3), TOKEN, "/web/static", 20, 50)
    assert api.handle("GET", "/api/stats", {}, b"").status == 401
    assert api.handle("POST", "/api/stats/reset", {}, b"").status == 401
    resp = api.handle("GET", "/api/stats", ADMIN, b"")
    data = json.loads(resp.body)
    assert resp.status == 200 and data["capacity"] == 3 and len(data["od"]) == 5
    assert api.handle("GET", "/api/stats/reset", ADMIN, b"").status == 405
    resp = api.handle("POST", "/api/stats/reset", ADMIN, b"")
    assert resp.status == 200 and json.loads(resp.body)["code"] == "STATS_RESET"


def test_load_line():
    assert load_line(0, 0) == "ON BUS: 0"
    assert load_line(0, 3) == "LOAD 0/3 [---]"
    assert load_line(1, 3) == "LOAD 1/3 [#--]"
    assert load_line(2, 3) == "LOAD 2/3 [##-]"
    assert load_line(3, 3) == "LOAD 3/3 FULL"
    assert load_line(1, 10) == "LOAD 1/10 [#---]"
    for on in range(0, 12):
        assert len(load_line(on, 10)) <= MAX_COLS


def test_oled_lines_with_capacity():
    svc = make_service(BUS_CAPACITY=3)
    svc.tap(UID1)
    svc.tap(UID2)
    lines = idle_lines(svc.status())
    assert "LOAD 2/3 [##-]" in lines
    r = svc.tap(UID3)
    lines = result_lines(r)
    assert "BUS FULL 3/3" in lines
    assert all(len(x) <= MAX_COLS for x in lines)
