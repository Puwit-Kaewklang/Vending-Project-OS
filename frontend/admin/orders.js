/* =========================================================
   ChillSip — หลังบ้าน: A4 ประวัติการขาย (Vanilla JS)
   USE_MOCK, $, request, showToast อยู่ใน common.js
   ========================================================= */

const PAGE_SIZE = 20;

/* =========================================================
   API — จุดเชื่อมกับ backend (Flask)
     GET  /api/admin/orders?from=YYYY-MM-DD&to=YYYY-MM-DD
          บิลทั้งหมดที่สร้างในช่วงวันที่นี้ (นับตามเวลาไทย รวมวันสุดท้าย) ทุกสถานะ
          ตอบ: [{ id, created_at, expires_at, paid_at, status, total,
                  items: [{ drink_id, name, price, quantity }],
                  resolution: null | { action, note, resolved_at } }]
          status = pending | paid | paid_late | expired | cancelled
          name/price = ชื่อและราคา ณ ตอนขาย (แก้ราคาภายหลังแล้วบิลเก่าไม่เปลี่ยน)
     GET  /api/admin/orders?status=paid_late&unresolved=1
          บิลจ่ายช้าที่ยังไม่จัดการ (ทุกวันที่) ใช้กับแถบแจ้งเตือน
     POST /api/admin/orders/<id>/resolve
          body: { action: "refund" | "gave_drinks", note }   ตอบ: บิลหลังแก้
     POST /api/admin/orders/<id>/confirm-payment
          เจ้าของร้านเห็นเงินเข้าแล้วกดยืนยันเอง   ตอบ: บิลหลังแก้
          ยังไม่หมดเวลา → paid (ตัดสต็อก + ปลดล็อกประตู), หมดเวลาแล้ว → paid_late (ประตูไม่เปิด)
   ========================================================= */
async function apiListOrders(from, to) {
  if (USE_MOCK) {
    const all = await MockStore.getOrders();
    return structuredClone(all.filter((o) => {
      const day = localDate(new Date(o.created_at));
      return day >= from && day <= to;
    }));
  }
  return request("GET", `/api/admin/orders?from=${from}&to=${to}`);
}

async function apiListOpenLate() {
  if (USE_MOCK) {
    const all = await MockStore.getOrders();
    return structuredClone(all.filter(isOpenLate));
  }
  return request("GET", "/api/admin/orders?status=paid_late&unresolved=1");
}

async function apiResolveOrder(id, data) {
  if (USE_MOCK) {
    const resolution = { ...data, resolved_at: new Date().toISOString() };
    return structuredClone(await MockStore.saveOrder({ id, resolution }));
  }
  return request("POST", `/api/admin/orders/${id}/resolve`, data);
}

async function apiConfirmPayment(id) {
  if (USE_MOCK) {
    const o = (await MockStore.getOrders()).find((x) => x.id === id);
    const late = o.status === "expired" || Date.now() >= Date.parse(o.expires_at);
    const patch = { id, status: late ? "paid_late" : "paid", paid_at: new Date().toISOString() };
    return structuredClone(await MockStore.saveOrder(patch));
  }
  return request("POST", `/api/admin/orders/${id}/confirm-payment`);
}

/* ---------- สถานะ ---------- */
let orders = [];      // บิลในช่วงวันที่ที่เลือก ใหม่สุดก่อน
let openLate = [];    // บิลจ่ายช้าที่ยังไม่จัดการ (ทุกวันที่)
let range = "today";
let status = "all";
let shown = PAGE_SIZE;
let currentId = null; // บิลที่เปิดดูอยู่

const rows = $("orderRows");
const orderDialog = $("orderDialog");
const resolveForm = $("resolveForm");

