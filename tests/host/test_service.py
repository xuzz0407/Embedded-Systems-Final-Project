# F2、F4 核心流程（T01–T08、T11–T13、T17）
from helpers import make_service, advance_to, MemoryRepo, UID1, UID2, UID3


def test_t01_cards_map_to_accounts():
    svc = make_service()
    assert svc.tap(UID1)["passenger_id"] == "P001"
    assert svc.tap(UID2)["passenger_id"] == "P002"
    assert svc.tap(UID3)["passenger_id"] == "P003"


def test_t02_unknown_card_no_change():
    repo = MemoryRepo()
    svc = make_service(repo)
    before = repo.saves
    r = svc.tap("DEADBEEF")
    assert not r["ok"] and r["code"] == "UNKNOWN_CARD"
    assert repo.saves == before
    assert svc.state["transactions"] == []


def test_t03_board_a_alight_d():
    svc = make_service()
    r = svc.tap(UID1)
    assert r["ok"] and r["code"] == "BOARDED" and r["stop"] == "A"
    advance_to(svc, 3)
    r = svc.tap(UID1)
    assert r["ok"] and r["code"] == "ALIGHTED"
    assert r["fare"] == 25 and r["balance"] == 75
    types = [t["type"] for t in svc.state["transactions"]]
    assert types == ["BOARD", "ALIGHT", "FARE"]
    assert [t["amount"] for t in svc.state["transactions"] if t["type"] == "FARE"] == [-25]
    assert svc.passengers()[0]["state"] == "IDLE"


def test_t04_interleaved_passengers():
    svc = make_service()
    svc.tap(UID1)               # P001 A 上車
    advance_to(svc, 1)
    svc.tap(UID2)               # P002 B 上車
    assert svc.status()["on_board_count"] == 2
    advance_to(svc, 2)
    r1 = svc.tap(UID1)          # P001 C 下車：一般 2 段 = 20
    assert r1["fare"] == 20 and r1["balance"] == 80
    advance_to(svc, 4)
    r2 = svc.tap(UID2)          # P002 E 下車：學生 3 段 = 12 + 8 = 20
    assert r2["fare"] == 20 and r2["balance"] == 80
    assert svc.status()["on_board_count"] == 0


def test_t05_same_stop_repeat_tap():
    svc = make_service()
    svc.tap(UID1)
    r = svc.tap(UID1)
    assert not r["ok"] and r["code"] == "ALREADY_BOARDED"
    assert len(svc.state["transactions"]) == 1
    assert svc.passengers()[0]["state"] == "ON_BUS"


def test_cannot_board_at_terminal():
    svc = make_service()
    advance_to(svc, 4)
    r = svc.tap(UID1)
    assert not r["ok"] and r["code"] == "NO_FURTHER_STOPS"


def test_min_boarding_balance():
    svc = make_service(MIN_BOARDING_BALANCE=50)
    r = svc.tap(UID3)  # 餘額 20
    assert r["code"] == "LOW_BALANCE"
    assert svc.tap(UID1)["code"] == "BOARDED"


def test_t08_insufficient_goes_pending():
    svc = make_service()
    svc.tap(UID3)               # 餘額 20，A 上車
    advance_to(svc, 3)          # D：車資 25
    r = svc.tap(UID3)
    assert not r["ok"] and r["code"] == "INSUFFICIENT_BALANCE"
    assert r["balance"] == 20 and r["fare"] == 25
    p3 = [p for p in svc.passengers() if p["id"] == "P003"][0]
    assert p3["state"] == "PENDING" and p3["pending_fare"] == 25
    st = svc.status()
    assert st["on_board_count"] == 0 and st["pending_count"] == 1
    # 不可出現負餘額，也沒有 FARE 交易
    assert all(t["type"] != "FARE" for t in svc.state["transactions"])


