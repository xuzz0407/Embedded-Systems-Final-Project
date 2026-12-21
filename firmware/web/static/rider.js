// 乘客頁：公車動態、票卡自助查詢（卡號末 4 碼）、票價表。只呼叫公開 API，不需要管理密碼。
"use strict";

const CARD_KEY = "bus-card";
let myCard = null;
let lastStatus = null;  // 最近一次 /api/status，用來算預估車資
let fareTable = null;   // /api/fares 的 fare_table
let lastPassenger = null;
try { myCard = JSON.parse(localStorage.getItem(CARD_KEY)); } catch (e) { /* 舊格式 */ }
localStorage.removeItem("bus-card-uid"); // 舊版只存編號，已不能用

function secText(ms) {
  const s = Math.max(1, Math.ceil(ms / 1000));
  return s < 60 ? s + " s" : Math.floor(s / 60) + " min " + (s % 60) + " s";
}

// 路線圖下方的兩格：車上乘客（含擁擠度）、下一站（自動行駛時顯示發車倒數）
function renderFacts(s) {
  const n = s.on_board_count, cap = s.capacity;
  $("f-load").replaceChildren(String(n), el("small", cap ? " / " + cap : ""));
  $("f-meter").hidden = !cap;
  if (cap) {
    $("f-bar").style.width = Math.min(100, n / cap * 100) + "%";
    $("f-meter").className = "meter" + (n >= cap ? " full" : n / cap >= 0.67 ? " busy" : "");
  }
  $("f-load-s").textContent = !cap ? "" : n >= cap ? "Bus full" : (cap - n) + (cap - n === 1 ? " seat left" : " seats left");

  const a = s.auto || {};
  $("f-next-k").textContent = s.is_terminal ? "Next run" : "Next stop";
  $("f-next").textContent = s.is_terminal ? s.stops[0] : s.stops[s.current_stop_index + 1];
  let sub = "Waiting for the driver";
  if (s.is_terminal) sub = "Restarts from the first stop";
  else if (a.phase === "dwell" && a.remaining_ms !== null) sub = "Departs in about " + secText(a.remaining_ms);
  $("f-next-s").textContent = sub;
}

// 自動行駛時，路線圖上還沒到的站標預估時間
function renderStopEta(s) {
  const eta = s.auto && s.auto.eta_ms;
  if (!eta) return;
  document.querySelectorAll("#stops .stop").forEach((li, i) => {
    if (eta[i] === null || eta[i] === undefined) return;
    li.querySelector(".name").after(el("span", "~" + secText(eta[i]).replace(/ s$/, "s").replace(" min ", "m "), "eta"));
  });
}

async function refreshStatus() {
  try {
    const s = await getJson("/api/status");
    lastStatus = s;
    renderRoute(s, "", null);
    renderFacts(s);
    renderStopEta(s);
    renderEstimate();
    setConn(true);
  } catch (e) {
    setConn(false);
  }
}

async function refreshCard() {
  if (!myCard || !myCard.last4) return;
  try {
    const d = await getJson("/api/card?last4=" + encodeURIComponent(myCard.last4));
    showCard(d);
  } catch (e) {
    if (e.status === 404) {
      forget();
      $("lookup-msg").textContent = "Card not found. Check the last 4 digits (shown after CARD on the screen when you tap).";
    }
  }
}

function showCard(d) {
  const p = d.passenger;
  $("lookup").hidden = true;
  $("mycard").hidden = false;
  $("history").hidden = false;
  $("my-id").textContent = p.id;
  $("my-kind").textContent = TYPE_LABEL[p.type] || p.type;
  $("my-uid").textContent = "Card " + p.uid_masked;
  const bal = $("my-bal");
  bal.textContent = money(p.balance);
  bal.prepend(el("small", "NT$ "));
  bal.className = "bal" + (p.balance < 0 ? " neg" : "");
  const st = stateText(p);
  $("my-state").textContent = st.text;
  $("my-state").className = "state " + st.cls;
  lastPassenger = p;
  renderEstimate();
  renderHistory(d.transactions);
}

// 在車上時預估下車車資：規則同 core/fare.py（首段 + 每多一站加價，區段數 = 下車站 − 上車站）。
// 還在上車站時，用下一站估。只是預估，實際以下車刷卡為準。
function renderEstimate() {
  const box = $("my-est");
  const p = lastPassenger, s = lastStatus;
  const rule = fareTable && p && fareTable[p.type];
  if (!rule || !s || p.state !== "ON_BUS") { box.hidden = true; return; }
  const from = s.stops.indexOf(p.boarding_stop);
  if (from < 0) { box.hidden = true; return; }
  let to = s.current_stop_index, label = "If you get off now";
  if (to <= from) { to = from + 1; label = "If you get off at " + s.stops[to]; }
  if (to >= s.stops.length) { box.hidden = true; return; }
  box.textContent = label + ": about NT$" + (rule.first_segment + rule.per_extra_segment * (to - from - 1));
  box.hidden = false;
}

// 最近紀錄：下車與扣款合併成一列（common.js mergeAlight），表格欄位：動作、站點、金額、餘額
function renderHistory(list) {
  const rows = mergeAlight(list).map((t) => {
    const tr = el("tr");
    const type = el("td", TX_LABEL[t.type] || t.type, "type " + t.type);
    const stop = el("td", t.stop_id || "");
    if (t.auto) {
      const tag = el("span", "auto", "tag-auto");
      tag.title = "No tap-out: charged to the terminal stop when the run ended";
      stop.append(" ", tag);
    }
    const amt = el("td", t.amount ? (t.amount > 0 ? "+" + t.amount : money(t.amount)) : "",
      "num" + (t.amount > 0 ? " plus" : t.amount < 0 ? " minus" : ""));
    tr.append(type, stop, amt, el("td", money(t.balance_after), "num bal-after"));
    return tr;
  });
  if (!rows.length) {
    const td = el("td", "No trips yet.", "empty");
    td.colSpan = 4;
    rows.push(el("tr"));
    rows[0].append(td);
  }
  $("my-tx").replaceChildren(...rows);
}

function forget() {
  myCard = null;
  lastPassenger = null;
  localStorage.removeItem(CARD_KEY);
  $("mycard").hidden = true;
  $("history").hidden = true;
  $("lookup").hidden = false;
}

$("lookup").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("lookup-msg").textContent = "";
  myCard = {
    last4: $("last4").value.replace(/[\s:]/g, "").toUpperCase(),
  };
  localStorage.setItem(CARD_KEY, JSON.stringify(myCard));
  await refreshCard();
});

$("forget").addEventListener("click", () => { forget(); $("last4").value = ""; $("last4").focus(); });

async function loadFares() {
  try {
    const f = await getJson("/api/fares");
    fareTable = f.fare_table;
    renderEstimate();
    const reg = f.fare_table.regular, stu = f.fare_table.student;
    const rows = [];
    for (let n = 1; n < f.stops.length; n++) {
      const tr = el("tr");
      tr.append(el("td", String(n)),
        el("td", String(reg.first_segment + reg.per_extra_segment * (n - 1)), "num"),
        el("td", stu ? String(stu.first_segment + stu.per_extra_segment * (n - 1)) : "—", "num"));
      rows.push(tr);
    }
    $("fares").replaceChildren(...rows);
  } catch (e) {
    setTimeout(loadFares, POLL_MS);
  }
}

refreshStatus();
refreshCard();
loadFares();
setInterval(() => { refreshStatus(); refreshCard(); }, POLL_MS);
