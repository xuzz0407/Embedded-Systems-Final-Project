// Dashboard 前端：每 3 秒輪詢狀態，提供模擬儲值。
// 不依賴任何外部套件或 CDN（Pico 熱點環境可能沒有網路）。
"use strict";

const POLL_MS = 3000;
const TX_LIMIT = 20;

const TYPE_LABEL = { regular: "一般", student: "學生" };
const TX_LABEL = { BOARD: "上車", ALIGHT: "下車", FARE: "扣款", TOPUP: "儲值" };
const ERROR_LABEL = {
  UNAUTHORIZED: "管理密碼錯誤",
  ADMIN_TOKEN_NOT_SET: "裝置未設定管理密碼，儲值功能停用",
  INVALID_AMOUNT: "金額必須是正整數且不超過上限",
  UNKNOWN_PASSENGER: "找不到這個帳戶",
  BALANCE_LIMIT: "超過帳戶餘額上限",
  REQUEST_ID_CONFLICT: "請求編號衝突，請重新送出",
  INVALID_JSON: "請求格式錯誤",
  SAVE_FAILED: "裝置儲存失敗，餘額未變更",
};
const BUS_SVG =
  '<svg class="bus" viewBox="0 0 40 28" aria-hidden="true">' +
  '<rect x="1" y="1" width="38" height="21" rx="4" fill="var(--bus)" stroke="var(--ink)" stroke-width="2"/>' +
  '<rect x="5" y="5" width="8" height="7" rx="1" fill="var(--ink)" opacity=".75"/>' +
  '<rect x="16" y="5" width="8" height="7" rx="1" fill="var(--ink)" opacity=".75"/>' +
  '<rect x="27" y="5" width="8" height="7" rx="1" fill="var(--ink)" opacity=".75"/>' +
  '<circle cx="10" cy="23" r="4" fill="var(--ink)"/><circle cx="30" cy="23" r="4" fill="var(--ink)"/></svg>';

const $ = (id) => document.getElementById(id);
let lastSeq = null;
let selectedPid = null;

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined && text !== null) e.textContent = String(text);
  if (cls) e.className = cls;
  return e;
}

function money(n) {
  return n < 0 ? "−" + -n : String(n);
}

async function getJson(path) {
  const r = await fetch(path, { cache: "no-store" });
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
}

function setConn(ok) {
  const c = $("conn");
  c.textContent = ok ? "已連線" : "連線中斷，重試中";
  c.className = "conn " + (ok ? "ok" : "bad");
}

function flash(node) {
  node.classList.remove("flash");
  void node.offsetWidth; // 重新觸發動畫
  node.classList.add("flash");
}

// --- 路線圖 ------------------------------------------------------------
function renderRoute(s, pax) {
  $("route").textContent = s.route_id;
  $("run-label").textContent = "第 " + s.run_id + " 趟";
  $("now-stop").textContent = s.current_stop;
  $("now-label").textContent = s.is_terminal ? "已到終點站" : "目前停靠";

  const onBus = pax.filter((p) => p.state === "ON_BUS");
  let sub = "車上 " + onBus.length + " 人";
  if (s.pending_count > 0) sub += "，" + s.pending_count + " 人待結算";
  if (s.is_terminal) {
    sub += onBus.length ? "。乘客都下車後，按按鈕開始新的一趟" : "。按按鈕開始新的一趟";
  } else {
    sub += "。按按鈕前往下一站";
  }
  $("route-sub").textContent = sub;

  $("stops").replaceChildren(...s.stops.map((name, i) => {
    const li = el("li", null, "stop" + (i < s.current_stop_index ? " passed" : "") +
      (i === s.current_stop_index ? " here" : ""));
    li.innerHTML = BUS_SVG;
    li.append(el("span", null, "dot"), el("span", name, "name"));
    const riders = el("span", null, "riders");
    onBus.filter((p) => p.boarding_stop === name)
      .forEach((p) => riders.append(el("span", p.id, "rider")));
    li.append(riders);
    if (i === s.current_stop_index) li.setAttribute("aria-current", "location");
    return li;
  }));

  const d = $("dropped");
  d.hidden = !(s.transactions_dropped > 0);
  if (!d.hidden) d.textContent = "交易紀錄已達保存上限，最舊的 " + s.transactions_dropped + " 筆已移除。";
}