def test_negative_balance_allowed_on_alight():
    svc = make_service(ALLOW_NEGATIVE_BALANCE=True)
    svc.tap(UID3)               # 餘額 20，A 上車
    advance_to(svc, 3)          # D：車資 25
    r = svc.tap(UID3)
    assert r["ok"] and r["code"] == "ALIGHTED"
    assert r["fare"] == 25 and r["balance"] == -5
    p3 = svc.passengers()[2]
    assert p3["state"] == "IDLE" and p3["balance"] == -5
    assert svc.status()["pending_count"] == 0
    assert [t["amount"] for t in svc.state["transactions"] if t["type"] == "FARE"] == [-25]


def test_negative_balance_blocks_boarding_until_topup():
    svc = make_service(ALLOW_NEGATIVE_BALANCE=True)
    svc.tap(UID3)
    advance_to(svc, 3)
    svc.tap(UID3)               # 餘額 -5
    r = svc.tap(UID3)
    assert not r["ok"] and r["code"] == "LOW_BALANCE" and r["balance"] == -5
    r = svc.topup("P003", 10, "req-neg")
    assert r["ok"] and r["balance"] == 5 and r["settled_transaction_id"] is None
    assert svc.tap(UID3)["code"] == "BOARDED"


def test_low_but_positive_balance_can_board():
    svc = make_service(ALLOW_NEGATIVE_BALANCE=True)
    svc.state["passengers"]["P003"]["balance"] = 5   # 只剩 5 元，不到首段票價
    assert svc.tap(UID3)["code"] == "BOARDED"


def test_pending_cannot_board_and_retry_tap():
    svc = make_service()
    svc.tap(UID3)
    advance_to(svc, 3)
    svc.tap(UID3)
    r = svc.tap(UID3)
    assert r["code"] == "PENDING_UNPAID"
    assert svc.passengers()[2]["state"] == "PENDING"


def test_pending_settled_by_topup():
    svc = make_service()
    svc.tap(UID3)
    advance_to(svc, 3)
    svc.tap(UID3)
    r = svc.topup("P003", 10, "req-1")
    assert r["ok"] and r["settled_transaction_id"] is not None
    assert r["balance"] == 5   # 20 + 10 - 25
    assert svc.passengers()[2]["state"] == "IDLE"


def test_pending_settled_by_tap_when_auto_settle_off():
    svc = make_service(SETTLE_PENDING_ON_TOPUP=False)
    svc.tap(UID3)
    advance_to(svc, 3)
    svc.tap(UID3)
    r = svc.topup("P003", 10, "req-1")
    assert r["settled_transaction_id"] is None
    r = svc.tap(UID3)
    assert r["ok"] and r["code"] == "PENDING_SETTLED" and r["balance"] == 5


def test_t11_topup_dedup():
    svc = make_service()
    r1 = svc.topup("P001", 50, "demo-topup-001")
    r2 = svc.topup("P001", 50, "demo-topup-001")
    assert r1["ok"] and r2["ok"] and r2["duplicate"]
    assert r1["transaction_id"] == r2["transaction_id"]
    assert svc.passengers()[0]["balance"] == 150
    assert len(svc.state["transactions"]) == 1


def test_topup_request_id_conflict():
    svc = make_service()
    svc.topup("P001", 50, "x")
    r = svc.topup("P001", 60, "x")
    assert not r["ok"] and r["code"] == "REQUEST_ID_CONFLICT"


def test_t10_invalid_topups():
    svc = make_service()
    for amount in (0, -5, 1.5, "10", True, None, 1001):
        r = svc.topup("P001", amount, "r-%s" % amount)
        assert not r["ok"] and r["code"] == "INVALID_AMOUNT", amount
    assert svc.topup("P999", 10, "r-x")["code"] == "UNKNOWN_PASSENGER"
    assert svc.topup("P001", 10, "")["code"] == "INVALID_REQUEST_ID"
    assert svc.topup("P001", 10, None)["code"] == "INVALID_REQUEST_ID"
    assert svc.passengers()[0]["balance"] == 100
    assert svc.state["transactions"] == []


def test_balance_limit():
    svc = make_service(MAX_BALANCE=150)
    assert svc.topup("P001", 60, "a")["code"] == "BALANCE_LIMIT"
    assert svc.topup("P001", 50, "b")["ok"]


