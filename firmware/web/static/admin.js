// 管理頁：全部乘客、全部交易、儲值。所有管理 API 都需要 X-Admin-Token。
"use strict";

const TX_LIMIT = 20;
const TOKEN_KEY = "bus-admin-token";
const ERROR_LABEL = {
  UNAUTHORIZED: "Wrong admin password",
  ADMIN_TOKEN_NOT_SET: "No admin password set on the device (ADMIN_TOKEN in secrets.py); admin features are off",
  INVALID_AMOUNT: "Amount must be a positive whole number within the limit",
  UNKNOWN_PASSENGER: "Account not found",
  BALANCE_LIMIT: "Over the balance limit",
  REQUEST_ID_CONFLICT: "Request ID conflict, please send again",
  INVALID_JSON: "Invalid request",
  SAVE_FAILED: "Save failed on the device; balance not changed",
  INVALID_TYPE: "Invalid ticket type",
  ENROLL_DUPLICATE: "This card is already registered",
  PASSENGER_LIMIT: "Account limit reached",
  NO_RECENT_UNKNOWN: "No unknown card tapped in the last 60 s; use tap-to-register instead",
  ENROLL_NOT_AVAILABLE: "Registration is not available on this device",
  TRIP_NOT_FOUND: "Trip not found (it may be past the history limit)",
  ALREADY_CORRECTED: "This trip was already corrected",
  INVALID_STOP: "Invalid stop",
  NO_REFUND: "No refund for this stop",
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
    showLogin(e.code ? (ERROR_LABEL[e.code] || e.code) : "Cannot reach the device. Make sure you are on the same network as the Pico.");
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
  if (t.type === "BOARD") return { text: who + " boarded at " + t.stop_id + ", balance NT$" + money(t.balance_after), ok: true };
  if (t.type === "FARE") {
    const alighted = prev && prev.type === "ALIGHT" && prev.trip_id === t.trip_id;
    let head = alighted ? who + " got off at " + t.stop_id + ", charged NT$" : who + " paid an earlier fare, NT$";
    if (t.auto || (alighted && prev.auto)) head = who + " did not tap out, charged at the terminal, NT$";
    return { text: head + -t.amount + ", balance NT$" + money(t.balance_after), ok: t.balance_after >= 0 };
  }
  if (t.type === "ALIGHT" && t.auto) return { text: who + " did not tap out; charged at the terminal, but the fare is unpaid", ok: false };
  if (t.type === "ALIGHT") return { text: who + " got off at " + t.stop_id + "; fare unpaid (low balance)", ok: false };
  if (t.type === "TOPUP") return { text: who + " topped up NT$" + t.amount + ", balance NT$" + money(t.balance_after), ok: true };
  return { text: who + " " + t.type, ok: true };
}

