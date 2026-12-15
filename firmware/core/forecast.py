# 統計預測停站：用營運統計預測某一站「大概幾個人下車、幾個人上車」。
#
# 下車預測（條件機率）：
#   車上每位乘客都知道上車站 b。過去從 b 上車、而且還坐到 s 站（含）以後的人裡，
#   有多少比例在 s 站下車：h(b, s) = od[b][s] / (od[b][s] + od[b][s+1] + ...)。
#   預測下車人數 = 車上每位乘客的 h 加總。
#   某個上車站還沒有任何資料時，假設剩下的站機率相同：h = 1 / (剩下站數)。
#   只用 od（乘客自己刷卡下車）；od_auto 是終點自動結算，不代表真正的下車站。
# 上車預測：該站累計上車人次 / 完成趟數（沒有完成任何一趟時為 0）。終點不能上車，固定為 0。
#
# 純計算，不改任何狀態；大小只和站數、車上人數有關。可在電腦端測試。


def alight_hazard(od_row, s):
    """從某站上車的乘客「坐到 s 站時在 s 站下車」的機率；沒有資料回傳 None。"""
    rest = 0
    for j in range(s, len(od_row)):
        rest += od_row[j]
    if rest <= 0:
        return None
    return od_row[s] / rest


def predict_stop(od, board, runs, origins, s):
    """預測 s 站的上下車人數。

    od: 起訖點矩陣；board: 各站累計上車人次；runs: 完成趟數；
    origins: 目前車上乘客的上車站序清單。
    回傳 {"stop_index", "alight", "board", "runs", "prior"}；prior 表示有乘客的上車站沒有資料，用了平均假設。
    """
    n = len(board)
    if s < 0 or s >= n:
        return None
    alight = 0.0
    prior = False
    for b in origins:
        if b >= s:
            continue  # 理論上不會發生：還沒到上車站之後
        h = alight_hazard(od[b], s)
        if h is None:
            h = 1.0 / (n - s)
            prior = True
        alight += h
    if s == n - 1 or runs <= 0:
        boarding = 0.0
    else:
        boarding = board[s] / runs
    return {
        "stop_index": s,
        "alight": round(alight, 1),
        "board": round(boarding, 1),
        "total": round(alight + boarding, 2),
        "runs": runs,
        "prior": prior,
    }


def extra_dwell_ms(prediction, ms_per_person):
    """依預測人數多給的停站時間（毫秒）。"""
    if not prediction or ms_per_person <= 0:
        return 0
    return int(prediction["total"] * ms_per_person)


def oled_line(stop_id, prediction):
    """OLED 一行，例如 NEXT C OFF2 ON1；沒有預測時回傳空字串。"""
    if not prediction:
        return ""
    return "NEXT %s OFF%d ON%d" % (stop_id, int(prediction["alight"] + 0.5), int(prediction["board"] + 0.5))