def test_request_id_cache_bounded():
    svc = make_service(MAX_REQUEST_IDS=3)
    for i in range(5):
        svc.topup("P001", 1, "r%d" % i)
    assert len(svc.state["request_results"]) == 3
    assert "r0" not in svc.state["request_results"]


def test_t12_restore_after_restart():
    repo = MemoryRepo()
    svc = make_service(repo)
    svc.tap(UID1)
    advance_to(svc, 2)
    svc.topup("P002", 30, "t12")
    svc2 = make_service(repo)
    assert svc2.restored
    assert svc2.status()["current_stop"] == "C"
    assert svc2.passengers()[0]["state"] == "ON_BUS"
    assert svc2.passengers()[1]["balance"] == 130
    r = svc2.tap(UID1)
    assert r["code"] == "ALIGHTED" and r["fare"] == 20
    # 重啟後去重紀錄仍有效
    assert svc2.topup("P002", 30, "t12")["duplicate"]
    assert svc2.passengers()[1]["balance"] == 130


def test_t13_save_failure_rolls_back():
    repo = MemoryRepo()
    svc = make_service(repo)
    svc.tap(UID1)
    advance_to(svc, 3)
    repo.fail = True
    r = svc.tap(UID1)
    assert not r["ok"] and r["code"] == "SAVE_FAILED"
    assert svc.passengers()[0]["balance"] == 100
    assert svc.passengers()[0]["state"] == "ON_BUS"
    r = svc.topup("P001", 10, "f1")
    assert r["code"] == "SAVE_FAILED"
    assert "f1" not in svc.state["request_results"]
    assert svc.advance_stop()["code"] == "SAVE_FAILED"
    assert svc.status()["current_stop"] == "D"
    repo.fail = False
    r = svc.tap(UID1)
    assert r["ok"] and r["balance"] == 75


def test_sequence_increments_and_persists():
    repo = MemoryRepo()
    svc = make_service(repo)
    svc.topup("P001", 1, "a")
    svc.topup("P001", 1, "b")
    svc2 = make_service(repo)
    r = svc2.topup("P001", 1, "c")
    seqs = [t["sequence"] for t in svc2.state["transactions"]]
    assert seqs == [1, 2, 3]
    assert r["transaction_id"] == "T000003"


def test_t17_terminal_auto_alights_remaining_passengers():
    svc = make_service()
    svc.tap(UID1)                 # 一般票 A 上車
    advance_to(svc, 1)
    svc.tap(UID2)                 # 學生票 B 上車
    advance_to(svc, 4)
    r = svc.advance_stop()        # 終點再按：全部下車扣款後開新一趟
    assert r["ok"] and r["code"] == "NEW_RUN" and r["auto_alighted"] == 2
    ps = svc.passengers()
    assert ps[0]["state"] == "IDLE" and ps[0]["balance"] == 100 - 30   # A→E 4 站
    assert ps[1]["state"] == "IDLE" and ps[1]["balance"] == 100 - 20   # B→E 3 站
    txs = svc.state["transactions"]
    auto = [t for t in txs if t.get("auto")]
    assert [t["type"] for t in auto] == ["ALIGHT", "FARE", "ALIGHT", "FARE"]
    assert all(t["stop_id"] == "E" for t in auto)
    fares = [t for t in txs if t["type"] == "FARE"]
    assert [t["amount"] for t in fares] == [-30, -20]
    st = svc.status()
    assert st["current_stop"] == "A" and st["run_id"] == 2 and st["on_board_count"] == 0


def test_terminal_self_alight_then_new_run():
    svc = make_service()
    svc.tap(UID1)
    advance_to(svc, 4)
    svc.tap(UID1)                 # 在終點自己刷卡下車
    r = svc.advance_stop()
    assert r["ok"] and r["code"] == "NEW_RUN" and r["auto_alighted"] == 0
    assert svc.passengers()[0]["balance"] == 70


def test_terminal_auto_alight_negative_balance():
    svc = make_service(ALLOW_NEGATIVE_BALANCE=True)
    svc.tap(UID3)                 # 餘額 20
    advance_to(svc, 4)
    r = svc.advance_stop()
    assert r["ok"] and r["auto_alighted"] == 1
    p = svc.passengers()[2]
    assert p["state"] == "IDLE" and p["balance"] == 20 - 30   # 允許負餘額


