// 乘客頁：公車動態、票卡自助查詢（卡片編號或卡號）、票價表。只呼叫公開 API，不需要管理密碼。
"use strict";

const UID_KEY = "bus-card-uid";
let myUid = localStorage.getItem(UID_KEY);

async function refreshStatus() {
  try {
    const s = await getJson("/api/status");
    let sub = "車上 " + s.on_board_count + " 人";
    sub += s.is_terminal ? "。這一趟已到終點" : "。下一站 " + s.stops[s.current_stop_index + 1];
    renderRoute(s, sub, null);
    setConn(true);
  } catch (e) {
    setConn(false);
  }
}

async function refreshCard() {
  if (!myUid) return;
  try {
    const d = await getJson("/api/card?id=" + encodeURIComponent(myUid));
    showCard(d);
  } catch (e) {
    if (e.status === 404) {
      forget();
      $("lookup-msg").textContent = "找不到這張卡，請確認卡片編號。";
    }
  }
}

function showCard(d) {
  const p = d.passenger;
  $("lookup").hidden = true;
  $("mycard").hidden = false;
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
  renderTxList($("my-tx"), d.transactions, "還沒有搭乘紀錄。", false);
}

function forget() {
  myUid = null;
  localStorage.removeItem(UID_KEY);
  $("mycard").hidden = true;
  $("lookup").hidden = false;
}

$("lookup").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("lookup-msg").textContent = "";
  myUid = $("uid").value.replace(/[\s:]/g, "").toUpperCase();
  localStorage.setItem(UID_KEY, myUid);
  await refreshCard();
});

$("forget").addEventListener("click", () => { forget(); $("uid").value = ""; $("uid").focus(); });

async function loadFares() {
  try {
    const f = await getJson("/api/fares");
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