// --- 最新事件 ----------------------------------------------------------
function describe(txs) {
  const t = txs[0];
  if (!t) return null;
  const prev = txs[1];
  const who = t.passenger_id;
  if (t.type === "BOARD") return { text: who + " 在 " + t.stop_id + " 站上車，餘額 " + money(t.balance_after) + " 元", ok: true };
  if (t.type === "FARE") {
    const alighted = prev && prev.type === "ALIGHT" && prev.trip_id === t.trip_id;
    const head = alighted ? who + " 在 " + t.stop_id + " 站下車，扣 " : who + " 補扣先前車資 ";
    return { text: head + -t.amount + " 元，餘額 " + money(t.balance_after) + " 元", ok: t.balance_after >= 0 };
  }
  if (t.type === "ALIGHT") return { text: who + " 在 " + t.stop_id + " 站下車，餘額不足，車資待結算", ok: false };
  if (t.type === "TOPUP") return { text: who + " 儲值 " + t.amount + " 元，餘額 " + money(t.balance_after) + " 元", ok: true };
  return { text: who + " " + t.type, ok: true };
}

// --- 乘客卡 ------------------------------------------------------------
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
    let st = "未搭車", cls = "state";
    if (p.state === "ON_BUS") { st = "車上，" + p.boarding_stop + " 站上車"; cls += " on"; }
    if (p.state === "PENDING") { st = "待結算，欠 " + p.pending_fare + " 元"; cls += " owe"; }
    else if (p.balance < 0) { st += "，需儲值才能上車"; cls += " owe"; }
    b.append(top, el("span", "卡號 " + p.uid_masked, "uid"), bal, el("span", st, cls));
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

// --- 交易紀錄 ----------------------------------------------------------
function renderTransactions(list) {
  if (!list.length) {
    $("tx").replaceChildren(el("li", "還沒有交易。刷卡上車後會出現在這裡。", "empty"));
    return;
  }
  $("tx").replaceChildren(...list.map((t) => {
    const li = el("li");
    const who = el("span", t.passenger_id, "who");
    if (t.stop_id) who.append(el("span", "　" + t.stop_id + " 站"));
    const amt = el("span", t.amount ? (t.amount > 0 ? "+" + t.amount : money(t.amount)) : "—",
      "amt" + (t.amount > 0 ? " plus" : t.amount < 0 ? " minus" : ""));
    amt.append(el("small", "餘額 " + money(t.balance_after)));
    li.append(el("span", "#" + t.sequence, "seq"), el("span", TX_LABEL[t.type] || t.type, "type " + t.type), who, amt);
    return li;
  }));
}

async function refresh() {
  try {
    const [s, p, t] = await Promise.all([
      getJson("/api/status"),
      getJson("/api/passengers"),
      getJson("/api/transactions?limit=" + TX_LIMIT),
    ]);
    const txs = t.transactions;
    const isNew = lastSeq !== null && s.last_sequence > lastSeq;
    renderRoute(s, p.passengers);
    renderPassengers(p.passengers, isNew && txs[0] ? txs[0].passenger_id : null);
    renderTransactions(txs);
    const ev = describe(txs);
    const evEl = $("event");
    if (ev) {
      evEl.textContent = ev.text;
      evEl.className = "event-text " + (ev.ok ? "ok" : "bad");
      if (isNew) flash(evEl);
    }
    lastSeq = s.last_sequence;
    setConn(true);
  } catch (e) {
    setConn(false);
  }
}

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
  const token = $("tp-token").value;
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
      headers: { "Content-Type": "application/json", "X-Admin-Token": token },
      body: JSON.stringify({ passenger_id: pid, amount, request_id: pendingRequest.id }),
    });
    const data = await r.json();
    pendingRequest = null; // 伺服器已明確回應（成功或拒絕）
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

refresh();
setInterval(refresh, POLL_MS);
