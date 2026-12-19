# 交易協調服務（F2、F3、F4）。
#
# TicketingService 是唯一會修改帳戶、行程、站點與交易的地方；
# RFID、按鈕與 Web API 都呼叫同一組方法。
#
# 寫入序列化：所有寫入方法都是同步函式，內部沒有 await。
# 在 MicroPython asyncio 單執行緒事件迴圈中，一個方法執行完之前
# 不會有其他協程插入，因此刷卡、儲值、推站不會互相覆蓋。
# 若日後改用 _thread 雙核心，必須另外加鎖。
#
# 一致性：每次寫入先在記憶體套用，再交給 repository 保存；
# 保存失敗時還原記憶體狀態並回傳 SAVE_FAILED，不回報成功（規格 T13）。

from core import fare as fare_mod
from core import passenger as passenger_mod
from core import station as station_mod
from core import trip as trip_mod
from core import forecast as forecast_mod

SNAPSHOT_VERSION = 1

# 交易類型：BOARD / ALIGHT 為事件（amount 固定 0），FARE / TOPUP 為金額變動。
# amount 一律表示「餘額變動量」：扣款為負數、儲值為正數。
TX_BOARD = "BOARD"
TX_ALIGHT = "ALIGHT"
TX_FARE = "FARE"
TX_TOPUP = "TOPUP"
TX_ENROLL = "ENROLL"   # 現場註冊新卡；amount＝初始餘額
TX_REFUND = "REFUND"   # 漏刷更正退款；amount＝退回金額（正數）

# 終點自動結算的行程保留最近幾筆，供站務人員更正實際下車站（漏刷補救，I02）。
MAX_AUTO_TRIPS = 10

# 營運統計（OD 矩陣、各站上下車、車資收入）。大小只和站數有關，不隨交易筆數成長。
# 舊快照沒有 stats 欄位時開機自動補成 0；快照版本不升級，舊資料不必刪除。
_STATS_MATRICES = ("od", "od_auto")
_STATS_VECTORS = ("board", "alight")


MAX_RECENT_RUNS = 5


def new_run_summary(run_id):
    return {"run_id": run_id, "board": 0, "alight": 0, "auto": 0, "revenue": 0}


def new_stats(n_stops, since_seq=1, run_id=1):
    return {
        "od": [[0] * n_stops for _ in range(n_stops)],       # 自己刷卡下車：od[上車站][下車站]
        "od_auto": [[0] * n_stops for _ in range(n_stops)],  # 終點清車自動結算
        "board": [0] * n_stops,
        "alight": [0] * n_stops,
        "revenue": 0,       # 實際扣到的車資累計（FARE），不含儲值
        "runs": 0,          # 完成的趟數（終點按按鈕開新一趟時 +1）
        "peak_load": 0,     # 車上同時最多人數
        "since_seq": since_seq,  # 統計從哪個交易序號開始（歸零後會變）
        "cur_run": new_run_summary(run_id),  # 目前這一趟的摘要
        "recent_runs": [],                   # 最近 MAX_RECENT_RUNS 趟的摘要（舊到新），建立後不再修改
    }


def _stats_ok(stats, n):
    if not isinstance(stats, dict):
        return False
    for k in _STATS_MATRICES:
        m = stats.get(k)
        if not isinstance(m, list) or len(m) != n:
            return False
        for row in m:
            if not isinstance(row, list) or len(row) != n:
                return False
    for k in _STATS_VECTORS:
        v = stats.get(k)
        if not isinstance(v, list) or len(v) != n:
            return False
    for k in ("revenue", "runs", "peak_load", "since_seq"):
        if not _is_int(stats.get(k)):
            return False
    return True


def _copy_stats(stats):
    out = {}
    for k in stats:
        v = stats[k]
        if k in _STATS_MATRICES:
            out[k] = [list(row) for row in v]
        elif isinstance(v, dict):
            out[k] = dict(v)
        elif isinstance(v, list):
            out[k] = list(v)
        else:
            out[k] = v
    return out