function renderPassengers(list, changedPid) {
  $("pax").replaceChildren(...list.map((p) => {
    const li = el("li");
    const b = el("button", null, "card");
    b.type = "button";
    b.setAttribute("aria-pressed", String(p.id === selectedPid));
    b.title = "Select " + p.id + " to top up";
    const top = el("span", null, "top");
    top.append(el("span", p.id, "pid"), el("span", TYPE_LABEL[p.type] || p.type, "kind"));
    const bal = el("span", money(p.balance), "bal" + (p.balance < 0 ? " neg" : ""));
    bal.prepend(el("small", "NT$ "));
    const st = stateText(p);
    b.append(top, el("span", "Card " + p.uid_masked, "uid"), bal, el("span", st.text, "state " + st.cls));
    b.addEventListener("click", () => selectPassenger(p.id));
    if (p.id === changedPid) flash(b);
    li.append(b);
    return li;
  }));

  const sel = $("tp-pid");
  const cur = sel.value;
  sel.replaceChildren(...list.map((p) => {
    const o = el("option", p.id + " (balance NT$" + money(p.balance) + ")");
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
    let sub = onBus + " on board";
    if (s.pending_count > 0) sub += ", " + s.pending_count + " with unpaid fares";
    if (s.is_terminal) sub += onBus ? ". When everyone is off, press the button to start a new run" : ". Press the button to start a new run";
    else sub += s.auto && s.auto.mode === "auto" ? ". Autopilot on, next stop " + s.stops[s.current_stop_index + 1] : ". Press the button for the next stop";
    renderRoute(s, sub, riders);
    renderLoad(onBus, s.capacity);
    lastStatus = s;
    renderAuto(s);
    renderEta(s);
    renderForecast(s);
    renderEnroll(s.enroll);
    const adv = $("advance");
    const autoOn = s.auto && s.auto.mode === "auto";
    if (!adv.dataset.busy) adv.textContent = s.is_terminal ? "End run"
      : (autoOn ? "Depart now → " : "Next stop → ") + s.stops[s.current_stop_index + 1];
    adv.classList.toggle("terminal", s.is_terminal);

    renderPassengers(pax, isNew && txs[0] ? txs[0].passenger_id : null);
    renderTxTable($("tx"), txs, "No transactions yet. They appear here after the first tap.");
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
    if (e.status === 401 || e.status === 403) { showLogin(ERROR_LABEL[e.code] || "Please log in again"); return; }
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
  $("auto-toggle").textContent = a.mode === "auto" ? "Autopilot: on" : "Autopilot: off";
  $("auto-toggle").classList.toggle("on", a.mode === "auto");
  $("auto-pause").hidden = a.mode !== "auto";
  $("auto-pause").textContent = a.paused ? "Resume" : "Pause";
  tickAuto();
}

function tickAuto() {
  const a = autoView;
  if (!a) return;
  const info = $("auto-info");
  let text = "";
  if (a.phase === "manual") text = "Manual: press the button to move one stop";
  else if (a.phase === "paused") text = "Autopilot paused";
  else if (a.phase === "terminal") text = "At the terminal: press the button or End run to finish this run";
  else {
    const sec = Math.max(0, Math.ceil((autoDeadline - Date.now()) / 1000));
    text = "Departs in " + sec + " s";
    if (a.predict_extra_ms > 0) text += " (+" + fmtSec(a.predict_extra_ms) + " from forecast)";
    if (a.extensions) text += " (extended " + a.extensions + (a.extensions === 1 ? " time by taps)" : " times by taps)");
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
  return s < 60 ? s + " s" : Math.floor(s / 60) + " min " + (s % 60) + " s";
}

function renderEta(s) {
  const eta = s.auto && s.auto.eta_ms;
  const learned = s.auto && s.auto.learned_ms;
  document.querySelectorAll("#stops .stop").forEach((li, i) => {
    let tag = li.querySelector(".eta");
    const ms = eta ? eta[i] : null;
    if (ms === null || ms === undefined) { if (tag) tag.remove(); return; }
    if (!tag) { tag = el("span", null, "eta"); li.append(tag); }
    tag.textContent = "~" + fmtSec(ms);
    tag.title = learned && learned[i] !== null ? "Average dwell here: " + fmtSec(learned[i]) + " (learned from real dwell times)" : "Not learned yet, using the default dwell time";
  });
}

// 統計預測停站：依起訖點統計預測下一站上下車人數
// 0 或整數不顯示小數點（0.0 → 0、2.0 → 2），其餘保留一位小數
function fmtPeople(x) {
  const r = Math.round(x * 10) / 10;
  return r % 1 === 0 ? String(r) : r.toFixed(1);
}

function renderForecast(s) {
  const box = $("forecast");
  const f = s.forecast_next;
  if (!f) { box.hidden = true; return; }
  box.hidden = false;
  let text = "Forecast for " + s.stops[f.stop_index] + ": about " + fmtPeople(f.alight) + " off, " + fmtPeople(f.board) + " on";
  if (f.runs === 0) text += " (no finished runs yet, boardings cannot be predicted)";
  else if (f.prior) text += " (some boarding stops have no data yet; alightings use the average)";
  else text += " (based on " + f.runs + (f.runs === 1 ? " run)" : " runs)");
  box.textContent = text;
}

// --- 網頁推站（和實體按鈕同一套規則） -------------------------------------
$("advance").addEventListener("click", async () => {
  const s = lastStatus;
  if (!s) return;
  const btn = $("advance");
  if (s.is_terminal) {
    const msg = s.on_board_count > 0
      ? s.on_board_count + " rider(s) have not tapped out. Ending this run charges them to terminal " + s.current_stop + ". Continue?"
      : "End this run and start a new one from the first stop?";
    if (!confirm(msg)) return;
  }
  btn.dataset.busy = "1";
  btn.disabled = true;
  btn.textContent = "Working…";
  $("advance-msg").textContent = "";
  try {
    const r = await fetch("/api/station/advance", {
      method: "POST",
      headers: Object.assign({ "Content-Type": "application/json" }, authHeaders()),
      body: JSON.stringify({ expect_index: s.current_stop_index, expect_run: s.run_id }),
    });
    if (r.status === 401) { showLogin(ERROR_LABEL.UNAUTHORIZED); return; }
    const data = await r.json();
    if (data.code === "STALE_STATE") $("advance-msg").textContent = "The stop just changed (maybe someone pressed the button). The page is updated; check it and try again.";
    else if (!data.ok) $("advance-msg").textContent = ERROR_LABEL[data.code] || ("Could not move: " + data.code);
    else if (data.code === "NEW_RUN" && data.auto_alighted) $("advance-msg").textContent = data.auto_alighted + " rider(s) charged at the terminal. Run " + data.run_id + " started.";
  } catch (e) {
    $("advance-msg").textContent = "Network error. Wait for the page to update and check the stop before trying again.";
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
  $("load-text").textContent = onBus + " / " + capacity + " (" + pct + "%)" + (level === "full" ? "  Full" : "");
  $("load-bar").setAttribute("aria-label", "Load " + onBus + " / " + capacity);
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
    ["Trips", trips, ""],
    ["Fare revenue", money(d.revenue), " NT$"],
    ["Busiest pair", top || "—", top ? " (" + max + ")" : ""],
    ["Auto-charged", trips ? Math.round(autoTrips / trips * 100) + "%" : "—", trips ? " (" + autoTrips + ")" : ""],
    ["Runs completed", d.runs, ""],
    ["Peak load", d.peak_load, d.capacity > 0 ? " / " + d.capacity : ""],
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
  head.append(el("th", "", "corner"));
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
      }
      td.title = d.stops[i] + " → " + d.stops[j] + ": " + c + (auto ? " (" + auto + " auto-charged)" : "");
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
      bar.hidden = !v;  // 0 不畫長條，只留數字
      line.append(bar, el("span", v));
      bars.append(line);
    });
    row.append(el("span", s, "sb-name"), bars);
    return row;
  }));

  // 最近班次：進行中的一趟在最上面
  const runHead = el("tr");
  ["Run", "Board", "Tap-out", "Auto", "Revenue"].forEach((t) => runHead.append(el("th", t)));
  const runRows = [runHead];
  const runs = [Object.assign({ live: true }, d.cur_run)].concat(d.recent_runs.slice().reverse());
  runs.forEach((r) => {
    const idle = !r.live && !r.board && !r.alight && !r.auto;  // 空車趟
    const tr = el("tr", null, r.live ? "live" : idle ? "idle" : "");
    tr.append(el("td", "Run " + r.run_id + (r.live ? " (now)" : "")),
      el("td", r.board, "num"), el("td", r.alight, "num"),
      el("td", r.auto, "num" + (r.auto ? " auto" : "")), el("td", "NT$" + money(r.revenue), "num"));
    runRows.push(tr);
  });
  $("runs").replaceChildren(...runRows);

}