/* ---------- วันที่และเวลา ---------- */
const localDate = (d) => d.toLocaleDateString("sv-SE"); // YYYY-MM-DD ตามเวลาเครื่อง
const daysAgo = (n) => { const d = new Date(); d.setDate(d.getDate() - n); return localDate(d); };
const fmtDay = new Intl.DateTimeFormat("th-TH", { day: "numeric", month: "short" });
const fmtTime = new Intl.DateTimeFormat("th-TH", { hour: "2-digit", minute: "2-digit", hour12: false });
const fmtFull = new Intl.DateTimeFormat("th-TH", {
  day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
});
const shortWhen = (iso) => `${fmtDay.format(new Date(iso))} ${fmtTime.format(new Date(iso))}`;
const baht = (n) => `${Math.round(n).toLocaleString("th-TH")} บาท`;

function rangeDates() {
  if (range === "today") return [daysAgo(0), daysAgo(0)];
  if (range === "7") return [daysAgo(6), daysAgo(0)];
  if (range === "30") return [daysAgo(29), daysAgo(0)];
  return [$("fromDate").value, $("toDate").value];
}

/* ---------- ตีความบิล ---------- */
const isOpenLate = (o) => o.status === "paid_late" && !o.resolution;
const isSold = (o) => o.status === "paid" || (o.status === "paid_late" && o.resolution?.action === "gave_drinks");
const bottles = (o) => o.items.reduce((n, i) => n + i.quantity, 0);
const ACTION_LABEL = { refund: "คืนเงินแล้ว", gave_drinks: "ให้น้ำแล้ว" };

function statusOf(o) {
  if (o.status === "paid") return ["is-paid", "สำเร็จ"];
  if (o.status === "paid_late") {
    return o.resolution
      ? ["is-done", `จ่ายช้า · ${ACTION_LABEL[o.resolution.action]}`]
      : ["is-late", "จ่ายช้า · รอจัดการ"];
  }
  if (o.status === "expired") return ["is-muted", "หมดเวลา"];
  if (o.status === "cancelled") return ["is-muted", "ยกเลิก"];
  return ["is-pending", "รอชำระ"];
}

/* =========================================================
   โหลด + แสดงผล
   ========================================================= */
async function load() {
  const [from, to] = rangeDates();
  try {
    const [list, late] = await Promise.all([apiListOrders(from, to), apiListOpenLate()]);
    orders = list.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
    openLate = late;
    $("loadError").hidden = true;
  } catch (err) {
    console.error("โหลดประวัติการขายไม่สำเร็จ:", err);
    orders = [];
    $("loadError").hidden = false;
  }
  render();
}

function render() {
  // แถบแจ้งเตือน + ตัวเลขที่เมนู
  const n = openLate.length;
  $("lateBanner").hidden = n === 0;
  $("lateTitle").textContent = `มี ${n} บิลจ่ายช้ารอจัดการ`;
  refreshLateBadge(n);

  // สรุปยอด
  const sold = orders.filter(isSold);
  $("statSales").textContent = sold.reduce((s, o) => s + o.total, 0).toLocaleString("th-TH");
  $("statBills").textContent = sold.length.toLocaleString("th-TH");
  $("statBottles").textContent = sold.reduce((s, o) => s + bottles(o), 0).toLocaleString("th-TH");
  renderTop(sold);

  // ป้ายช่วงวันที่ / สถานะ
  document.querySelectorAll("#ranges .filter-chip").forEach((c) => {
    c.classList.toggle("is-active", c.dataset.range === range);
    c.setAttribute("aria-pressed", c.dataset.range === range);
  });
  $("customRange").hidden = range !== "custom";
  document.querySelectorAll("#statuses .filter-chip").forEach((c) => {
    const s = c.dataset.status;
    c.querySelector(".chip-count").textContent = s === "all" ? orders.length : orders.filter((o) => o.status === s).length;
    c.classList.toggle("is-active", s === status);
    c.setAttribute("aria-pressed", s === status);
  });

  // ตาราง
  const list = status === "all" ? orders : orders.filter((o) => o.status === status);
  rows.replaceChildren(...list.slice(0, shown).map(buildRow));
  $("tableEmpty").hidden = list.length > 0 || !$("loadError").hidden;
  const rest = list.length - shown;
  $("showMore").hidden = rest <= 0;
  $("showMore").textContent = `แสดงเพิ่ม (เหลืออีก ${rest} บิล)`;
}

