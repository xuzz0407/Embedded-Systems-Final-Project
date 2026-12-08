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
};

let token = sessionStorage.getItem(TOKEN_KEY);
let lastSeq = null;
let selectedPid = null;
let timer = null;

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
    const head = alighted ? who + " 在 " + t.stop_id + " 站下車，扣 " : who + " 補扣先前車資 ";
    return { text: head + -t.amount + " 元，餘額 " + money(t.balance_after) + " 元", ok: t.balance_after >= 0 };
  }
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
    else sub += "。按按鈕前往下一站";
    renderRoute(s, sub, riders);

    const d = $("dropped");
    d.hidden = !(s.transactions_dropped > 0);
    if (!d.hidden) d.textContent = "交易紀錄已達保存上限，最舊的 " + s.transactions_dropped + " 筆已移除。";

    renderPassengers(pax, isNew && txs[0] ? txs[0].passenger_id : null);
    renderTxList($("tx"), txs, "還沒有交易。刷卡上車後會出現在這裡。", true);
    const ev = describe(txs);
    if (ev) {
      const evEl = $("event");
      evEl.textContent = ev.text;
      evEl.className = "event-text " + (ev.ok ? "ok" : "bad");
      if (isNew) flash(evEl);
    }
    lastSeq = s.last_sequence;
    setConn(true);
  } catch (e) {
    if (e.status === 401 || e.status === 403) { showLogin(ERROR_LABEL[e.code] || "請重新登入"); return; }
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

if (token) startConsole(); else showLogin("");
