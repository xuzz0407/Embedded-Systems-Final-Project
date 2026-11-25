# 純計費邏輯（F3）。
# 只回傳車資，不修改帳戶或行程資料。所有金額為新臺幣整數。


class FareError(ValueError):
    pass


def calculate_fare(boarding_stop, alighting_stop, passenger_type, fare_config, stop_count=None):
    """依上下車站的「站點索引」與票種計算車資。

    boarding_stop / alighting_stop：站點在路線中的索引（0 起算）。
    fare_config：{"regular": {"first_segment": 15, "per_extra_segment": 5}, ...}
    stop_count：若提供，會檢查索引是否在路線範圍內。

    單向路線，經過的區段數 = alighting_stop - boarding_stop，必須 >= 1；
    同站或逆向視為無效（規格 T06）。
    """
    for idx in (boarding_stop, alighting_stop):
        if not isinstance(idx, int) or isinstance(idx, bool) or idx < 0:
            raise FareError("invalid stop index")
        if stop_count is not None and idx >= stop_count:
            raise FareError("stop index out of range")

    segments = alighting_stop - boarding_stop
    if segments < 1:
        raise FareError("same stop or reverse direction")

    rule = fare_config.get(passenger_type)
    if rule is None:
        raise FareError("unknown passenger type")

    first = rule["first_segment"]
    extra = rule["per_extra_segment"]
    fare = first + extra * (segments - 1)
    if not isinstance(fare, int) or fare < 0:
        raise FareError("fare config must produce non-negative int")
    return fare
