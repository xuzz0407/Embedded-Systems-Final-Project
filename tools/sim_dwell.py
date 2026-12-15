"""停站策略模擬器（候選 I23）：比較自動行駛的幾種停站策略。

直接使用韌體的 core/autopilot.py（停站倒數、刷卡延長、統計預測加時）與 core/forecast.py，
在電腦上模擬很多趟，量測：
  - 漏載：想上車的人還沒刷到卡，車就開走了
  - 漏刷：要下車的人還沒刷到卡，車就開走了（實際會變成終點自動結算）
  - 停站時間：每趟在 A–D 站總共停了多久（終點不算，終點要按按鈕）

乘客模型（下方常數）是「假設值」，不是實測資料；結果用來比較策略的相對差異，不代表真實數字。
同一個 seed 下，每種策略遇到的乘客（人數、目的地、走到讀卡機的時間）完全相同。

用法（只需要 Python 3 標準函式庫）：
    python3 tools/sim_dwell.py                 # 印出結果表
    python3 tools/sim_dwell.py --svg out.svg   # 另外輸出簡報用的比較圖
"""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "firmware"))

from core.autopilot import AutoPilot  # noqa: E402
from core import forecast  # noqa: E402

STOPS = ["A", "B", "C", "D", "E"]
N = len(STOPS)

# ---- 乘客模型（假設值）-------------------------------------------------------
BOARD_MEAN = [2.5, 1.5, 1.0, 0.5, 0.0]   # 各站平均上車人數（卜瓦松分布）
DEST_WEIGHT = {                           # 從某站上車後，各下車站的相對權重
    0: [0, 1, 4, 2, 1],                   # A 上車的人多半到 C
    1: [0, 0, 1, 3, 1],                   # B 上車的人多半到 D
    2: [0, 0, 0, 2, 1],
    3: [0, 0, 0, 0, 1],
}
BOARD_READY_MS = (0, 6000)     # 上車的人在到站後多久走到讀卡機（均勻分布）
ALIGHT_READY_MS = (2000, 12000)  # 下車的人從座位走到讀卡機要多久
TAP_MS = 1500                  # 每個人刷卡（含排隊移動）佔用讀卡機的時間
STEP_MS = 100                  # 與 main.autopilot_task 相同的 tick 間隔

# ---- 比較的策略（參數同 config.py）--------------------------------------------
STRATEGIES = [
    ("固定停 8 秒", dict(dwell_ms=8000, extend_ms=0, max_dwell_ms=20000, predict_ms_per_person=0)),
    ("固定停 20 秒", dict(dwell_ms=20000, extend_ms=0, max_dwell_ms=20000, predict_ms_per_person=0)),
    ("刷卡延長", dict(dwell_ms=8000, extend_ms=3000, max_dwell_ms=20000, predict_ms_per_person=0)),
    ("刷卡延長＋統計預測", dict(dwell_ms=8000, extend_ms=3000, max_dwell_ms=20000, predict_ms_per_person=2000)),
]


def poisson(rng, mean):
    if mean <= 0:
        return 0
    import math
    limit, k, p = math.exp(-mean), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def pick_dest(rng, origin):
    w = DEST_WEIGHT[origin]
    r = rng.random() * sum(w)
    for j, x in enumerate(w):
        r -= x
        if r < 0:
            return j
    return N - 1


def demand(seed, run, s):
    """這一趟 s 站的新乘客：[(目的地, 走到讀卡機的毫秒數)]，與策略無關。"""
    rng = random.Random(seed * 1000003 + run * 97 + s)
    k = poisson(rng, BOARD_MEAN[s])
    return [(pick_dest(rng, s), rng.uniform(*BOARD_READY_MS)) for _ in range(k)], rng


class Sim:
    def __init__(self, params, seed):
        self.ap = AutoPilot(enabled=True, **params)
        self.seed = seed
        self.od = [[0] * N for _ in range(N)]
        self.board = [0] * N
        self.runs = 0
        self.riders = []     # 系統上的乘車紀錄：{"b": 上車站, "d": 目的地, "ghost": 漏刷但人已下車}
        self.clock = 0
        self.missed_board = 0
        self.missed_alight = 0
        self.dwell_total = 0

    def predict(self, s):
        origins = [r["b"] for r in self.riders]
        return forecast.predict_stop(self.od, self.board, self.runs, origins, s)

    def stop(self, run, s):
        new, rng = demand(self.seed, run, s)
        queue = []
        for r in self.riders:
            if r["d"] == s and not r["ghost"]:
                queue.append((rng.uniform(*ALIGHT_READY_MS), "alight", r))
        for d, ready in new:
            queue.append((ready, "board", {"b": s, "d": d, "ghost": False}))
        queue.sort(key=lambda x: x[0])
        status = {"run_id": run, "current_stop_index": s, "is_terminal": False}
        arrived = self.clock
        self.ap.tick(self.clock, status, self.predict)
        free = 0
        done = []   # 每個人刷完卡的時間（相對到站）
        for ready, _, _ in queue:
            start = max(ready, free)
            free = start + TAP_MS
            done.append(free)
        i = 0
        while True:
            t = self.clock - arrived
            while i < len(queue) and done[i] <= t:
                _, kind, r = queue[i]
                if kind == "board":
                    self.riders.append(r)
                    self.board[s] += 1
                    self.ap.on_result({"ok": True, "code": "BOARDED"}, self.clock)
                else:
                    self.riders.remove(r)
                    self.od[r["b"]][s] += 1
                    self.ap.on_result({"ok": True, "code": "ALIGHTED"}, self.clock)
                i += 1
            if self.ap.tick(self.clock, status, self.predict):
                break
            self.clock += STEP_MS
        for _, kind, r in queue[i:]:
            if kind == "board":
                self.missed_board += 1
            else:
                self.missed_alight += 1
                r["ghost"] = True   # 人已下車但沒刷到，系統以為還在車上
        self.dwell_total += self.clock - arrived
        self.clock += STEP_MS

    def run(self, run):
        for s in range(N - 1):
            self.stop(run, s)
        # 終點：按按鈕前大家都有時間刷卡；沒刷到的漏刷乘客自動結算（不計入 od）
        self.ap.tick(self.clock, {"run_id": run, "current_stop_index": N - 1, "is_terminal": True}, self.predict)
        for r in self.riders:
            if not r["ghost"]:
                self.od[r["b"]][N - 1] += 1
        self.riders = []
        self.runs += 1
        self.clock += STEP_MS


