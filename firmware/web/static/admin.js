// 管理頁：全部乘客、全部交易、儲值。所有管理 API 都需要 X-Admin-Token。
"use strict";

const TX_LIMIT = 20;
const TOKEN_KEY = "bus-admin-token";
const ERROR_LABEL = {
  UNAUTHORIZED: "管理密碼錯誤",
  ADMIN_TOKEN_NOT_SET: "裝置未設定管理密碼（secrets.py 的 ADMIN_TOKEN），管理功能停用",
  INVALID_AMOUNT: "金額必須是正整數且不超過上限",
  UNKNOWN_PASSENGER: "找不到這個帳戶",
  BALANCE_LIMIT: "超過帳戶餘額上限",
  REQUEST_ID_CONFLICT: "請求編號衝突，請重新送出",
  INVALID_JSON: "請求格式錯誤",
  SAVE_FAILED: "裝置儲存失敗，餘額未變更",
  INVALID_TYPE: "票種不正確",
  ENROLL_DUPLICATE: "這張卡已經註冊過了",
  PASSENGER_LIMIT: "帳戶數已達上限",
  NO_RECENT_UNKNOWN: "找不到 60 秒內刷過的陌生卡，請改用感應註冊",
  ENROLL_NOT_AVAILABLE: "裝置不支援註冊",
  TRIP_NOT_FOUND: "找不到這筆行程（可能已超過保留筆數）",
  ALREADY_CORRECTED: "這一趟已經更正過了",
  INVALID_STOP: "下車站不正確",
  NO_REFUND: "這個下車站不需要退款",
};

let token = sessionStorage.getItem(TOKEN_KEY);
let lastSeq = null;
let selectedPid = null;
let timer = null;
let lastStatus = null;
let statsSeq = null;     // 上次抓統計時的交易序號；有新交易才重新抓
let statsDirty = true;

const authHeaders = () => ({ "X-Admin-Token": token });

// --- 登入 --------------------------------------------------------------
function showLogin(msg) {
  token = null;
  sessionStorage.removeItem(TOKEN_KEY);
  if (timer) { clearInterval(timer); timer = null; }
  $("console").hidden = true;
  $("logout").hidden = true;
  $("login").hidden = false;
  $("login-msg").textContent = msg || "";
  $("token").value = "";
  $("token").focus();
}

async function startConsole() {
  $("login").hidden = true;
  $("console").hidden = false;
  $("logout").hidden = false;
  lastSeq = null;
  statsDirty = true;
  await refresh();
  if (token && !timer) timer = setInterval(refresh, POLL_MS);
}

$("login-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  token = $("token").value;
  try {
    await getJson("/api/passengers", authHeaders());
  } catch (e) {
    showLogin(e.code ? (ERROR_LABEL[e.code] || e.code) : "連不到裝置，請確認和 Pico 在同一個網路。");
    return;
  }
  sessionStorage.setItem(TOKEN_KEY, token);
  startConsole();
});

$("logout").addEventListener("click", () => showLogin(""));

// --- 畫面 --------------------------------------------------------------
function describe(txs) {
  const t = txs[0];
  if (!t) return null;
  const prev = txs[1];
  const who = t.passenger_id;
  if (t.type === "BOARD") return { text: who + " 在 " + t.stop_id + " 站上車，餘額 " + money(t.balance_after) + " 元", ok: true };
  if (t.type === "FARE") {
    const alighted = prev && prev.type === "ALIGHT" && prev.trip_id === t.trip_id;
    let head = alighted ? who + " 在 " + t.stop_id + " 站下車，扣 " : who + " 補扣先前車資 ";
    if (t.auto || (alighted && prev.auto)) head = who + " 未刷卡下車，終點自動結算，扣 ";
    return { text: head + -t.amount + " 元，餘額 " + money(t.balance_after) + " 元", ok: t.balance_after >= 0 };
  }
  if (t.type === "ALIGHT" && t.auto) return { text: who + " 未刷卡下車，終點自動結算，餘額不足，車資待結算", ok: false };
  if (t.type === "ALIGHT") return { text: who + " 在 " + t.stop_id + " 站下車，餘額不足，車資待結算", ok: false };
  if (t.type === "TOPUP") return { text: who + " 儲值 " + t.amount + " 元，餘額 " + money(t.balance_after) + " 元", ok: true };
  return { text: who + " " + t.type, ok: true };
}

