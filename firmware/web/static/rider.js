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
  return s < 60 ? s + " 秒" : Math.floor(s / 60) + " 分 " + (s % 60) + " 秒";
}

// 路線圖下方的兩格：車上乘客（含擁擠度）、下一站（自動行駛時顯示發車倒數）
function renderFacts(s) {
  const n = s.on_board_count, cap = s.capacity;
  $("f-load").replaceChildren(String(n), el("small", cap ? " / " + cap + " 人" : " 人"));
  $("f-meter").hidden = !cap;
  if (cap) {
    $("f-bar").style.width = Math.min(100, n / cap * 100) + "%";
    $("f-meter").className = "meter" + (n >= cap ? " full" : n / cap >= 0.67 ? " busy" : "");
  }
  $("f-load-s").textContent = !cap ? "" : n >= cap ? "已客滿" : "還有 " + (cap - n) + " 個空位";

  const a = s.auto || {};
  $("f-next-k").textContent = s.is_terminal ? "下一趟" : "下一站";
  $("f-next").textContent = s.is_terminal ? s.stops[0] : s.stops[s.current_stop_index + 1];
  let sub = "等候司機發車";
  if (s.is_terminal) sub = "回到起點重新發車";
  else if (a.phase === "dwell" && a.remaining_ms !== null) sub = "約 " + secText(a.remaining_ms) + "後發車";
  $("f-next-s").textContent = sub;
}

// 自動行駛時，路線圖上還沒到的站標預估時間
function renderStopEta(s) {
  const eta = s.auto && s.auto.eta_ms;
  if (!eta) return;
  document.querySelectorAll("#stops .stop").forEach((li, i) => {
    if (eta[i] === null || eta[i] === undefined) return;
    li.querySelector(".name").after(el("span", "約 " + secText(eta[i]).replace(/ /g, ""), "eta"));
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
      $("lookup-msg").textContent = "找不到這張卡，請確認卡號末 4 碼（刷卡時螢幕上 CARD 後面的 4 碼）。";
    }
  }
}

function showCard(d) {
  const p = d.passenger;
  $("lookup").hidden = true;
  $("mycard").hidden = false;
  $("history").hidden = false;
  $("my-id").textContent = p.id;
  $("my-kind").textContent = (TYPE_LABEL[p.type] || p.type) + "票";
  $("my-uid").textContent = "卡號 " + p.uid_masked;
  const bal = $("my-bal");
  bal.textContent = money(p.balance);
  bal.append(el("small", "元"));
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
  let to = s.current_stop_index, label = "現在下車";
  if (to <= from) { to = from + 1; label = s.stops[to] + " 站下車"; }
  if (to >= s.stops.length) { box.hidden = true; return; }
  box.textContent = label + "約扣 " + (rule.first_segment + rule.per_extra_segment * (to - from - 1)) + " 元";
  box.hidden = false;
}

// 最近紀錄：下車與扣款合併成一列（common.js mergeAlight），表格欄位：動作、站點、金額、餘額
function renderHistory(list) {
  const rows = mergeAlight(list).map((t) => {
    const tr = el("tr");
    const type = el("td", TX_LABEL[t.type] || t.type, "type " + t.type);
    const stop = el("td", t.stop_id ? t.stop_id + " 站" : "");
    if (t.auto) {
      const tag = el("span", "終點自動下車", "tag-auto");
      tag.title = "未刷卡下車，車輛到終點清車時以終點站計費";
      stop.append(" ", tag);
    }
    const amt = el("td", t.amount ? (t.amount > 0 ? "+" + t.amount : money(t.amount)) : "",
      "num" + (t.amount > 0 ? " plus" : t.amount < 0 ? " minus" : ""));
    tr.append(type, stop, amt, el("td", money(t.balance_after), "num bal-after"));
    return tr;
  });
  if (!rows.length) {
    const td = el("td", "還沒有搭乘紀錄。", "empty");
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
      tr.append(el("td", n + " 站"),
        el("td", reg.first_segment + reg.per_extra_segment * (n - 1) + " 元", "num"),
        el("td", stu ? stu.first_segment + stu.per_extra_segment * (n - 1) + " 元" : "—", "num"));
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