def _get(settings, name, default=None):
    return getattr(settings, name, default)


def _result(ok, code, **fields):
    r = {"ok": ok, "code": code}
    for k in fields:
        r[k] = fields[k]
    return r


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


class TicketingService:
    def __init__(self, repository, settings):
        """repository：需提供 load() -> dict 或 None，以及 save(state)。
        settings：具有 config.py 中同名屬性的物件（通常直接傳入 config 模組）。
        """
        self.repo = repository
        self.fare_table = _get(settings, "FARE_TABLE")
        self.min_boarding_balance = _get(settings, "MIN_BOARDING_BALANCE", 0)
        self.settle_on_topup = _get(settings, "SETTLE_PENDING_ON_TOPUP", True)
        self.allow_negative = _get(settings, "ALLOW_NEGATIVE_BALANCE", False)
        self.max_topup = _get(settings, "MAX_TOPUP_AMOUNT", 1000)
        self.max_balance = _get(settings, "MAX_BALANCE", 10000)
        self.max_transactions = _get(settings, "MAX_TRANSACTIONS", 300)
        self.max_request_ids = _get(settings, "MAX_REQUEST_IDS", 100)
        self.capacity = _get(settings, "BUS_CAPACITY", 0) or 0  # 0 = 不顯示擁擠度
        self.max_passengers = _get(settings, "MAX_PASSENGERS", 10)
        self.auto_enroll = _get(settings, "AUTO_ENROLL_UNKNOWN", False)
        self.auto_enroll_type = _get(settings, "AUTO_ENROLL_TYPE", "regular")
        self.auto_enroll_balance = _get(settings, "AUTO_ENROLL_BALANCE", 0)

        loaded = repository.load()
        if loaded is not None:
            if loaded.get("version") != SNAPSHOT_VERSION:
                raise ValueError("unsupported snapshot version")
            self.state = loaded
            self.restored = True
            n = len(loaded["route"]["stop_ids"])
            run_id = loaded["route"]["run_id"]
            if not _stats_ok(loaded.get("stats"), n):
                # 舊快照（或站數不符）：統計從 0 開始，下一次寫入時一起保存。
                loaded["stats"] = new_stats(n, loaded.get("next_seq", 1), run_id)
            if not isinstance(loaded.get("auto_trips"), list):
                loaded["auto_trips"] = []
            stats = loaded["stats"]
            if not isinstance(stats.get("cur_run"), dict):
                stats["cur_run"] = new_run_summary(run_id)
            if not isinstance(stats.get("recent_runs"), list):
                stats["recent_runs"] = []
        else:
            self.state = self._initial_state(settings)
            self.restored = False
            try:
                self.repo.save(self.state)
            except Exception:
                # 首次保存失敗不阻止開機；下一次寫入會再嘗試保存。
                pass

    # ------------------------------------------------------------------
    # 初始化與內部工具
    # ------------------------------------------------------------------
    def _initial_state(self, settings):
        return {
            "version": SNAPSHOT_VERSION,
            "route": station_mod.new_route(_get(settings, "ROUTE_ID", "R1"), _get(settings, "STOP_IDS")),
            "passengers": passenger_mod.validate_seed(_get(settings, "SEED_PASSENGERS", [])),
            "active_trips": {},
            "transactions": [],
            "transactions_dropped": 0,
            "next_seq": 1,
            "next_trip_seq": 1,
            "request_results": {},
            "request_order": [],
            "stats": new_stats(len(_get(settings, "STOP_IDS")), 1, 1),
            "auto_trips": [],
        }

    def _backup(self):
        """還原用的淺層備份，避免在 Pico 上複製整份交易紀錄。

        前提（約定）：交易 dict 與 request_results 的項目建立後不再修改，
        所以清單／字典只複製參照即可；會被修改的乘客、行程、路線則各自複製一份。
        """
        st = self.state
        b = {}
        for k in st:
            v = st[k]
            if k == "passengers" or k == "active_trips":
                b[k] = {kk: dict(vv) for kk, vv in v.items()}
            elif k == "stats":
                b[k] = _copy_stats(v)  # 巢狀清單要深層複製，回滾時統計才會一起還原
            elif k == "auto_trips":
                b[k] = [dict(x) for x in v]  # 更正時會修改 corrected 欄位
            elif isinstance(v, dict):
                b[k] = dict(v)
            elif isinstance(v, list):
                b[k] = list(v)
            else:
                b[k] = v
        return b

    def _apply(self, mutate):
        """在記憶體套用 mutate()，再保存；保存失敗則還原。"""
        backup = self._backup()
        try:
            result = mutate()
            self.repo.save(self.state)
        except Exception as e:
            self.state = backup
            return _result(False, "SAVE_FAILED", error=str(e))
        return result

    def _add_tx(self, tx_type, passenger_id, trip_id, amount, balance_after, stop_id):
        st = self.state
        seq = st["next_seq"]
        st["next_seq"] = seq + 1
        tx = {
            "transaction_id": "T%06d" % seq,
            "sequence": seq,
            "type": tx_type,
            "passenger_id": passenger_id,
            "trip_id": trip_id,
            "amount": amount,
            "balance_after": balance_after,
            "stop_id": stop_id,
            "run_id": st["route"]["run_id"],
        }
        txs = st["transactions"]
        txs.append(tx)
        while len(txs) > self.max_transactions:
            txs.pop(0)
            st["transactions_dropped"] += 1
        return tx

    def _settle(self, p, trip):
        """扣車資並結束行程。允許負餘額時可扣到負數；否則呼叫前需確認餘額足夠。"""
        p["balance"] -= trip["fare"]
        stats = self.state["stats"]
        stats["revenue"] += trip["fare"]
        stats["cur_run"]["revenue"] += trip["fare"]
        tx = self._add_tx(TX_FARE, p["id"], trip["trip_id"], -trip["fare"], p["balance"], trip["alighting_stop"])
        del self.state["active_trips"][p["id"]]
        return tx

    # ------------------------------------------------------------------
    # 刷卡（F1、F2、F3、F4）
    # ------------------------------------------------------------------
    def tap(self, raw_uid):
        try:
            uid = passenger_mod.normalize_uid(raw_uid)
        except ValueError:
            return _result(False, "INVALID_UID")

        st = self.state
        p = passenger_mod.find_by_uid(st["passengers"], uid)
        route = st["route"]
        stop = station_mod.current_stop(route)
        if p is None:
            if self.auto_enroll:
                return self._tap_new_card(uid, stop)
            return _result(False, "UNKNOWN_CARD", stop=stop, uid_last4=uid[-4:])

        pid = p["id"]
        base = {"passenger_id": pid, "passenger_type": p["type"], "stop": stop,
                "uid_last4": p["uid"][-4:]}
        state = trip_mod.passenger_state(st["active_trips"], pid)

        if state == trip_mod.IDLE:
            return self._board(p, base)
        if state == trip_mod.ON_BUS:
            return self._alight(p, base)
        return self._retry_pending(p, base)

    def _new_pid(self):
        n = 0
        for pid in self.state["passengers"]:
            if pid[:1] == "P" and pid[1:].isdigit() and int(pid[1:]) > n:
                n = int(pid[1:])
        return "P%03d" % (n + 1)

    def _tap_new_card(self, uid, stop):
        """未登錄卡第一次刷卡：自動開戶並上車（AUTO_ENROLL_UNKNOWN）。
        開戶與上車一起存檔；任一步失敗就整筆還原，不留下空帳戶。"""
        st = self.state
        reason = None
        if station_mod.is_terminal(st["route"]):
            reason = "NO_FURTHER_STOPS"
        elif len(st["passengers"]) >= self.max_passengers:
            reason = "PASSENGER_LIMIT"
        elif self.check_enroll_params(self.auto_enroll_type, self.auto_enroll_balance):
            reason = "INVALID_CONFIG"
        if reason:
            return _result(False, "UNKNOWN_CARD", stop=stop, uid_last4=uid[-4:], reason=reason)

        outer = self._backup()
        pid = self._new_pid()
        conflict = False
        for q in st["passengers"].values():
            if q["uid"][-4:] == uid[-4:]:
                conflict = True
        p = {"id": pid, "uid": uid, "type": self.auto_enroll_type, "balance": self.auto_enroll_balance}
        st["passengers"][pid] = p
        self._add_tx(TX_ENROLL, pid, None, p["balance"], p["balance"], stop)
        base = {"passenger_id": pid, "passenger_type": p["type"], "stop": stop, "uid_last4": uid[-4:],
                "enrolled": True, "last4_conflict": conflict}
        r = self._board(p, base)
        if not r["ok"]:
            self.state = outer
            if r["code"] != "SAVE_FAILED":
                r = _result(False, "UNKNOWN_CARD", stop=stop, uid_last4=uid[-4:], reason=r["code"])
        return r

    def _board(self, p, base):
        st = self.state
        route = st["route"]
        if station_mod.is_terminal(route):
            return _result(False, "NO_FURTHER_STOPS", balance=p["balance"], **base)
        if p["balance"] < self.min_boarding_balance:
            return _result(False, "LOW_BALANCE", balance=p["balance"], **base)

        def mutate():
            trip_id = "TR%05d" % st["next_trip_seq"]
            st["next_trip_seq"] += 1
            idx = route["current_stop_index"]
            st["active_trips"][p["id"]] = trip_mod.new_trip(
                trip_id, p["id"], route["run_id"], route["stop_ids"][idx], idx)
            tx = self._add_tx(TX_BOARD, p["id"], trip_id, 0, p["balance"], base["stop"])
            stats = st["stats"]
            stats["board"][idx] += 1
            stats["cur_run"]["board"] += 1
            load = trip_mod.on_board_count(st["active_trips"])
            if load > stats["peak_load"]:
                stats["peak_load"] = load
            extra = {}
            if self.capacity > 0:
                # 滿載只提示、不拒絕上車（2026-12-15 使用者確認）
                extra = {"load": load, "capacity": self.capacity, "full": load >= self.capacity}
            for k in extra:
                base[k] = extra[k]
            return _result(True, "BOARDED", balance=p["balance"], trip_id=trip_id,
                           transaction_id=tx["transaction_id"], **base)

        return self._apply(mutate)

    def _alight(self, p, base):
        st = self.state
        route = st["route"]
        trip = st["active_trips"][p["id"]]
        idx = route["current_stop_index"]

        if idx == trip["boarding_index"]:
            # 同站重複刷卡：維持 ON_BUS，不扣款（Q7 定案 2026-12-19）。
            return _result(False, "ALREADY_BOARDED", balance=p["balance"], **base)
        if trip["run_id"] != route["run_id"]:
            return _result(False, "TRIP_RUN_MISMATCH", balance=p["balance"], **base)
        try:
            fare = fare_mod.calculate_fare(trip["boarding_index"], idx, p["type"],
                                           self.fare_table, len(route["stop_ids"]))
        except fare_mod.FareError:
            return _result(False, "INVALID_TRIP", balance=p["balance"], **base)

        def mutate():
            trip_mod.mark_alighted(trip, route["stop_ids"][idx], idx, fare)
            self._add_tx(TX_ALIGHT, p["id"], trip["trip_id"], 0, p["balance"], base["stop"])
            stats = st["stats"]
            stats["od"][trip["boarding_index"]][idx] += 1
            stats["alight"][idx] += 1
            stats["cur_run"]["alight"] += 1
            if self.allow_negative or p["balance"] >= fare:
                tx = self._settle(p, trip)
                return _result(True, "ALIGHTED", fare=fare, balance=p["balance"],
                               trip_id=trip["trip_id"], transaction_id=tx["transaction_id"], **base)
            # 餘額不足且不允許負餘額：行程轉 PENDING（ALLOW_NEGATIVE_BALANCE = False 時）。
            trip["status"] = trip_mod.PENDING
            return _result(False, "INSUFFICIENT_BALANCE", fare=fare, balance=p["balance"],
                           trip_id=trip["trip_id"], **base)

        return self._apply(mutate)

    def _retry_pending(self, p, base):
        trip = self.state["active_trips"][p["id"]]
        if p["balance"] < trip["fare"]:
            return _result(False, "PENDING_UNPAID", fare=trip["fare"], balance=p["balance"],
                           trip_id=trip["trip_id"], **base)

        def mutate():
            tx = self._settle(p, trip)
            return _result(True, "PENDING_SETTLED", fare=trip["fare"], balance=p["balance"],
                           trip_id=trip["trip_id"], transaction_id=tx["transaction_id"], **base)

        return self._apply(mutate)

    # ------------------------------------------------------------------
    # 站點推進（F2）
    # ------------------------------------------------------------------
    def advance_stop(self):
        st = self.state
        route = st["route"]
        if not station_mod.is_terminal(route):
            def mutate():
                route["current_stop_index"] += 1
                return _result(True, "ADVANCED", stop=station_mod.current_stop(route),
                               run_id=route["run_id"], terminal=station_mod.is_terminal(route))
            return self._apply(mutate)

        # 已在終點（Q6，2026-12-13 定案）：再按一次按鈕＝「終點清車」後開新一趟。
        # 車上仍是 ON_BUS 的乘客一律視為在終點下車並照常扣款（與自己刷卡下車同價），
        # 每位都會留下 ALIGHT（auto=True）與 FARE 交易，不靜默清除行程（規格 T17）。
        # 已是 PENDING 的行程保留，等儲值或刷卡補扣。整個動作與開新一趟一起保存。
        terminal_idx = route["current_stop_index"]
        terminal_stop = station_mod.current_stop(route)
        on_bus = []
        for pid in sorted(st["active_trips"]):
            if st["active_trips"][pid]["status"] == trip_mod.ON_BUS:
                on_bus.append(pid)
        fares = {}
        for pid in on_bus:
            trip = st["active_trips"][pid]
            p = st["passengers"][pid]
            try:
                fares[pid] = fare_mod.calculate_fare(trip["boarding_index"], terminal_idx, p["type"],
                                                     self.fare_table, len(route["stop_ids"]))
            except fare_mod.FareError:
                return _result(False, "INVALID_TRIP", stop=terminal_stop, passenger_id=pid)

        def mutate_new_run():
            auto = []
            for pid in on_bus:
                trip = st["active_trips"][pid]
                p = st["passengers"][pid]
                fare = fares[pid]
                trip_mod.mark_alighted(trip, terminal_stop, terminal_idx, fare)
                tx = self._add_tx(TX_ALIGHT, pid, trip["trip_id"], 0, p["balance"], terminal_stop)
                tx["auto"] = True
                stats = st["stats"]
                stats["od_auto"][trip["boarding_index"]][terminal_idx] += 1
                stats["alight"][terminal_idx] += 1
                stats["cur_run"]["auto"] += 1
                if self.allow_negative or p["balance"] >= fare:
                    fare_tx = self._settle(p, trip)
                    fare_tx["auto"] = True  # 網頁據此標示「終點自動扣款」
                    at = st["auto_trips"]
                    at.append({"trip_id": trip["trip_id"], "passenger_id": pid, "type": p["type"],
                               "run_id": trip["run_id"], "boarding_index": trip["boarding_index"],
                               "alighting_index": terminal_idx, "fare": fare,
                               "fare_seq": fare_tx["sequence"], "corrected": False})
                    while len(at) > MAX_AUTO_TRIPS:
                        at.pop(0)
                else:
                    trip["status"] = trip_mod.PENDING
                auto.append({"passenger_id": pid, "fare": fare, "balance": p["balance"]})
            stats = st["stats"]
            stats["runs"] += 1
            stats["recent_runs"].append(stats["cur_run"])
            while len(stats["recent_runs"]) > MAX_RECENT_RUNS:
                stats["recent_runs"].pop(0)
            route["current_stop_index"] = 0
            route["run_id"] += 1
            stats["cur_run"] = new_run_summary(route["run_id"])
            return _result(True, "NEW_RUN", stop=station_mod.current_stop(route), terminal_stop=terminal_stop,
                           run_id=route["run_id"], terminal=False,
                           auto_alighted=len(auto), auto_alight=auto)
        return self._apply(mutate_new_run)

    # ------------------------------------------------------------------
    # 模擬儲值（F4、F6）
    # ------------------------------------------------------------------
    def topup(self, passenger_id, amount, request_id):
        st = self.state
        if not isinstance(request_id, str) or not (1 <= len(request_id) <= 64):
            return _result(False, "INVALID_REQUEST_ID")

        prev = st["request_results"].get(request_id)
        if prev is not None:
            if prev["passenger_id"] == passenger_id and prev["amount"] == amount:
                r = dict(prev["result"])
                r["duplicate"] = True
                return r
            return _result(False, "REQUEST_ID_CONFLICT")

        p = st["passengers"].get(passenger_id) if isinstance(passenger_id, str) else None
        if p is None:
            return _result(False, "UNKNOWN_PASSENGER")
        if not _is_int(amount) or amount <= 0 or amount > self.max_topup:
            return _result(False, "INVALID_AMOUNT", max_amount=self.max_topup)
        if p["balance"] + amount > self.max_balance:
            return _result(False, "BALANCE_LIMIT", max_balance=self.max_balance)

        def mutate():
            p["balance"] += amount
            tx = self._add_tx(TX_TOPUP, p["id"], None, amount, p["balance"],
                              station_mod.current_stop(st["route"]))
            settled = None
            trip = st["active_trips"].get(p["id"])
            if (self.settle_on_topup and trip is not None and trip["status"] == trip_mod.PENDING
                    and p["balance"] >= trip["fare"]):
                settled = self._settle(p, trip)["transaction_id"]
            result = _result(True, "TOPPED_UP", passenger_id=p["id"], amount=amount,
                             balance=p["balance"], transaction_id=tx["transaction_id"],
                             settled_transaction_id=settled, duplicate=False)
            st["request_results"][request_id] = {
                "passenger_id": passenger_id, "amount": amount, "result": dict(result)}
            order = st["request_order"]
            order.append(request_id)
            while len(order) > self.max_request_ids:
                old = order.pop(0)
                st["request_results"].pop(old, None)
            return result

        return self._apply(mutate)

    # ------------------------------------------------------------------
    # 現場註冊新卡（I07）
    # ------------------------------------------------------------------
    def check_enroll_params(self, ptype, balance):
        """回傳錯誤代碼，參數正確則回傳 None。"""
        if ptype not in passenger_mod.PASSENGER_TYPES or ptype not in self.fare_table:
            return "INVALID_TYPE"
        if not _is_int(balance) or balance < 0 or balance > self.max_topup:
            return "INVALID_AMOUNT"
        return None

    def enroll(self, raw_uid, ptype, balance):
        """建立新帳戶。卡片已登錄則回傳 ENROLL_DUPLICATE，不做任何修改。"""
        st = self.state
        try:
            uid = passenger_mod.normalize_uid(raw_uid)
        except ValueError:
            return _result(False, "INVALID_UID")
        stop = station_mod.current_stop(st["route"])
        existing = passenger_mod.find_by_uid(st["passengers"], uid)
        if existing is not None:
            return _result(False, "ENROLL_DUPLICATE", passenger_id=existing["id"],
                           passenger_type=existing["type"], uid_last4=uid[-4:], stop=stop)
        err = self.check_enroll_params(ptype, balance)
        if err:
            return _result(False, err, max_amount=self.max_topup)
        if len(st["passengers"]) >= self.max_passengers:
            return _result(False, "PASSENGER_LIMIT", max_passengers=self.max_passengers)

        pid = self._new_pid()
        conflict = False
        for p in st["passengers"].values():
            if p["uid"][-4:] == uid[-4:]:
                conflict = True  # 末 4 碼相同：乘客頁無法用末 4 碼查詢（會回 404）

        def mutate():
            st["passengers"][pid] = {"id": pid, "uid": uid, "type": ptype, "balance": balance}
            tx = self._add_tx(TX_ENROLL, pid, None, balance, balance, stop)
            return _result(True, "ENROLLED", passenger_id=pid, passenger_type=ptype,
                           uid_last4=uid[-4:], balance=balance, stop=stop,
                           transaction_id=tx["transaction_id"], last4_conflict=conflict)

        return self._apply(mutate)

    # ------------------------------------------------------------------
    # 漏刷更正（I02）：終點自動結算的行程，由站務人員更正實際下車站並退差額
    # ------------------------------------------------------------------
    def auto_trips(self):
        """最近的終點自動結算行程（新到舊），含可更正的下車站與各站車資。"""
        st = self.state
        stops = st["route"]["stop_ids"]
        out = []
        for t in reversed(st["auto_trips"]):
            v = dict(t)
            v["boarding_stop"] = stops[t["boarding_index"]]
            v["alighting_stop"] = stops[t["alighting_index"]]
            opts = []
            for i in range(t["boarding_index"] + 1, t["alighting_index"]):
                f = fare_mod.calculate_fare(t["boarding_index"], i, t["type"], self.fare_table, len(stops))
                opts.append({"stop_index": i, "stop": stops[i], "fare": f, "refund": t["fare"] - f})
            v["options"] = opts
            out.append(v)
        return out

    def correct_trip(self, trip_id, stop_index):
        st = self.state
        trip = None
        for t in st["auto_trips"]:
            if t["trip_id"] == trip_id:
                trip = t
        if trip is None:
            return _result(False, "TRIP_NOT_FOUND")
        if trip["corrected"]:
            return _result(False, "ALREADY_CORRECTED", trip_id=trip_id, refund=trip.get("refund"))
        b, e = trip["boarding_index"], trip["alighting_index"]
        if not _is_int(stop_index) or stop_index <= b or stop_index >= e:
            return _result(False, "INVALID_STOP")
        p = st["passengers"].get(trip["passenger_id"])
        if p is None:
            return _result(False, "UNKNOWN_PASSENGER")
        stops = st["route"]["stop_ids"]
        new_fare = fare_mod.calculate_fare(b, stop_index, trip["type"], self.fare_table, len(stops))
        refund = trip["fare"] - new_fare
        if refund <= 0:
            return _result(False, "NO_REFUND")
        if p["balance"] + refund > self.max_balance:
            return _result(False, "BALANCE_LIMIT", max_balance=self.max_balance)

        def mutate():
            p["balance"] += refund
            tx = self._add_tx(TX_REFUND, p["id"], trip_id, refund, p["balance"], stops[stop_index])
            trip["corrected"] = True
            trip["corrected_index"] = stop_index
            trip["refund"] = refund
            stats = st["stats"]
            if trip["fare_seq"] >= stats["since_seq"]:
                # 這趟的自動結算仍在目前統計範圍內：改記到實際下車站，收入扣回退款
                if stats["od_auto"][b][e] > 0:
                    stats["od_auto"][b][e] -= 1
                    stats["alight"][e] -= 1
                stats["od"][b][stop_index] += 1
                stats["alight"][stop_index] += 1
                stats["revenue"] -= refund
            return _result(True, "REFUNDED", passenger_id=p["id"], trip_id=trip_id,
                           stop=stops[stop_index], old_fare=trip["fare"], fare=new_fare,
                           refund=refund, balance=p["balance"], transaction_id=tx["transaction_id"])

        return self._apply(mutate)

    # ------------------------------------------------------------------
    # 營運統計歸零（站務頁，需管理密碼）：只清統計，不動餘額、行程與交易紀錄。
    # ------------------------------------------------------------------
    def reset_stats(self):
        st = self.state

        def mutate():
            st["stats"] = new_stats(len(st["route"]["stop_ids"]), st["next_seq"], st["route"]["run_id"])
            return _result(True, "STATS_RESET", since_seq=st["next_seq"])

        return self._apply(mutate)

    # ------------------------------------------------------------------
    # 查詢（唯讀，供 OLED 與 Web 使用）
    # ------------------------------------------------------------------
    def status(self):
        st = self.state
        route = st["route"]
        return {
            "route_id": route["route_id"],
            "stops": list(route["stop_ids"]),
            "current_stop_index": route["current_stop_index"],
            "current_stop": station_mod.current_stop(route),
            "is_terminal": station_mod.is_terminal(route),
            "run_id": route["run_id"],
            "on_board_count": trip_mod.on_board_count(st["active_trips"]),
            "pending_count": trip_mod.pending_count(st["active_trips"]),
            "transactions_dropped": st["transactions_dropped"],
            "last_sequence": st["next_seq"] - 1,
            "capacity": self.capacity,
        }

    def forecast(self, stop_index):
        """預測某一站的上下車人數（統計預測停站）；站序超出範圍回傳 None。"""
        st = self.state
        run_id = st["route"]["run_id"]
        origins = []
        for t in st["active_trips"].values():
            if t["status"] == trip_mod.ON_BUS and t["run_id"] == run_id:
                origins.append(t["boarding_index"])
        s = st["stats"]
        return forecast_mod.predict_stop(s["od"], s["board"], s["runs"], origins, stop_index)

    def forecast_next(self):
        """目前站的下一站預測；在終點時回傳 None。"""
        route = self.state["route"]
        if station_mod.is_terminal(route):
            return None
        return self.forecast(route["current_stop_index"] + 1)

    def stats(self):
        st = self.state
        s = st["stats"]
        out = _copy_stats(s)
        out["recent_runs"] = [dict(r) for r in s["recent_runs"]]
        out["stops"] = list(st["route"]["stop_ids"])
        out["capacity"] = self.capacity
        out["on_board_count"] = trip_mod.on_board_count(st["active_trips"])
        return out

    def _passenger_view(self, pid):
        st = self.state
        p = st["passengers"][pid]
        trip = st["active_trips"].get(pid)
        return {
            "id": pid,
            "uid_masked": passenger_mod.mask_uid(p["uid"]),
            "type": p["type"],
            "balance": p["balance"],
            "state": trip_mod.passenger_state(st["active_trips"], pid),
            "boarding_stop": trip["boarding_stop"] if trip else None,
            "pending_fare": trip["fare"] if (trip and trip["status"] == trip_mod.PENDING) else None,
        }

    def passengers(self):
        return [self._passenger_view(pid) for pid in sorted(self.state["passengers"].keys())]

    def card(self, last4, limit=10):
        """乘客自助查詢：只用卡號末 4 碼（刷卡時 OLED 會顯示）。
        找不到、或有兩張以上的卡末 4 碼相同而無法分辨時，回傳 None。"""
        tail = (last4 or "").strip().upper()
        if len(tail) != 4:
            return None
        hits = [k for k, v in self.state["passengers"].items() if v["uid"][-4:] == tail]
        if len(hits) != 1:
            return None
        pid = hits[0]
        mine = []
        if limit > 0:
            for t in reversed(self.state["transactions"]):
                if t["passenger_id"] == pid:
                    mine.append(t)
                    if len(mine) >= limit:
                        break
        return {"passenger": self._passenger_view(pid), "transactions": mine}

    def fares(self):
        return {"stops": list(self.state["route"]["stop_ids"]), "fare_table": self.fare_table}

    def transactions(self, limit=20):
        txs = self.state["transactions"]
        if limit <= 0:
            return []
        recent = txs[-limit:]
        recent.reverse()  # 最新在前
        return recent