function renderPassengers(list, changedPid) {
  $("pax").replaceChildren(...list.map((p) => {
    const li = el("li");
    const b = el("button", null, "card");
    b.type = "button";
    b.setAttribute("aria-pressed", String(p.id === selectedPid));
    b.title = "選擇 " + p.id + " 進行儲值";
    const top = el("span", null, "top");
    top.append(el("span", p.id, "pid"), el("span", (TYPE_LABEL[p.type] || p.type) + "票", "kind"));
    const bal = el("span", money(p.balance), "bal" + (p.balance < 0 ? " neg" : ""));
    bal.append(el("small", "元"));
    const st = stateText(p);
    b.append(top, el("span", "卡號 " + p.uid_masked, "uid"), bal, el("span", st.text, "state " + st.cls));
    b.addEventListener("click", () => selectPassenger(p.id));
    if (p.id === changedPid) flash(b);
    li.append(b);
    return li;
  }));

  const sel = $("tp-pid");
  const cur = sel.value;
  sel.replaceChildren(...list.map((p) => {
    const o = el("option", p.id + "（餘額 " + money(p.balance) + "）");
    o.value = p.id;
    return o;
  }));
  if (cur) sel.value = cur;
}

function selectPassenger(pid) {
  selectedPid = pid;
  $("tp-pid").value = pid;
  document.querySelectorAll(".card").forEach((c) =>
    c.setAttribute("aria-pressed", String(c.querySelector(".pid").textContent === pid)));
  $("tp-amount").focus();
}

async function refresh() {
  if (!token) return;
  try {
    const h = authHeaders();
    const [s, p, t] = await Promise.all([
      getJson("/api/status"),
      getJson("/api/passengers", h),
      getJson("/api/transactions?limit=" + TX_LIMIT, h),
    ]);
    const pax = p.passengers, txs = t.transactions;
    const isNew = lastSeq !== null && s.last_sequence > lastSeq;

    const riders = {};
    pax.filter((x) => x.state === "ON_BUS").forEach((x) => (riders[x.boarding_stop] = riders[x.boarding_stop] || []).push(x.id));
    const onBus = pax.filter((x) => x.state === "ON_BUS").length;
    let sub = "車上 " + onBus + " 人";
    if (s.pending_count > 0) sub += "，" + s.pending_count + " 人待結算";
    if (s.is_terminal) sub += onBus ? "。乘客都下車後，按按鈕開始新的一趟" : "。按按鈕開始新的一趟";
    else sub += s.auto && s.auto.mode === "auto" ? "。自動行駛中，下一站 " + s.stops[s.current_stop_index + 1] : "。按按鈕前往下一站";
    renderRoute(s, sub, riders);
    renderLoad(onBus, s.capacity);
    lastStatus = s;
    renderAuto(s);
    renderEta(s);
    renderForecast(s);
    renderEnroll(s.enroll);
    const adv = $("advance");
    const autoOn = s.auto && s.auto.mode === "auto";
    if (!adv.dataset.busy) adv.textContent = s.is_terminal ? "終點清車"
      : (autoOn ? "立刻發車 → " : "前往下一站 ") + s.stops[s.current_stop_index + 1];
    adv.classList.toggle("terminal", s.is_terminal);

    const d = $("dropped");
    d.hidden = !(s.transactions_dropped > 0);
    if (!d.hidden) d.textContent = "已達保存上限，最舊的 " + s.transactions_dropped + " 筆已移除";

    renderPassengers(pax, isNew && txs[0] ? txs[0].passenger_id : null);
    renderTxTable($("tx"), txs, "還沒有交易。刷卡上車後會出現在這裡。");
    const ev = describe(txs);
    if (ev) {
      const evEl = $("event");
      evEl.textContent = ev.text;
      evEl.className = "event-text " + (ev.ok ? "ok" : "bad");
      if (isNew) flash(evEl);
    }
    lastSeq = s.last_sequence;
    if (statsDirty || statsSeq !== s.last_sequence) {
      // 和上面三個請求錯開，避免同時佔用太多 Pico 連線
      renderStats(await getJson("/api/stats", h));
      renderFix((await getJson("/api/corrections", h)).trips);
      statsSeq = s.last_sequence;
      statsDirty = false;
    }
    renderAlerts(await getJson("/api/alerts", h));
    setConn(true);
  } catch (e) {
    if (e.status === 401 || e.status === 403) { showLogin(ERROR_LABEL[e.code] || "請重新登入"); return; }
    setConn(false);
  }
}

// --- 自動行駛（自適應停站） ------------------------------------------------
let autoView = null;      // 最近一次的 auto 狀態
let autoDeadline = null;  // 依 remaining_ms 換算的瀏覽器時間，讓倒數每秒更新

function renderAuto(s) {
  const a = s.auto;
  ["auto-toggle", "auto-pause", "auto-info"].forEach((id) => ($(id).hidden = !a));
  if (!a) return;
  autoView = a;
  autoDeadline = a.remaining_ms === null ? null : Date.now() + a.remaining_ms;
  $("auto-toggle").textContent = a.mode === "auto" ? "自動行駛：開" : "自動行駛：關";
  $("auto-toggle").classList.toggle("on", a.mode === "auto");
  $("auto-pause").hidden = a.mode !== "auto";
  $("auto-pause").textContent = a.paused ? "繼續" : "暫停";
  tickAuto();
}