/* ---------- ขายดี 5 อันดับ (นับเป็นขวด จากบิลที่ขายสำเร็จในช่วงที่เลือก) ---------- */
const TOP_N = 5;
const RANGE_LABEL = { today: "วันนี้", 7: "7 วัน", 30: "30 วัน" };

function renderTop(sold) {
  const byDrink = new Map(); // drink_id → { name, qty, lastAt }
  for (const o of sold) {
    for (const it of o.items) {
      const key = it.drink_id ?? it.name;
      const row = byDrink.get(key) || { name: it.name, qty: 0, lastAt: "" };
      row.qty += it.quantity;
      if (o.created_at > row.lastAt) { row.name = it.name; row.lastAt = o.created_at; } // ใช้ชื่อล่าสุด
      byDrink.set(key, row);
    }
  }
  const top = [...byDrink.values()]
    .sort((a, b) => b.qty - a.qty || a.name.localeCompare(b.name, "th"))
    .slice(0, TOP_N);
  const max = top[0]?.qty || 1;

  const [from, to] = rangeDates();
  $("topRange").textContent = `${RANGE_LABEL[range] || (from === to ? shortDate(from) : `${shortDate(from)} – ${shortDate(to)}`)} · นับเป็นขวด`;
  $("topEmpty").hidden = top.length > 0;
  $("topList").replaceChildren(...top.map((d, i) => {
    const li = document.createElement("li");
    li.className = "top-row";
    li.innerHTML = `<span class="top-rank"></span><span class="top-name"></span>
      <span class="top-track" aria-hidden="true"><span class="top-bar"></span></span>
      <span class="top-qty"></span>`;
    li.querySelector(".top-rank").textContent = i + 1;
    li.querySelector(".top-name").textContent = d.name;
    li.querySelector(".top-name").title = d.name;
    li.querySelector(".top-bar").style.width = `${Math.max(4, (d.qty / max) * 100)}%`;
    li.querySelector(".top-qty").textContent = `${d.qty.toLocaleString("th-TH")} ขวด`;
    return li;
  }));
}

function shortDate(ymd) {
  if (!ymd) return "";
  const [y, m, d] = ymd.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("th-TH", { day: "numeric", month: "short" });
}

function buildRow(o) {
  const tr = document.createElement("tr");
  tr.dataset.id = o.id;
  tr.classList.toggle("is-late", isOpenLate(o));
  const [cls, label] = statusOf(o);
  const items = o.items.map((i) => `${i.name} ×${i.quantity}`).join(", ");
  tr.innerHTML = `
    <td class="col-bill"></td>
    <td class="col-time"></td>
    <td class="col-items"><span class="items-text"></span></td>
    <td class="col-num"></td>
    <td class="col-num col-total"></td>
    <td class="col-status"><span class="status-badge ${cls}"></span></td>
    <td class="col-go">
      <button type="button" class="icon-button" data-open>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>
      </button>
    </td>`;
  tr.querySelector(".col-bill").textContent = `#${o.id}`;
  tr.querySelector(".col-time").textContent = shortWhen(o.created_at);
  tr.querySelector(".items-text").textContent = items;
  tr.querySelector(".items-text").title = items;
  tr.querySelectorAll(".col-num")[0].textContent = bottles(o);
  tr.querySelector(".col-total").textContent = baht(o.total);
  tr.querySelector(".status-badge").textContent = label;
  tr.querySelector("[data-open]").setAttribute("aria-label", `ดูรายละเอียดบิล #${o.id}`);
  return tr;
}

