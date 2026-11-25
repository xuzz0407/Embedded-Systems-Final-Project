# 站點與路線控制（F2）。
# 路線狀態以 dict 表示，方便直接放進快照：
#   {"route_id", "stop_ids", "current_stop_index", "run_id"}


def new_route(route_id, stop_ids):
    if len(stop_ids) < 2:
        raise ValueError("route needs at least 2 stops")
    seen = {}
    for s in stop_ids:
        if s in seen:
            raise ValueError("duplicate stop id " + str(s))
        seen[s] = True
    return {
        "route_id": route_id,
        "stop_ids": list(stop_ids),
        "current_stop_index": 0,
        "run_id": 1,
    }


def current_stop(route):
    return route["stop_ids"][route["current_stop_index"]]


def is_terminal(route):
    return route["current_stop_index"] >= len(route["stop_ids"]) - 1


def stop_index(route, stop_id):
    stops = route["stop_ids"]
    for i in range(len(stops)):
        if stops[i] == stop_id:
            return i
    return -1