function tickAuto() {
  const a = autoView;
  if (!a) return;
  const info = $("auto-info");
  let text = "";
  if (a.phase === "manual") text = "手動模式：按按鈕推進一站";
  else if (a.phase === "paused") text = "自動行駛已暫停";
  else if (a.phase === "terminal") text = "已到終點：按按鈕或上方按鈕結束這一趟";
  else {
    const sec = Math.max(0, Math.ceil((autoDeadline - Date.now()) / 1000));
    text = sec + " 秒後自動發車";
    if (a.predict_extra_ms > 0) text += "（依預測多停 " + fmtSec(a.predict_extra_ms) + "）";
    if (a.extensions) text += "（有人上下車，已延長 " + a.extensions + " 次）";
  }
  info.textContent = text;
  info.className = "auto-info " + a.phase;
}
setInterval(tickAuto, 250);

async function postAuto(payload) {
  try {
    const r = await fetch("/api/auto", {
      method: "POST",
      headers: Object.assign({ "Content-Type": "application/json" }, authHeaders()),
      body: JSON.stringify(payload),
    });
    if (r.status === 401) { showLogin(ERROR_LABEL.UNAUTHORIZED); return; }
  } catch (e) { /* 下一輪更新會顯示實際狀態 */ }
  refresh();
}

$("auto-toggle").addEventListener("click", () =>
  postAuto({ mode: autoView && autoView.mode === "auto" ? "manual" : "auto" }));
$("auto-pause").addEventListener("click", () => postAuto({ paused: !(autoView && autoView.paused) }));

// 到站預估：依各站學到的平均停站時間推算，標在路線圖的站名下方
function fmtSec(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  return s < 60 ? s + " 秒" : Math.floor(s / 60) + " 分 " + (s % 60) + " 秒";
}

function renderEta(s) {
  const eta = s.auto && s.auto.eta_ms;
  const learned = s.auto && s.auto.learned_ms;
  document.querySelectorAll("#stops .stop").forEach((li, i) => {
    let tag = li.querySelector(".eta");
    const ms = eta ? eta[i] : null;
    if (ms === null || ms === undefined) { if (tag) tag.remove(); return; }
    if (!tag) { tag = el("span", null, "eta"); li.append(tag); }
    tag.textContent = "約 " + fmtSec(ms);
    tag.title = learned && learned[i] !== null ? "這一站平均停 " + fmtSec(learned[i]) + "（依實際停站時間學習）" : "尚未學習，使用預設停站時間";
  });
}

// 統計預測停站：依起訖點統計預測下一站上下車人數
// 0 或整數不顯示小數點（0.0 → 0、2.0 → 2），其餘保留一位小數
function fmtPeople(x) {
  const r = Math.round(x * 10) / 10;
  return (r % 1 === 0 ? String(r) : r.toFixed(1)) + " 人";
}

function renderForecast(s) {
  const box = $("forecast");
  const f = s.forecast_next;
  if (!f) { box.hidden = true; return; }
  box.hidden = false;
  let text = "下一站 " + s.stops[f.stop_index] + " 預測：下車約 " + fmtPeople(f.alight) + "、上車約 " + fmtPeople(f.board);
  if (f.runs === 0) text += "（還沒有跑完的班次，上車無法預測）";
  else if (f.prior) text += "（部分乘客的上車站還沒有資料，下車用平均估計）";
  else text += "（依累計 " + f.runs + " 趟統計）";
  box.textContent = text;
}

// --- 網頁推站（和實體按鈕同一套規則） -------------------------------------
$("advance").addEventListener("click", async () => {
  const s = lastStatus;
  if (!s) return;
  const btn = $("advance");
  if (s.is_terminal) {
    const msg = s.on_board_count > 0
      ? "車上還有 " + s.on_board_count + " 人沒有刷卡下車，結束這一趟會讓他們以終點 " + s.current_stop + " 站自動扣款。確定嗎？"
      : "結束這一趟，回到第一站開始新的一趟？";
    if (!confirm(msg)) return;
  }
  btn.dataset.busy = "1";
  btn.disabled = true;
  btn.textContent = "處理中…";
  $("advance-msg").textContent = "";
  try {
    const r = await fetch("/api/station/advance", {
      method: "POST",
      headers: Object.assign({ "Content-Type": "application/json" }, authHeaders()),
      body: JSON.stringify({ expect_index: s.current_stop_index, expect_run: s.run_id }),
    });
    if (r.status === 401) { showLogin(ERROR_LABEL.UNAUTHORIZED); return; }
    const data = await r.json();
    if (data.code === "STALE_STATE") $("advance-msg").textContent = "站點剛剛已經變動（可能有人按了實體按鈕），畫面已更新，請確認後再按。";
    else if (!data.ok) $("advance-msg").textContent = ERROR_LABEL[data.code] || ("推站失敗：" + data.code);
    else if (data.code === "NEW_RUN" && data.auto_alighted) $("advance-msg").textContent = data.auto_alighted + " 人終點自動結算，已開始第 " + data.run_id + " 趟。";
  } catch (e) {
    $("advance-msg").textContent = "網路中斷，請等畫面更新後確認站點再按。";
  } finally {
    delete btn.dataset.busy;
    btn.disabled = false;
    await refresh();
  }
});