// กดตรงไหนของแถวก็เปิดรายละเอียด
rows.addEventListener("click", (e) => {
  const tr = e.target.closest("tr[data-id]");
  if (tr) openOrder(Number(tr.dataset.id));
});

/* =========================================================
   ตัวกรอง
   ========================================================= */
$("ranges").addEventListener("click", (e) => {
  const chip = e.target.closest(".filter-chip");
  if (!chip) return;
  range = chip.dataset.range;
  if (range === "custom" && !$("fromDate").value) {
    $("fromDate").value = daysAgo(6);
    $("toDate").value = daysAgo(0);
  }
  shown = PAGE_SIZE;
  render();
  load();
});

$("customRange").addEventListener("change", () => {
  const from = $("fromDate").value, to = $("toDate").value;
  const bad = !from || !to ? "กรุณาเลือกวันที่ให้ครบ" : from > to ? "วันเริ่มต้องไม่หลังวันสุดท้าย" : "";
  $("rangeError").textContent = bad;
  $("fromDate").classList.toggle("is-invalid", Boolean(bad));
  $("toDate").classList.toggle("is-invalid", Boolean(bad));
  if (bad) return;
  shown = PAGE_SIZE;
  load();
});

$("statuses").addEventListener("click", (e) => {
  const chip = e.target.closest(".filter-chip");
  if (!chip) return;
  status = chip.dataset.status;
  shown = PAGE_SIZE;
  render();
});

$("showMore").addEventListener("click", () => {
  shown += PAGE_SIZE;
  render();
});

// "ดูบิล" ในแถบแจ้งเตือน: เลือกช่วงตั้งแต่บิลจ่ายช้าใบเก่าสุดถึงวันนี้ + กรองเฉพาะจ่ายช้า
$("showLate").addEventListener("click", () => {
  const oldest = openLate.reduce((min, o) => Math.min(min, Date.parse(o.created_at)), Date.now());
  range = "custom";
  $("fromDate").value = localDate(new Date(oldest));
  $("toDate").value = daysAgo(0);
  $("rangeError").textContent = "";
  status = "paid_late";
  shown = PAGE_SIZE;
  load();
});

/* =========================================================
   รายละเอียดบิล + จัดการบิลจ่ายช้า
   ========================================================= */
function openOrder(id) {
  currentId = id;
  fillOrder(orders.find((o) => o.id === id));
  resolveForm.reset();
  $("actionError").textContent = "";
  orderDialog.showModal();
}

function fillOrder(o) {
  const [cls, label] = statusOf(o);
  $("orderTitle").textContent = `บิล #${o.id}`;
  const badge = $("orderStatus");
  badge.className = `status-badge ${cls}`;
  badge.textContent = label;

  // เวลา
  const times = [["สร้างบิล", o.created_at], ["หมดเวลาชำระ", o.expires_at]];
  if (o.paid_at) times.push([o.status === "paid_late" ? "เงินเข้า (หลังหมดเวลา)" : "เงินเข้า", o.paid_at]);
  $("orderTimes").replaceChildren(...times.flatMap(([k, v]) => {
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = k;
    dd.textContent = fmtFull.format(new Date(v));
    return [dt, dd];
  }));

  // รายการ
  $("orderItems").replaceChildren(...o.items.map((i) => {
    const tr = document.createElement("tr");
    const th = document.createElement("th");
    const td = document.createElement("td");
    th.scope = "row";
    th.textContent = `${i.name} × ${i.quantity}`;
    td.textContent = baht(i.price * i.quantity);
    tr.append(th, td);
    return tr;
  }));
  $("orderTotal").textContent = baht(o.total);

  // จ่ายช้า
  const open = isOpenLate(o);
  resolveForm.hidden = !open;
  $("resolveSave").hidden = !open;
  $("confirmPay").hidden = !(o.status === "pending" || o.status === "expired");
  const done = $("resolvedBox");
  done.hidden = !(o.status === "paid_late" && o.resolution);
  if (o.resolution) {
    done.replaceChildren();
    const title = document.createElement("strong");
    title.textContent = `${ACTION_LABEL[o.resolution.action]} · ${fmtFull.format(new Date(o.resolution.resolved_at))}`;
    done.append(title);
    if (o.resolution.note) {
      const note = document.createElement("span");
      note.textContent = o.resolution.note;
      done.append(note);
    }
  }
}