def test_terminal_auto_alight_pending_when_negative_not_allowed():
    svc = make_service(ALLOW_NEGATIVE_BALANCE=False)
    svc.tap(UID3)
    advance_to(svc, 4)
    r = svc.advance_stop()
    assert r["ok"] and r["code"] == "NEW_RUN"
    p = svc.passengers()[2]
    assert p["state"] == "PENDING" and p["balance"] == 20 and p["pending_fare"] == 30


def test_terminal_auto_alight_rolls_back_on_save_failure():
    svc = make_service()
    svc.tap(UID1)
    advance_to(svc, 4)
    svc.repo.fail = True
    assert svc.advance_stop()["code"] == "SAVE_FAILED"
    assert svc.passengers()[0]["state"] == "ON_BUS" and svc.passengers()[0]["balance"] == 100
    assert svc.status()["current_stop"] == "E"


def test_new_run_allowed_with_pending():
    svc = make_service()
    svc.tap(UID3)
    advance_to(svc, 4)
    svc.tap(UID3)                 # 車資 35 > 20，轉 PENDING
    assert svc.advance_stop()["code"] == "NEW_RUN"
    assert svc.passengers()[2]["state"] == "PENDING"


def test_transaction_cap_counts_dropped():
    svc = make_service(MAX_TRANSACTIONS=3)
    for i in range(5):
        svc.topup("P001", 1, "c%d" % i)
    assert len(svc.state["transactions"]) == 3
    assert svc.status()["transactions_dropped"] == 2
    assert [t["sequence"] for t in svc.transactions(10)] == [5, 4, 3]


def test_transactions_newest_first_and_limit():
    svc = make_service()
    for i in range(4):
        svc.topup("P001", 1, "n%d" % i)
    txs = svc.transactions(2)
    assert [t["sequence"] for t in txs] == [4, 3]
    assert svc.transactions(0) == []


def test_passengers_hide_full_uid():
    svc = make_service()
    for p in svc.passengers():
        assert "uid" not in p
        assert p["uid_masked"].startswith("*")


def test_save_failure_restores_trip_and_counters():
    # 淺層備份必須完整還原被修改的行程與序號
    repo = MemoryRepo()
    svc = make_service(repo)
    svc.tap(UID3)                 # P003 餘額 20
    advance_to(svc, 3)
    before_seq = svc.state["next_seq"]
    repo.fail = True
    assert svc.tap(UID3)["code"] == "SAVE_FAILED"
    trip = svc.state["active_trips"]["P003"]
    assert trip["status"] == "ON_BUS" and trip["alighting_stop"] is None and trip["fare"] is None
    assert svc.state["next_seq"] == before_seq
    assert len(svc.state["transactions"]) == 1
    repo.fail = False
    assert svc.tap(UID3)["code"] == "INSUFFICIENT_BALANCE"


def test_stored_topup_result_not_shared_with_caller():
    svc = make_service()
    r = svc.topup("P001", 5, "s1")
    r["balance"] = -1
    assert svc.topup("P001", 5, "s1")["balance"] == 105


def test_terminal_auto_fare_tx_is_marked_auto():
    # 終點自動結算的 FARE 也帶 auto，網頁才能標「終點自動扣款」；一般下車不帶。
    svc = make_service()
    svc.tap(UID1)
    svc.tap(UID2)
    svc.advance_stop()
    svc.tap(UID2)  # P002 正常刷卡下車
    while not svc.status()["is_terminal"]:
        svc.advance_stop()
    svc.advance_stop()  # 終點清車
    txs = svc.transactions(50)
    fares = [t for t in txs if t["type"] == "FARE"]
    auto = [t for t in fares if t.get("auto")]
    assert len(auto) == 1 and auto[0]["passenger_id"] == "P001"
    normal = [t for t in fares if not t.get("auto")]
    assert len(normal) == 1 and normal[0]["passenger_id"] == "P002"