// --- 擁擠度與營運統計 -----------------------------------------------------
function renderLoad(onBus, capacity) {
  const box = $("load");
  box.hidden = !(capacity > 0);
  if (box.hidden) return;
  const pct = Math.min(100, Math.round(onBus / capacity * 100));
  const level = onBus >= capacity ? "full" : pct >= 60 ? "mid" : "ok";
  box.className = "load " + level;
  $("load-fill").style.width = pct + "%";
  $("load-text").textContent = onBus + " / " + capacity + " 人（" + pct + "%）" + (level === "full" ? "　已滿載" : "");
  $("load-bar").setAttribute("aria-label", "載客 " + onBus + " / " + capacity);
}

const sum = (a) => a.reduce((x, y) => x + y, 0);

function renderStats(d) {
  const n = d.stops.length;
  let trips = 0, autoTrips = 0, max = 0, top = null;
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      const c = d.od[i][j] + d.od_auto[i][j];
      trips += c;
      autoTrips += d.od_auto[i][j];
      if (c > max) { max = c; top = d.stops[i] + " → " + d.stops[j]; }
    }
  }

  // 重點數字
  const kpis = [
    ["搭乘人次", trips, "次"],
    ["車資收入", money(d.revenue), "元"],
    ["平均車資", trips ? Math.round(d.revenue / trips) : "—", trips ? "元" : ""],
    ["最熱門區間", top || "—", top ? "（" + max + " 次）" : ""],
    ["終點自動結算", trips ? Math.round(autoTrips / trips * 100) + "%" : "—", trips ? "（" + autoTrips + " 次）" : ""],
    ["完成趟數", d.runs, "趟"],
    ["尖峰載客", d.peak_load, d.capacity > 0 ? "/ " + d.capacity + " 人" : "人"],
  ];
  $("kpis").replaceChildren(...kpis.map(([label, value, unit]) => {
    const li = el("li");
    const v = el("span", value, "v");
    if (unit) v.append(el("small", unit));
    li.append(el("span", label, "k"), v);
    return li;
  }));

  // 起訖點矩陣：單向路線只有「下車站在上車站之後」的格子有意義
  const head = el("tr");
  head.append(el("th", "上＼下", "corner"));
  d.stops.forEach((s) => head.append(el("th", s)));
  const rows = [head];
  for (let i = 0; i < n; i++) {
    const tr = el("tr");
    tr.append(el("th", d.stops[i]));
    for (let j = 0; j < n; j++) {
      if (j <= i) { tr.append(el("td", "", "na")); continue; }
      const self = d.od[i][j], auto = d.od_auto[i][j], c = self + auto;
      const td = el("td", c || "", c ? "hit" : "zero");
      if (c) {
        const r = c / max;
        td.style.background = "rgba(13, 110, 95, " + (0.12 + 0.78 * r).toFixed(2) + ")";
        if (r > 0.5) td.classList.add("dark");
        if (auto) td.append(el("small", "自動 " + auto));
      }
      td.title = d.stops[i] + " → " + d.stops[j] + "：" + c + " 次" + (auto ? "（其中自動結算 " + auto + "）" : "");
      tr.append(td);
    }
    rows.push(tr);
  }
  $("od").replaceChildren(...rows);

  // 各站上下車
  const peak = Math.max(1, ...d.board, ...d.alight);
  $("stop-bars").replaceChildren(...d.stops.map((s, i) => {
    const row = el("div", null, "sb-row");
    const bars = el("div", null, "sb-bars");
    [["board", d.board[i]], ["alight", d.alight[i]]].forEach(([cls, v]) => {
      const line = el("div", null, "sb-line");
      const bar = el("i", null, cls);
      bar.style.width = (v / peak * 100) + "%";
      line.append(bar, el("span", v));
      bars.append(line);
    });
    row.append(el("span", s, "sb-name"), bars);
    return row;
  }));

  // 最近班次：進行中的一趟在最上面
  const runHead = el("tr");
  ["趟次", "上車", "刷卡下車", "終點自動", "收入"].forEach((t) => runHead.append(el("th", t)));
  const runRows = [runHead];
  const runs = [Object.assign({ live: true }, d.cur_run)].concat(d.recent_runs.slice().reverse());
  runs.forEach((r) => {
    const tr = el("tr", null, r.live ? "live" : "");
    tr.append(el("td", "第 " + r.run_id + " 趟" + (r.live ? "（進行中）" : "")),
      el("td", r.board, "num"), el("td", r.alight, "num"),
      el("td", r.auto, "num" + (r.auto ? " auto" : "")), el("td", money(r.revenue) + " 元", "num"));
    runRows.push(tr);
  });
  $("runs").replaceChildren(...runRows);

}