// --- 異常與提醒 ------------------------------------------------------------
const COUNT_LABEL = [
  ["UNKNOWN_CARD", "Unknown card"], ["LOW_BALANCE", "Refused: low balance"], ["ALREADY_BOARDED", "Double tap"],
  ["INVALID_UID", "Read error"], ["SAVE_FAILED", "Save failed"],
];
let lastAlertId = null;

function ago(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 5) return "just now";
  if (s < 60) return s + " s ago";
  if (s < 3600) return Math.floor(s / 60) + " min ago";
  return Math.floor(s / 3600) + " h ago";
}

function alertText(a) {
  const at = a.stop ? " at " + a.stop : "";
  switch (a.kind) {
    case "UNKNOWN_CARD": return "Unknown card ****" + a.uid_last4 + " tapped" + at +
      ({ NO_FURTHER_STOPS: " (cannot board at the terminal, not auto-enrolled)", PASSENGER_LIMIT: " (account limit reached, not auto-enrolled)" }[a.reason] || "");
    case "UNKNOWN_REPEAT": return "Unknown card ****" + a.uid_last4 + " tapped " + a.count + " times in a row; it may be unregistered or tapped by mistake";
    case "READ_UNSTABLE": return "Card read failed " + a.count + " times in a row; check the card position or the reader";
    case "BLOCKED_LOW_BALANCE": return a.passenger_id + " refused boarding" + at + ": balance NT$" + money(a.balance) + ", needs at least NT$" + Math.max(1, -a.balance);
    case "NEGATIVE_BALANCE": return a.passenger_id + " got off" + at + ", charged NT$" + a.fare + ", balance now NT$" + money(a.balance);
    case "REPEAT_TAP": return a.passenger_id + " tapped again" + at + " (already on board, not charged)";
    case "AUTO_ALIGHT": return a.passenger_id + " did not tap out, charged NT$" + a.fare + " at the terminal, balance NT$" + money(a.balance);
    case "AUTO_ENROLLED": return "New card ****" + a.uid_last4 + " auto-enrolled as " + a.passenger_id + " (" + (TYPE_LABEL[a.passenger_type] || a.passenger_type) + ", balance NT$" + money(a.balance) + ") and boarded" + at + (a.last4_conflict ? ". Note: its last 4 digits match another card, so the rider page cannot look it up" : "");
    case "ENROLLED": return "New card ****" + a.uid_last4 + " registered as " + a.passenger_id + " (" + (TYPE_LABEL[a.passenger_type] || a.passenger_type) + ", balance NT$" + a.balance + ")" + (a.last4_conflict ? ". Note: its last 4 digits match another card, so the rider page cannot look it up" : "");
    case "REFUNDED": return a.passenger_id + " corrected to get off at " + a.stop + ", fare NT$" + a.old_fare + " → " + a.fare + ", refunded NT$" + a.refund + ", balance NT$" + money(a.balance);
    case "ENROLL_DUPLICATE": return "Card ****" + a.uid_last4 + " is already " + a.passenger_id + ", no need to register again";
    case "SAVE_FAILED": return "Save failed, transaction not completed" + (a.error ? " (" + a.error + ")" : "");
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
    $("alerts").replaceChildren(el("li", "No alerts.", "empty"));
  } else {
    $("alerts").replaceChildren(...d.alerts.map((a) => {
      const li = el("li", null, "lv-" + a.level);
      li.append(el("span", { info: "Info", warn: "Warning", error: "Error" }[a.level] || a.level, "lv"),
        el("span", alertText(a), "msg"), el("span", ago(a.age_ms), "age"));
      if (a.kind === "BLOCKED_LOW_BALANCE" || a.kind === "NEGATIVE_BALANCE") {
        const b = el("button", "Top up", "ghost-btn");
        b.type = "button";
        b.addEventListener("click", () => {
          selectPassenger(a.passenger_id);
          $("tp-amount").value = Math.max(50, Math.ceil(-a.balance / 50) * 50);
          $("tp-amount").scrollIntoView({ block: "center" });
        });
        li.append(b);
      }
      if (a.kind === "AUTO_ALIGHT") {
        const b = el("button", "Fix stop", "ghost-btn");
        b.type = "button";
        b.addEventListener("click", () => $("h-fix").scrollIntoView({ behavior: "smooth", block: "start" }));
        li.append(b);
      }
      const lu = lastStatus && lastStatus.enroll && lastStatus.enroll.last_unknown_last4;
      if ((a.kind === "UNKNOWN_CARD" || a.kind === "UNKNOWN_REPEAT") && lu && lu === a.uid_last4 && a.id === firstUnknownId(d.alerts)) {
        const b = el("button", "Register card", "ghost-btn");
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
    $("fix").replaceChildren(el("li", "No trips charged at the terminal.", "empty"));
    return;
  }
  $("fix").replaceChildren(...trips.map((t) => {
    const li = el("li", null, t.corrected ? "done" : "");
    const head = el("div", null, "fix-head");
    head.append(el("b", t.passenger_id), el("span", (TYPE_LABEL[t.type] || t.type) + " · Run " + t.run_id),
      el("span", t.boarding_stop + " → " + t.alighting_stop + " (auto-charged NT$" + t.fare + ")"));
    li.append(head);
    if (t.corrected) {
      const stop = t.options.find((o) => o.stop_index === t.corrected_index);
      li.append(el("p", "Corrected to " + (stop ? stop.stop : t.corrected_index) + ", refunded NT$" + t.refund, "fix-done"));
      return li;
    }
    if (!t.options.length) {
      li.append(el("p", "Boarded one stop before the terminal, nothing to fix", "fix-done"));
      return li;
    }
    const row = el("div", null, "fix-row");
    const sel = el("select");
    sel.setAttribute("aria-label", t.passenger_id + " actual stop");
    t.options.forEach((o) => {
      const opt = el("option", "Got off at " + o.stop + " (NT$" + o.fare + ", refund NT$" + o.refund + ")");
      opt.value = o.stop_index;
      sel.append(opt);
    });
    const btn = el("button", "Fix and refund", "primary");
    btn.type = "button";
    btn.addEventListener("click", () => correctTrip(t, Number(sel.value), btn));
    row.append(sel, btn);
    li.append(row);
    return li;
  }));
}

async function correctTrip(t, stopIndex, btn) {
  const o = t.options.find((x) => x.stop_index === stopIndex);
  if (!confirm("Change " + t.passenger_id + " to get off at " + o.stop + " and refund NT$" + o.refund + "? Each trip can be fixed only once.")) return;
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
    m.textContent = d.ok ? d.passenger_id + " refunded NT$" + d.refund + ", balance NT$" + money(d.balance)
      : (ERROR_LABEL[d.code] || ("Fix failed: " + d.code));
    m.className = d.ok ? "ok" : "bad";
  } catch (e) {
    m.textContent = "Network error. Wait for the page to update and check the refund (a trip is never refunded twice).";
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
  if (r.ok) return "Registered as " + r.passenger_id + " (card ****" + r.uid_last4 + ", balance NT$" + r.balance + "). " +
    (r.last4_conflict ? "Note: its last 4 digits match another card, so the rider page cannot look it up." : "It can be used to board now.");
  if (r.code === "ENROLL_DUPLICATE") return "This card is already " + r.passenger_id + "; not registered again.";
  return ERROR_LABEL[r.code] || ("Registration failed: " + r.code);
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
  else $("en-btn").textContent = "Start (tap within 30 s)";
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
  $("en-btn").textContent = "Tap the new card on the reader… (" + sec + " s)";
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
  } catch (e) { showEnrollMsg("Network error, please try again.", false); }
  refresh();
});

$("en-cancel").addEventListener("click", async () => {
  try { await postEnroll("/api/enroll/cancel"); } catch (e) { /* 逾時也會自動結束 */ }
  showEnrollMsg("Registration cancelled.", true);
  refresh();
});

async function enrollLastUnknown() {
  const p = enrollParams();
  const typeLabel = TYPE_LABEL[p.type] || p.type;
  if (!confirm("Register the unknown card just tapped as " + typeLabel + " with a starting balance of NT$" + p.balance + "? (Change the type and balance under Register a new card.)")) return;
  try {
    const data = await postEnroll("/api/enroll", Object.assign({ use_last_unknown: true }, p));
    if (data) showEnrollMsg(enrollResultText(data), data.ok);
  } catch (e) { showEnrollMsg("Network error, please try again.", false); }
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
  if (!confirm("Reset all statistics? Balances and transactions are not affected.")) return;
  try {
    const r = await fetch("/api/stats/reset", { method: "POST", headers: authHeaders() });
    if (r.status === 401) { showLogin(ERROR_LABEL.UNAUTHORIZED); return; }
    const data = await r.json();
    if (!data.ok) alert(ERROR_LABEL[data.code] || ("Reset failed: " + data.code));
  } catch (e) {
    alert("Network error, please try again.");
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
    showMsg("Amount must be a positive whole number", false);
    return;
  }
  if (!pendingRequest || pendingRequest.pid !== pid || pendingRequest.amount !== amount) {
    pendingRequest = { pid, amount, id: newRequestId() };
  }
  const btn = $("tp-btn");
  btn.disabled = true;
  btn.textContent = "Topping up…";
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
      let msg = pid + " topped up NT$" + amount + ", balance NT$" + money(data.balance);
      if (data.settled_transaction_id) msg += "; the unpaid fare was also paid";
      if (data.duplicate) msg = pid + ": this top-up was already done, not added twice";
      showMsg(msg, true);
      $("tp-amount").value = "";
    } else {
      showMsg(ERROR_LABEL[data.code] || ("Top-up failed: " + data.code), false);
    }
  } catch (e) {
    showMsg("Network error; the top-up may or may not have gone through. Pressing again resends the same request and never adds twice.", false);
  } finally {
    btn.disabled = false;
    btn.textContent = "Top up";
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
    const stop = el("td", t.stop_id || "");
    const auto = t.auto || (t.type === "FARE" && t.trip_id && autoTrips.has(t.trip_id));
    if (auto) {
      const tag = el("span", "auto", "tag-auto");
      tag.title = "No tap-out: charged to the terminal stop when the run ended";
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