def simulate(runs=100, seeds=(1, 2, 3, 4, 5)):
    results = []
    for name, params in STRATEGIES:
        mb = ma = dw = 0
        for seed in seeds:
            sim = Sim(params, seed)
            for run in range(1, runs + 1):
                sim.run(run)
            mb += sim.missed_board
            ma += sim.missed_alight
            dw += sim.dwell_total
        total = runs * len(seeds)
        results.append({
            "name": name,
            "missed_board": mb / total,
            "missed_alight": ma / total,
            "dwell_s": dw / total / 1000,
        })
    return results, runs * len(seeds)


def svg_chart(results, n_runs):
    """三個並排的水平長條圖（同一色，直接標數值）。"""
    panels = [
        ("每趟漏載（人）", "missed_board", "%.2f"),
        ("每趟漏刷（人）", "missed_alight", "%.2f"),
        ("每趟停站總時間（秒）", "dwell_s", "%.0f"),
    ]
    W, H = 1200, 400
    left, top, row_h, bar_h = 190, 92, 62, 24
    pw, gap = 300, 30
    font = "font-family=\"'Noto Sans TC','Microsoft JhengHei','PingFang TC','WenQuanYi Zen Hei',sans-serif\""
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" %s>' % (W, H, W, H, font),
           '<rect width="100%" height="100%" fill="#ffffff"/>',
           '<text x="24" y="40" font-size="22" font-weight="700" fill="#191919">自動行駛停站策略比較（模擬）</text>',
           '<text x="24" y="66" font-size="14" fill="#666666">每種策略模擬 %d 趟，遇到的乘客完全相同；乘客模型為假設值，只比較策略間的相對差異</text>' % n_runs]
    for i, r in enumerate(results):
        y = top + 22 + i * row_h + row_h / 2
        weight = "700" if i == len(results) - 1 else "400"
        out.append('<text x="%d" y="%.0f" font-size="15" text-anchor="end" font-weight="%s" fill="#191919" dominant-baseline="middle">%s</text>'
                   % (left - 14, y, weight, r["name"]))
    for p, (title, key, fmt) in enumerate(panels):
        x0 = left + p * (pw + gap)
        vmax = max(r[key] for r in results) or 1
        out.append('<text x="%d" y="%d" font-size="15" font-weight="700" fill="#191919">%s</text>' % (x0, top + 8, title))
        out.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#d9d9d9" stroke-width="1"/>'
                   % (x0, top + 22, x0, top + 22 + row_h * len(results)))
        for i, r in enumerate(results):
            y = top + 22 + i * row_h + (row_h - bar_h) / 2
            w = (pw - 70) * r[key] / vmax
            if w < 8:
                w = 0   # 太短（含 0）就不畫長條，只標數值
            else:
                out.append('<path d="M%d,%.1f h%.1f a4,4 0 0 1 4,4 v%d a4,4 0 0 1 -4,4 h-%.1f z" fill="#257de0"><title>%s：%s</title></path>'
                           % (x0, y, w - 4, bar_h - 8, w - 4, r["name"], fmt % r[key]))
            out.append('<text x="%.1f" y="%.1f" font-size="14" fill="#191919" dominant-baseline="middle">%s</text>'
                       % (x0 + w + 8, y + bar_h / 2, fmt % r[key]))
    out.append('</svg>')
    return "\n".join(out)


def main():
    results, n_runs = simulate()
    print("策略比較（%d 趟，每趟平均）" % n_runs)
    print("%-14s %8s %8s %10s" % ("策略", "漏載", "漏刷", "停站秒數"))
    for r in results:
        print("%-14s %8.2f %8.2f %10.1f" % (r["name"], r["missed_board"], r["missed_alight"], r["dwell_s"]))
    if "--svg" in sys.argv:
        path = sys.argv[sys.argv.index("--svg") + 1]
        with open(path, "w", encoding="utf-8") as f:
            f.write(svg_chart(results, n_runs))
        print("已輸出", path)


if __name__ == "__main__":
    main()