// --- 異常與提醒 ------------------------------------------------------------
const COUNT_LABEL = [
  ["UNKNOWN_CARD", "未登錄卡"], ["LOW_BALANCE", "餘額不足被拒"], ["ALREADY_BOARDED", "重複刷卡"],
  ["INVALID_UID", "讀卡錯誤"], ["SAVE_FAILED", "存檔失敗"],
];
let lastAlertId = null;

function ago(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 5) return "剛剛";
  if (s < 60) return s + " 秒前";
  if (s < 3600) return Math.floor(s / 60) + " 分鐘前";
  return Math.floor(s / 3600) + " 小時前";
}

function alertText(a) {
  const at = a.stop ? "在 " + a.stop + " 站" : "";
  switch (a.kind) {
    case "UNKNOWN_CARD": return "未登錄的卡片 ****" + a.uid_last4 + " " + at + "感應" +
      ({ NO_FURTHER_STOPS: "（終點站不能上車，沒有自動開戶）", PASSENGER_LIMIT: "（帳戶數已達上限，沒有自動開戶）" }[a.reason] || "");
    case "UNKNOWN_REPEAT": return "未登錄的卡片 ****" + a.uid_last4 + " 連續感應 " + a.count + " 次，可能是未註冊的卡或有人誤刷";
    case "READ_UNSTABLE": return "讀卡連續失敗 " + a.count + " 次，請檢查卡片位置或讀卡機";
    case "BLOCKED_LOW_BALANCE": return a.passenger_id + " 餘額 " + money(a.balance) + " 元，" + at + "被拒絕上車，至少需儲值 " + Math.max(1, -a.balance) + " 元";
    case "NEGATIVE_BALANCE": return a.passenger_id + " " + at + "下車扣 " + a.fare + " 元，餘額變成 " + money(a.balance) + " 元";
    case "REPEAT_TAP": return a.passenger_id + " " + at + "重複刷卡（已在車上，未扣款）";
    case "AUTO_ALIGHT": return a.passenger_id + " 沒有刷卡下車，終點自動結算 " + a.fare + " 元，餘額 " + money(a.balance) + " 元";
    case "AUTO_ENROLLED": return "新卡 ****" + a.uid_last4 + " 第一次搭乘，自動開戶為 " + a.passenger_id + "（" + (TYPE_LABEL[a.passenger_type] || a.passenger_type) + "票，餘額 " + money(a.balance) + " 元）並" + at + "上車" + (a.last4_conflict ? "。注意：末 4 碼和其他卡相同，乘客頁無法查詢" : "");
    case "ENROLLED": return "新卡 ****" + a.uid_last4 + " 已註冊為 " + a.passenger_id + "（" + (TYPE_LABEL[a.passenger_type] || a.passenger_type) + "票，餘額 " + a.balance + " 元）" + (a.last4_conflict ? "。注意：卡號末 4 碼和其他卡相同，乘客頁無法查詢" : "");
    case "REFUNDED": return a.passenger_id + " 更正為在 " + a.stop + " 站下車，車資 " + a.old_fare + " → " + a.fare + " 元，退回 " + a.refund + " 元，餘額 " + money(a.balance) + " 元";
    case "ENROLL_DUPLICATE": return "卡片 ****" + a.uid_last4 + " 已經是 " + a.passenger_id + "，不用重複註冊";
    case "SAVE_FAILED": return "存檔失敗，交易未完成" + (a.error ? "（" + a.error + "）" : "");
    default: return a.kind + (a.passenger_id ? " " + a.passenger_id : "");
  }
}

