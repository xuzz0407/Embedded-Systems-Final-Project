# Q8：交易紀錄滿載壓力測試。
# 用獨立資料夾 /data_stress 產生超過 MAX_TRANSACTIONS 筆交易，量測每次存檔時間、
# 剩餘 RAM 與快照大小，最後刪除測試資料。不會讀寫正式資料（/data/state.json）。
# 12-15 更新：先把帳戶開到 MAX_PASSENGERS 上限，並且每趟留一人坐到終點自動結算，
# 讓快照裡的統計、漏刷更正紀錄（auto_trips）、最近班次都是滿的，量到的是最壞情況。
# 用法（板子上需已有 config.py、core/、storage/）：
#   mpremote run tests/hardware/stress_transactions.py
# 注意：執行時 main.py 已被中斷，Wi-Fi 與 HTTP 沒有在跑，實際運作時可用 RAM 會再少一些。
import gc
import os
import time

import config
from core.transaction import TicketingService
from storage.repository import JsonRepository

try:
    from time import ticks_ms, ticks_diff
except ImportError:  # 電腦端 CPython 試跑用
    def ticks_ms():
        return int(time.time() * 1000)

    def ticks_diff(a, b):
        return a - b

DATA_DIR = "/data_stress"
NAME = "state.json"
EXTRA = 30          # 超過上限後再多做幾筆，確認移除最舊紀錄的路徑也正常
REPORT_EVERY = 50   # 每多少筆交易印一次統計


def cleanup():
    for suffix in ("", ".tmp", ".bak"):
        try:
            os.remove(DATA_DIR + "/" + NAME + suffix)
        except OSError:
            pass
    try:
        os.rmdir(DATA_DIR)
    except OSError:
        pass


def file_size(path):
    try:
        return os.stat(path)[6]
    except OSError:
        return 0


cleanup()
gc.collect()
print("開始：MAX_TRANSACTIONS =", config.MAX_TRANSACTIONS, " 剩餘 RAM =", gc.mem_free())

svc = TicketingService(JsonRepository(DATA_DIR, NAME), config)
# 帳戶開到上限（假 UID，只存在測試資料夾）
max_p = getattr(config, "MAX_PASSENGERS", len(config.SEED_PASSENGERS))
i = 0
while len(svc.state["passengers"]) < max_p:
    r = svc.enroll("F0%06X" % i, "regular", 100)
    i += 1
    if not r.get("ok"):
        print("  開戶失敗：", r.get("code"))
        break
uids = [p["uid"] for p in svc.state["passengers"].values()]
pids = list(svc.state["passengers"].keys())
print("帳戶數：", len(pids))
target = config.MAX_TRANSACTIONS + EXTRA

times = []          # 這一區間每次操作（含存檔）的毫秒數
worst = 0
min_free = gc.mem_free()
min_live = min_free
next_report = REPORT_EVERY
failures = 0
req = 0
oom_at = None       # 第一次 MemoryError 發生時的交易筆數


class OutOfMemory(Exception):
    pass


def timed(fn, *args):
    global worst, min_free, failures, oom_at
    t0 = ticks_ms()
    try:
        r = fn(*args)
    except MemoryError:
        oom_at = total_tx()
        raise OutOfMemory()
    dt = ticks_diff(ticks_ms(), t0)
    times.append(dt)
    if dt > worst:
        worst = dt
    if r.get("code") == "SAVE_FAILED":
        failures += 1
        print("  !! 存檔失敗：", r.get("error"))
    free = gc.mem_free()
    if free < min_free:
        min_free = free
    # 回收後的剩餘 RAM 才是真正的餘裕（上面的數字含尚未回收的暫存物件）
    gc.collect()
    live = gc.mem_free()
    global min_live
    if live < min_live:
        min_live = live
    return r


def total_tx():
    st = svc.state
    return len(st["transactions"]) + st["transactions_dropped"]


def run_one_round():
    global req
    # 餘額低時先儲值，避免餘額為負被拒絕上車
    for pid in pids:
        if svc.state["passengers"][pid]["balance"] < 50:
            req += 1
            timed(svc.topup, pid, 100, "stress-%d" % req)
    for uid in uids:            # 第一站上車
        timed(svc.tap, uid)
    timed(svc.advance_stop)     # 前進一站
    for uid in uids[:-1]:       # 下車扣款；最後一人坐到終點，由清車自動結算
        timed(svc.tap, uid)
    while True:                 # 開到終點再開新一趟
        r = timed(svc.advance_stop)
        if r.get("code") == "NEW_RUN" or not r.get("ok"):
            break



t_start = ticks_ms()
while total_tx() < target:
    try:
        run_one_round()
    except (OutOfMemory, MemoryError):
        if oom_at is None:
            oom_at = total_tx()
        print("  !! 記憶體不足（MemoryError），停在第 %d 筆交易" % oom_at)
        break
    if total_tx() >= next_report:
        avg = sum(times) // len(times) if times else 0
        print("交易 %4d 筆｜快照 %6d bytes｜本區間每次存檔 平均 %4d ms、最久 %4d ms｜剩餘 RAM %d" % (
            total_tx(), file_size(DATA_DIR + "/" + NAME), avg, max(times) if times else 0, gc.mem_free()))
        times = []
        next_report += REPORT_EVERY

elapsed = ticks_diff(ticks_ms(), t_start)
st = svc.state
print("產生完成：保留 %d 筆、已移除 %d 筆、費時 %d 秒" % (
    len(st["transactions"]), st["transactions_dropped"], elapsed // 1000))

# 模擬開機重新載入滿載快照
svc = None
gc.collect()
t0 = ticks_ms()
try:
    svc = TicketingService(JsonRepository(DATA_DIR, NAME), config)
    load_ms = ticks_diff(ticks_ms(), t0)
    print("重新載入：%d ms，保留 %d 筆" % (load_ms, len(svc.state["transactions"])))
except MemoryError:
    print("  !! 重新載入時記憶體不足：開機讀取這份快照會失敗")

print("==== 結果 ====")
print("最久單次存檔：%d ms" % worst)
print("最低剩餘 RAM（未回收）：%d bytes" % min_free)
print("最低剩餘 RAM（每次操作後 gc.collect）：%d bytes ← 真正的餘裕" % min_live)
print("滿載快照大小：%d bytes" % file_size(DATA_DIR + "/" + NAME))
if svc is not None:
    print("帳戶 %d 個、漏刷更正紀錄 %d 筆、最近班次 %d 趟" % (
        len(svc.state["passengers"]), len(svc.state.get("auto_trips", [])),
        len(svc.state["stats"].get("recent_runs", []))))
print("存檔失敗次數：%d" % failures)
if oom_at is not None:
    print("結論：約 %d 筆交易時記憶體不足，MAX_TRANSACTIONS 應低於此值並保留餘裕。" % oom_at)
elif failures:
    print("結論：出現存檔失敗（多半也是記憶體不足），請把輸出貼給 Claude。")
else:
    print("結論：%d 筆滿載可正常運作。" % config.MAX_TRANSACTIONS)

svc = None
cleanup()
gc.collect()
print("已刪除測試資料 %s，正式資料未變動。" % DATA_DIR)
