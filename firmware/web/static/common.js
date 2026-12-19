// 乘客頁與管理頁共用：DOM 小工具、API 呼叫、路線圖。
// 不依賴任何外部套件或 CDN（Pico 熱點環境可能沒有網路）。
"use strict";

const POLL_MS = 3000;
const TYPE_LABEL = { regular: "一般", student: "學生" };
const TX_LABEL = { BOARD: "上車", ALIGHT: "下車", FARE: "扣款", TOPUP: "儲值", ENROLL: "開卡", REFUND: "退款" };
const BUS_SVG =
  '<svg class="bus" viewBox="0 0 40 28" aria-hidden="true">' +
  '<rect x="1" y="1" width="38" height="21" rx="4" fill="var(--bus)" stroke="var(--ink)" stroke-width="2"/>' +
  '<rect x="5" y="5" width="8" height="7" rx="1" fill="var(--ink)" opacity=".75"/>' +
  '<rect x="16" y="5" width="8" height="7" rx="1" fill="var(--ink)" opacity=".75"/>' +
  '<rect x="27" y="5" width="8" height="7" rx="1" fill="var(--ink)" opacity=".75"/>' +
  '<circle cx="10" cy="23" r="4" fill="var(--ink)"/><circle cx="30" cy="23" r="4" fill="var(--ink)"/></svg>';

const $ = (id) => document.getElementById(id);

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined && text !== null) e.textContent = String(text);
  if (cls) e.className = cls;
  return e;
}

function money(n) {
  return n < 0 ? "−" + -n : String(n);
}

class ApiError extends Error {
  constructor(status, code) { super(code || "HTTP " + status); this.status = status; this.code = code; }
}

async function getJson(path, headers) {
  const r = await fetch(path, { cache: "no-store", headers: headers || {} });
  let data = null;
  try { data = await r.json(); } catch (e) { /* 非 JSON 回應 */ }
  if (!r.ok) throw new ApiError(r.status, data && data.code);
  return data;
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

// 路線圖：一條色帶 + 一台公車。站點改變時公車沿著色帶開過去，
// 色帶依已行駛的距離填色；新的一趟從起點重新出現。
let routeIdx = null;
let routeRun = null;

function routeBox() {
  const ol = $("stops");
  let box = ol.parentElement;
  if (box.classList.contains("line-box")) return box;
  box = el("div", null, "line-box");
  ol.before(box);
  const track = el("div", null, "track");
  track.append(el("div", null, "fill"));
  const bus = el("div", null, "bus-move");
  bus.innerHTML = BUS_SVG;
  box.append(track, bus, ol);
  return box;
}

function moveBus(box, i, n, run) {
  const bus = box.querySelector(".bus-move");
  const restart = routeIdx === null || run !== routeRun || i < routeIdx;
  if (restart) {
    box.classList.add("jump");          // 新的一趟：不要倒著開回起點
    box.style.setProperty("--i", i);
    void box.offsetWidth;
    box.classList.remove("jump");
    if (routeIdx !== null) flash(bus);  // 淡入
  } else if (i !== routeIdx) {
    box.style.setProperty("--i", i);
    bus.classList.remove("driving");
    void bus.offsetWidth;
    bus.classList.add("driving");
    flash($("now-stop"));
  }
  box.style.setProperty("--n", n);
  routeIdx = i;
  routeRun = run;
}

// riders：{站名: [乘客代號]}，乘客頁不傳（不公開誰在車上）。
function renderRoute(s, sub, riders) {
  $("route").textContent = s.route_id;
  $("run-label").textContent = "第 " + s.run_id + " 趟";
  $("now-stop").textContent = s.current_stop;
  $("now-label").textContent = s.is_terminal ? "已到終點站" : "目前停靠";
  $("route-sub").textContent = sub;
  moveBus(routeBox(), s.current_stop_index, s.stops.length, s.run_id);
  $("stops").replaceChildren(...s.stops.map((name, i) => {
    const li = el("li", null, "stop" + (i < s.current_stop_index ? " passed" : "") +
      (i === s.current_stop_index ? " here" : ""));
    li.append(el("span", null, "dot"), el("span", name, "name"));
    const r = el("span", null, "riders");
    ((riders && riders[name]) || []).forEach((id) => r.append(el("span", id, "rider")));
    li.append(r);
    if (i === s.current_stop_index) li.setAttribute("aria-current", "location");
    return li;
  }));
}

// 一次下車會有 ALIGHT + FARE 兩筆（FARE 較新、緊接在前），合併成一列「下車 −20」。
// 不相鄰的（例如儲值後才補扣的車資）維持原樣。
function mergeAlight(list) {
  const out = [];
  for (let k = 0; k < list.length; k++) {
    const t = list[k], nx = list[k + 1];
    if (t.type === "FARE" && nx && nx.type === "ALIGHT" && nx.trip_id === t.trip_id) {
      out.push(Object.assign({}, t, { type: "ALIGHT", auto: t.auto || nx.auto, merged: true }));
      k++;
    } else {
      out.push(t);
    }
  }
  return out;
}

// 交易清單（管理頁看全部、乘客頁只看自己的）；merge=true 時下車與扣款合併成一列（乘客頁）
function renderTxList(ol, list, emptyText, showWho, merge) {
  if (!list.length) {
    ol.replaceChildren(el("li", emptyText, "empty"));
    return;
  }
  // 終點清車時自動下車、自動扣款的行程：新韌體的 FARE 也帶 auto，
  // 舊資料只有 ALIGHT 帶 auto，就用同一趟（trip_id）的 ALIGHT 回推。
  const autoTrips = new Set(list.filter((t) => t.auto && t.type === "ALIGHT").map((t) => t.trip_id));
  ol.replaceChildren(...(merge ? mergeAlight(list) : list).map((t) => {
    const li = el("li");
    const who = el("span", showWho ? t.passenger_id : "", "who");
    if (t.stop_id) who.append(el("span", (showWho ? "　" : "") + t.stop_id + " 站"));
    const auto = t.auto || (t.type === "FARE" && t.trip_id && autoTrips.has(t.trip_id));
    if (auto) {
      const tag = el("span", t.merged ? "終點自動下車" : t.type === "FARE" ? "終點自動扣款" : "終點自動下車", "tag-auto");
      tag.title = "未刷卡下車，車輛到終點清車時以終點站計費";
      who.append(tag);
    }
    const amt = el("span", t.amount ? (t.amount > 0 ? "+" + t.amount : money(t.amount)) : (merge ? "" : "—"),
      "amt" + (t.amount > 0 ? " plus" : t.amount < 0 ? " minus" : ""));
    amt.append(el("small", "餘額 " + money(t.balance_after)));
    li.append(el("span", "#" + t.sequence, "seq"), el("span", TX_LABEL[t.type] || t.type, "type " + t.type), who, amt);
    return li;
  }));
}

// 乘客狀態的白話說明
function stateText(p) {
  if (p.state === "ON_BUS") return { text: "車上，" + p.boarding_stop + " 站上車", cls: "on" };
  if (p.state === "PENDING") return { text: "待結算，欠 " + p.pending_fare + " 元", cls: "owe" };
  if (p.balance < 0) return { text: "未搭車，需儲值才能上車", cls: "owe" };
  return { text: "未搭車", cls: "" };
}