function renderAlerts(d) {
  $("alert-counts").replaceChildren(...COUNT_LABEL.map(([code, label]) => {
    const n = d.counts[code] || 0;
    const li = el("li", label + " ", n ? "on" : "");
    li.append(el("b", n));
    return li;
  }));
  if (!d.alerts.length) {
    $("alerts").replaceChildren(el("li", "目前沒有異常。", "empty"));
  } else {
    $("alerts").replaceChildren(...d.alerts.map((a) => {
      const li = el("li", null, "lv-" + a.level);
      li.append(el("span", { info: "提醒", warn: "注意", error: "錯誤" }[a.level] || a.level, "lv"),
        el("span", alertText(a), "msg"), el("span", ago(a.age_ms), "age"));
      if (a.kind === "BLOCKED_LOW_BALANCE" || a.kind === "NEGATIVE_BALANCE") {
        const b = el("button", "去儲值", "ghost-btn");
        b.type = "button";
        b.addEventListener("click", () => {
          selectPassenger(a.passenger_id);
          $("tp-amount").value = Math.max(50, Math.ceil(-a.balance / 50) * 50);
          $("tp-amount").scrollIntoView({ block: "center" });
        });
        li.append(b);
      }
      if (a.kind === "AUTO_ALIGHT") {
        const b = el("button", "更正下車站", "ghost-btn");
        b.type = "button";
        b.addEventListener("click", () => $("h-fix").scrollIntoView({ behavior: "smooth", block: "start" }));
        li.append(b);
      }
      const lu = lastStatus && lastStatus.enroll && lastStatus.enroll.last_unknown_last4;
      if ((a.kind === "UNKNOWN_CARD" || a.kind === "UNKNOWN_REPEAT") && lu && lu === a.uid_last4 && a.id === firstUnknownId(d.alerts)) {
        const b = el("button", "註冊這張卡", "ghost-btn");
        b.type = "button";
        b.addEventListener("click", () => enrollLastUnknown());
        li.append(b);
      }
      if (lastAlertId !== null && a.id > lastAlertId) flash(li);
      return li;
    }));
  }
  lastAlertId = d.alerts.length ? d.alerts[0].id : lastAlertId;
}

function firstUnknownId(list) {
  const u = list.find((x) => x.kind === "UNKNOWN_CARD" || x.kind === "UNKNOWN_REPEAT");
  return u ? u.id : null;
}

// --- 漏刷卡更正 -------------------------------------------------------------
function renderFix(trips) {
  if (!trips.length) {
    $("fix").replaceChildren(el("li", "目前沒有終點自動結算的行程。", "empty"));
    return;
  }
  $("fix").replaceChildren(...trips.map((t) => {
    const li = el("li", null, t.corrected ? "done" : "");
    const head = el("div", null, "fix-head");
    head.append(el("b", t.passenger_id), el("span", (TYPE_LABEL[t.type] || t.type) + "票　第 " + t.run_id + " 趟"),
      el("span", t.boarding_stop + " → " + t.alighting_stop + "（終點自動結算 " + t.fare + " 元）"));
    li.append(head);
    if (t.corrected) {
      const stop = t.options.find((o) => o.stop_index === t.corrected_index);
      li.append(el("p", "已更正為在 " + (stop ? stop.stop : t.corrected_index) + " 站下車，退回 " + t.refund + " 元", "fix-done"));
      return li;
    }
    if (!t.options.length) {
      li.append(el("p", "上車站的下一站就是終點，不需要更正", "fix-done"));
      return li;
    }
    const row = el("div", null, "fix-row");
    const sel = el("select");
    sel.setAttribute("aria-label", t.passenger_id + " 實際下車站");
    t.options.forEach((o) => {
      const opt = el("option", "實際在 " + o.stop + " 站下車（" + o.fare + " 元，退 " + o.refund + " 元）");
      opt.value = o.stop_index;
      sel.append(opt);
    });
    const btn = el("button", "更正並退款", "primary");
    btn.type = "button";
    btn.addEventListener("click", () => correctTrip(t, Number(sel.value), btn));
    row.append(sel, btn);
    li.append(row);
    return li;
  }));
}

async function correctTrip(t, stopIndex, btn) {
  const o = t.options.find((x) => x.stop_index === stopIndex);
  if (!confirm(t.passenger_id + " 更正為在 " + o.stop + " 站下車，退回 " + o.refund + " 元？每一趟只能更正一次。")) return;
  btn.disabled = true;
  const m = $("fix-msg");
  try {
    const r = await fetch("/api/corrections", {
      method: "POST",
      headers: Object.assign({ "Content-Type": "application/json" }, authHeaders()),
      body: JSON.stringify({ trip_id: t.trip_id, stop_index: stopIndex }),
    });
    if (r.status === 401) { showLogin(ERROR_LABEL.UNAUTHORIZED); return; }
    const d = await r.json();
    m.textContent = d.ok ? d.passenger_id + " 已退回 " + d.refund + " 元，餘額 " + money(d.balance) + " 元"
      : (ERROR_LABEL[d.code] || ("更正失敗：" + d.code));
    m.className = d.ok ? "ok" : "bad";
  } catch (e) {
    m.textContent = "網路中斷，請等畫面更新後確認是否已退款（同一趟不會重複退）。";
    m.className = "bad";
  }
  statsDirty = true;
  refresh();
}

