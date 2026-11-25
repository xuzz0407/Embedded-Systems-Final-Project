// Dashboard 前端：每 3 秒輪詢狀態，提供模擬儲值。
// 不依賴任何外部套件或 CDN。
"use strict";

const POLL_MS = 3000;
const TX_LIMIT = 20;

const TYPE_LABEL = { regular: "一般", student: "學生" };
const STATE_LABEL = { IDLE: "未搭車", ON_BUS: "車上", PENDING: "待結算" };
const TX_LABEL = { BOARD: "上車", ALIGHT: "下車", FARE: "車資", TOPUP: "儲值" };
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

const $ = (id) => document.getElementById(id);

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined && text !== null) e.textContent = String(text);
  if (cls) e.className = cls;
  return e;
}

async function getJson(path) {
  const r = await fetch(path, { cache: "no-store" });
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
}

function setConn(ok) {
  const c = $("conn");
  c.textContent = ok ? "已連線" : "連線中斷";
  c.className = "badge " + (ok ? "ok" : "bad");
}

function renderStatus(s) {
  const ol = $("stops");
  ol.replaceChildren(...s.stops.map((name, i) =>
    el("li", name, i === s.current_stop_index ? "current" : "")));
  $("route").textContent = s.route_id;
  $("run").textContent = s.run_id;
  $("onboard").textContent = s.on_board_count;
  $("pending").textContent = s.pending_count;
  const d = $("dropped");
  if (s.transactions_dropped > 0) {
    d.hidden = false;
    d.textContent = "交易紀錄已達保存上限，已移除最舊的 " + s.transactions_dropped + " 筆。";
  } else {
    d.hidden = true;
  }
}

function renderPassengers(list) {
  $("pax").replaceChildren(...list.map((p) => {
    const tr = el("tr");
    tr.append(el("td", p.id), el("td", p.uid_masked), el("td", TYPE_LABEL[p.type] || p.type),
      el("td", p.balance, "num"));
    let st = STATE_LABEL[p.state] || p.state;
    if (p.state === "ON_BUS" && p.boarding_stop) st += "（" + p.boarding_stop + " 上車）";
    if (p.state === "PENDING") st += "（欠 " + p.pending_fare + " 元）";
    tr.append(el("td", st, "state-" + p.state));
    return tr;
  }));
  // 儲值選單：保留目前選擇
  const sel = $("tp-pid");
  const cur = sel.value;
  sel.replaceChildren(...list.map((p) => {
    const o = el("option", p.id + "（餘額 " + p.balance + "）");
    o.value = p.id;
    return o;
  }));
  if (cur) sel.value = cur;
}

function renderTransactions(list) {
  $("tx").replaceChildren(...list.map((t) => {
    const tr = el("tr");
    const amtCls = "num" + (t.amount > 0 ? " pos" : t.amount < 0 ? " neg" : "");
    tr.append(el("td", t.sequence, "num"), el("td", TX_LABEL[t.type] || t.type),
      el("td", t.passenger_id), el("td", t.stop_id || "—"),
      el("td", t.amount > 0 ? "+" + t.amount : t.amount, amtCls), el("td", t.balance_after, "num"));
    return tr;
  }));
}

async function refresh() {
  try {
    const [s, p, t] = await Promise.all([
      getJson("/api/status"),
      getJson("/api/passengers"),
      getJson("/api/transactions?limit=" + TX_LIMIT),
    ]);
    renderStatus(s);
    renderPassengers(p.passengers);
    renderTransactions(t.transactions);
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
  try {
    const r = await fetch("/api/topup", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Admin-Token": token },
      body: JSON.stringify({ passenger_id: pid, amount, request_id: pendingRequest.id }),
    });
    const data = await r.json();
    pendingRequest = null; // 伺服器已明確回應（成功或拒絕）
    if (data.ok) {
      let msg = pid + " 儲值 " + amount + " 元成功，餘額 " + data.balance + " 元";
      if (data.settled_transaction_id) msg += "（已自動補扣待結算車資）";
      if (data.duplicate) msg += "（重送請求，未重複儲值）";
      showMsg(msg, true);
      $("tp-amount").value = "";
    } else {
      showMsg(ERROR_LABEL[data.code] || ("儲值失敗：" + data.code), false);
    }
  } catch (e) {
    showMsg("網路錯誤，結果未知。再按一次會以同一個請求編號重送，不會重複儲值。", false);
  } finally {
    btn.disabled = false;
    refresh();
  }
});

refresh();
setInterval(refresh, POLL_MS);
