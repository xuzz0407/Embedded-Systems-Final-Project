# 每位乘客獨立的乘車狀態機（F2）。
#
#   IDLE    --有效上車-->              ON_BUS
#   ON_BUS  --同站重複刷卡-->          ON_BUS（不扣款，Q7 定案 2026-12-19）
#   ON_BUS  --下車且扣款成功並保存-->   IDLE
#   ON_BUS  --下車但餘額不足-->        PENDING（已記錄下車站與應付車資）
#   PENDING --補扣成功並保存-->        IDLE
#
# 進行中的行程存在 active_trips：{passenger_id: trip}；乘客沒有進行中行程即為 IDLE。
# trip 欄位：
#   trip_id, passenger_id, run_id,
#   boarding_stop, boarding_index,
#   alighting_stop, alighting_index   （ON_BUS 時為 None）
#   status          "ON_BUS" | "PENDING"
#   fare            下車時計算的應付車資（ON_BUS 時為 None）
#   payment_status  "UNPAID"（已付款的行程會從 active_trips 移除）
# 「實際下車事件」與「付款狀態」分開保存（規格 4.5 節、分析文件 C2）。

IDLE = "IDLE"
ON_BUS = "ON_BUS"
PENDING = "PENDING"


def passenger_state(active_trips, passenger_id):
    trip = active_trips.get(passenger_id)
    if trip is None:
        return IDLE
    return trip["status"]


def new_trip(trip_id, passenger_id, run_id, boarding_stop, boarding_index):
    return {
        "trip_id": trip_id,
        "passenger_id": passenger_id,
        "run_id": run_id,
        "boarding_stop": boarding_stop,
        "boarding_index": boarding_index,
        "alighting_stop": None,
        "alighting_index": None,
        "status": ON_BUS,
        "fare": None,
        "payment_status": "UNPAID",
    }


def mark_alighted(trip, alighting_stop, alighting_index, fare):
    """記錄下車事件（尚未付款）。"""
    if trip["status"] != ON_BUS:
        raise ValueError("trip is not ON_BUS")
    trip["alighting_stop"] = alighting_stop
    trip["alighting_index"] = alighting_index
    trip["fare"] = fare


def on_board_count(active_trips):
    """車上人數：有效上車且尚未記錄下車的行程數。PENDING 已下車，不計入。"""
    n = 0
    for t in active_trips.values():
        if t["status"] == ON_BUS:
            n += 1
    return n


def pending_count(active_trips):
    n = 0
    for t in active_trips.values():
        if t["status"] == PENDING:
            n += 1
    return n