// --- 註冊新卡 ---------------------------------------------------------------
let enrollView = null;
let enrollDeadline = null;
let enrollFast = null;

function enrollParams() {
  return { type: $("en-type").value, balance: Number($("en-balance").value) };
}

function showEnrollMsg(text, ok) {
  const m = $("en-msg");
  m.textContent = text;
  m.className = ok ? "ok" : "bad";
}

function enrollResultText(r) {
  if (r.ok) return "已註冊為 " + r.passenger_id + "（卡號 ****" + r.uid_last4 + "，餘額 " + r.balance + " 元）。" +
    (r.last4_conflict ? "注意：末 4 碼和其他卡相同，乘客頁無法用末 4 碼查詢。" : "現在就可以刷卡上車。");
  if (r.code === "ENROLL_DUPLICATE") return "這張卡已經是 " + r.passenger_id + "，沒有重複註冊。";
  return ERROR_LABEL[r.code] || ("註冊失敗：" + r.code);
}

let lastEnrollShown = null;
function renderEnroll(v) {
  const panel = $("enroll").parentElement;
  panel.hidden = $("h-enroll").hidden = !v;
  if (!v) return;
  enrollView = v;
  enrollDeadline = v.active ? Date.now() + v.remaining_ms : null;
  $("en-cancel").hidden = !v.active;
  $("en-btn").disabled = v.active;
  if (v.active) tickEnroll();
  else $("en-btn").textContent = "開始註冊，請在 30 秒內感應新卡";
  const r = v.last_result;
  const key = r ? JSON.stringify(r) : null;
  if (r && key !== lastEnrollShown) { showEnrollMsg(enrollResultText(r), r.ok); lastEnrollShown = key; }
  // 註冊中每秒更新一次，感應後馬上看到結果
  if (v.active && !enrollFast) enrollFast = setInterval(refresh, 1000);
  if (!v.active && enrollFast) { clearInterval(enrollFast); enrollFast = null; }
}

function tickEnroll() {
  if (!enrollView || !enrollView.active) return;
  const sec = Math.max(0, Math.ceil((enrollDeadline - Date.now()) / 1000));
  $("en-btn").textContent = "請把新卡放到讀卡機上…（" + sec + " 秒）";
}
setInterval(tickEnroll, 250);

async function postEnroll(path, payload) {
  const r = await fetch(path, {
    method: "POST",
    headers: Object.assign({ "Content-Type": "application/json" }, authHeaders()),
    body: JSON.stringify(payload || {}),
  });
  if (r.status === 401) { showLogin(ERROR_LABEL.UNAUTHORIZED); return null; }
  return r.json();
}

$("enroll").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  showEnrollMsg("", true);
  try {
    const data = await postEnroll("/api/enroll", enrollParams());
    if (data && !data.ok) showEnrollMsg(ERROR_LABEL[data.code] || data.code, false);
  } catch (e) { showEnrollMsg("網路中斷，請再試一次。", false); }
  refresh();
});

$("en-cancel").addEventListener("click", async () => {
  try { await postEnroll("/api/enroll/cancel"); } catch (e) { /* 逾時也會自動結束 */ }
  showEnrollMsg("已取消註冊。", true);
  refresh();
});

async function enrollLastUnknown() {
  const p = enrollParams();
  const typeLabel = TYPE_LABEL[p.type] || p.type;
  if (!confirm("把剛剛刷過的陌生卡註冊為「" + typeLabel + "票」、初始餘額 " + p.balance + " 元？（票種與餘額可在「註冊新卡」欄位修改）")) return;
  try {
    const data = await postEnroll("/api/enroll", Object.assign({ use_last_unknown: true }, p));
    if (data) showEnrollMsg(enrollResultText(data), data.ok);
  } catch (e) { showEnrollMsg("網路中斷，請再試一次。", false); }
  refresh();
}

$("alerts-clear").addEventListener("click", async () => {
  try {
    const r = await fetch("/api/alerts/clear", { method: "POST", headers: authHeaders() });
    if (r.status === 401) { showLogin(ERROR_LABEL.UNAUTHORIZED); return; }
  } catch (e) { /* 下一輪更新會再試 */ }
  refresh();
});

$("stats-reset").addEventListener("click", async () => {
  if (!confirm("確定要把營運統計歸零嗎？乘客餘額和交易紀錄不受影響。")) return;
  try {
    const r = await fetch("/api/stats/reset", { method: "POST", headers: authHeaders() });
    if (r.status === 401) { showLogin(ERROR_LABEL.UNAUTHORIZED); return; }
    const data = await r.json();
    if (!data.ok) alert(ERROR_LABEL[data.code] || ("歸零失敗：" + data.code));
  } catch (e) {
    alert("網路中斷，請再試一次。");
  }
  statsDirty = true;
  refresh();
});