$("orderClose").addEventListener("click", () => orderDialog.close());

resolveForm.addEventListener("change", () => ($("actionError").textContent = ""));

resolveForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const action = resolveForm.elements.action.value;
  if (!action) {
    $("actionError").textContent = "เลือกก่อนว่าคืนเงินหรือให้น้ำลูกค้าแล้ว";
    return;
  }
  const note = resolveForm.elements.note.value.trim().replace(/\s+/g, " ");
  const save = $("resolveSave");
  save.disabled = true;
  try {
    const saved = await apiResolveOrder(currentId, { action, note });
    Object.assign(orders.find((o) => o.id === currentId), saved);
    openLate = openLate.filter((o) => o.id !== currentId);
    fillOrder(orders.find((o) => o.id === currentId));
    render();
    showToast(`บันทึกแล้ว: บิล #${currentId} ${ACTION_LABEL[action]}`);
  } catch (err) {
    console.error("บันทึกการจัดการบิลไม่สำเร็จ:", err);
    showToast("บันทึกไม่สำเร็จ กรุณาลองใหม่");
  } finally {
    save.disabled = false;
  }
});

/* ---------- ยืนยันเงินเข้า (บิลรอชำระ / หมดเวลา) ---------- */
$("confirmPay").addEventListener("click", async () => {
  const o = orders.find((x) => x.id === currentId);
  if (!o) return;
  const late = o.status === "expired" || Date.now() >= Date.parse(o.expires_at);
  const ok = await confirmAction(
    `ยืนยันว่าเงินบิล #${o.id} เข้าแล้ว?`,
    late
      ? `ยอด ${baht(o.total)} · บิลหมดเวลาแล้ว จะบันทึกเป็นจ่ายช้า ประตูไม่เปิด`
      : `ยอด ${baht(o.total)} · ประตูตู้จะปลดล็อกทันที`,
    "ยืนยันเงินเข้า"
  );
  if (!ok) return;
  const button = $("confirmPay");
  button.disabled = true;
  try {
    const saved = await apiConfirmPayment(o.id);
    Object.assign(o, saved);
    if (isOpenLate(o)) openLate.push(o);
    orderDialog.close();
    render();
    showToast(o.status === "paid" ? `บิล #${o.id} ชำระแล้ว ปลดล็อกประตูแล้ว` : `บิล #${o.id} บันทึกเป็นจ่ายช้า`);
  } catch (err) {
    console.error("ยืนยันเงินเข้าไม่สำเร็จ:", err);
    showToast("ยืนยันไม่สำเร็จ กรุณาโหลดหน้าใหม่แล้วลองอีกครั้ง");
  } finally {
    button.disabled = false;
  }
});

// ใช้จริง: โหลดบิลใหม่ทุก 10 วินาที บิลที่ลูกค้าเพิ่งสร้างบนตู้จึงขึ้นมาเอง
// (ไม่โหลดระหว่างเปิดรายละเอียดบิลอยู่ หรือแท็บถูกซ่อน)
const REFRESH_MS = 10_000;
if (!USE_MOCK) {
  setInterval(() => {
    if (!orderDialog.open && !document.hidden) load();
  }, REFRESH_MS);
}

// โหมดจำลอง: รีเซ็ตแล้วโหลดใหม่ + มีบิลใหม่จากตู้ในแท็บอื่น
if (USE_MOCK) {
  window.onMockReset = load;
  window.addEventListener("storage", (e) => {
    if (e.key === MockStore.ORDERS_KEY && !orderDialog.open) load();
  });
}

load();