// --- 模擬儲值 -----------------------------------------------------------
// request_id 依「帳戶 + 金額」產生並保留到收到伺服器明確回應為止；
// 網路中斷後再按一次會重送同一個 request_id，裝置端只會儲值一次（T11）。
let pendingRequest = null;

function newRequestId() {
  return "web-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 8);
}

function showMsg(text, ok) {
  const m = $("tp-msg");
  m.textContent = text;
  m.className = ok ? "ok" : "bad";
}

document.querySelectorAll(".quick button").forEach((b) =>
  b.addEventListener("click", () => { $("tp-amount").value = b.dataset.amt; }));

$("tp-pid").addEventListener("change", (e) => selectPassenger(e.target.value));

$("topup").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const pid = $("tp-pid").value;
  const amount = Number($("tp-amount").value);
  if (!Number.isInteger(amount) || amount <= 0) {
    showMsg("金額必須是正整數", false);
    return;
  }
  if (!pendingRequest || pendingRequest.pid !== pid || pendingRequest.amount !== amount) {
    pendingRequest = { pid, amount, id: newRequestId() };
  }
  const btn = $("tp-btn");
  btn.disabled = true;
  btn.textContent = "儲值中…";
  try {
    const r = await fetch("/api/topup", {
      method: "POST",
      headers: Object.assign({ "Content-Type": "application/json" }, authHeaders()),
      body: JSON.stringify({ passenger_id: pid, amount, request_id: pendingRequest.id }),
    });
    const data = await r.json();
    pendingRequest = null; // 伺服器已明確回應（成功或拒絕）
    if (r.status === 401) { showLogin(ERROR_LABEL.UNAUTHORIZED); return; }
    if (data.ok) {
      let msg = pid + " 已儲值 " + amount + " 元，餘額 " + money(data.balance) + " 元";
      if (data.settled_transaction_id) msg += "，並補扣了待結算車資";
      if (data.duplicate) msg = pid + " 這筆儲值先前已完成，沒有重複儲值";
      showMsg(msg, true);
      $("tp-amount").value = "";
    } else {
      showMsg(ERROR_LABEL[data.code] || ("儲值失敗：" + data.code), false);
    }
  } catch (e) {
    showMsg("網路中斷，不確定是否已儲值。再按一次會用同一個請求重送，不會重複儲值。", false);
  } finally {
    btn.disabled = false;
    btn.textContent = "儲值";
    refresh();
  }
});


// 交易紀錄明細表（站務頁）：序號、動作、乘客、站點、金額、餘額
function renderTxTable(tbody, list, emptyText) {
  if (!list.length) {
    const td = el("td", emptyText, "empty"); td.colSpan = 6;
    const tr = el("tr"); tr.append(td); tbody.replaceChildren(tr); return;
  }
  const autoTrips = new Set(list.filter((t) => t.auto && t.type === "ALIGHT").map((t) => t.trip_id));
  tbody.replaceChildren(...list.map((t) => {
    const tr = el("tr");
    const stop = el("td", t.stop_id ? t.stop_id + " 站" : "");
    const auto = t.auto || (t.type === "FARE" && t.trip_id && autoTrips.has(t.trip_id));
    if (auto) {
      const tag = el("span", t.type === "FARE" ? "終點自動扣款" : "終點自動下車", "tag-auto");
      tag.title = "未刷卡下車，車輛到終點清車時以終點站計費";
      stop.append(" ", tag);
    }
    const amt = el("td", t.amount ? (t.amount > 0 ? "+" + t.amount : money(t.amount)) : "",
      "num" + (t.amount > 0 ? " plus" : t.amount < 0 ? " minus" : ""));
    tr.append(el("td", "#" + t.sequence, "seq"), el("td", TX_LABEL[t.type] || t.type, "type " + t.type),
      el("td", t.passenger_id || "", "pid"), stop, amt, el("td", money(t.balance_after), "num bal-after"));
    return tr;
  }));
}

// 分頁籤：每個分頁只顯示自己的區塊，網址 #ops / #pax / #stats 可直接開到該頁
const TABS = { ops: ["s-route", "s-event", "s-alerts"], pax: ["s-split"], stats: ["s-stats"] };
function showTab(t) {
  if (!TABS[t]) t = "ops";
  Object.keys(TABS).forEach((k) => TABS[k].forEach((id) => ($(id).hidden = k !== t)));
  document.querySelectorAll(".tab").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === t)));
}
document.querySelectorAll(".tab").forEach((b) =>
  b.addEventListener("click", () => {
    showTab(b.dataset.tab);
    history.replaceState(null, "", "#" + b.dataset.tab);
  })
);
showTab(location.hash.slice(1));

if (token) startConsole(); else showLogin("");
