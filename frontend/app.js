/* =========================================================
   ChillSip — หน้าจอลูกค้า (Vanilla JS)
   ① เลือกน้ำ → ② ยืนยันรายการ → ③ ชำระเงิน → ④ สำเร็จ
   ========================================================= */

// ---------- ตั้งค่า ----------
// USE_MOCK = true  → ใช้ข้อมูลจำลองใน mock-store.js (ใช้ร่วมกับหน้า admin) ไม่ต้องมี backend
// USE_MOCK = false → เรียก API ของ Flask (ดูส่วน "API" ด้านล่าง)
const USE_MOCK = false;

// ค่า 3 ตัวนี้มาจากหน้าตั้งค่าร้าน (A6) ตัวเลขด้านล่างใช้เมื่อโหลดค่าไม่ได้
let shopName = "ChillSip";
let maxItems = 10;                 // ขวดสูงสุดต่อคำสั่งซื้อ
let paymentTimeoutS = 5 * 60;      // เวลาชำระเงิน (โหมดจำลอง; ของจริงใช้ expires_at จาก backend)
const WARN_AT_S = 60;            // เตือนเมื่อเหลือ 1 นาที
const POLL_MS = 2000;              // ถาม backend ทุก 2 วินาทีว่าจ่ายแล้วหรือยัง
const SUCCESS_RETURN_S = 8;        // ④ สำเร็จ   กลับหน้าแรกเองใน 8 วินาที
const RECEIPT_RETURN_S = 45;       // ④ ถ้ามี QR ใบเสร็จ: ให้เวลาหยิบน้ำและสแกน (กดกลับเองได้)
const EXPIRED_RETURN_S = 10;       // ⑤ หมดเวลา  กลับหน้าแรกเองใน 10 วินาที
const CANCELLED_RETURN_S = 5;      // ⑥ ยกเลิก   กลับหน้าแรกเองใน 5 วินาที
const IDLE_RESET_MS = 60 * 1000;   // ไม่มีคนใช้ 60 วินาที → เริ่มใหม่
const TOAST_MS = 2500;
const RETRY_MS = 15 * 1000;        // ตู้ยังไม่พร้อม (โหลดรายการน้ำไม่ได้) → ลองใหม่ทุก 15 วินาที
// ค่าตั้งร้านล่าสุดที่โหลดสำเร็จ เก็บไว้ในเครื่อง ใช้ตอน server ล่ม (ชื่อร้าน + ช่องทางติดต่อยังขึ้น)
const SETTINGS_CACHE_KEY = "chillsip.kiosk.lastSettings.v1";

// ---------- สถานะ ----------
let drinks = [];          // [{ id, name, size_ml, price, image_url, stock }]
const cart = new Map();   // drink_id → quantity
let view = "select";
let currentOrder = null;  // { id, total, qr_url, expiresAt (ms) }
let tickTimer = null;
let pollTimer = null;
let returnTimer = null;
let idleTimer = null;
let toastTimer = null;
let retryTimer = null;

// ---------- อ้างอิง element ----------
const $ = (id) => document.getElementById(id);
const grid = $("drinkGrid");
const template = $("drinkCardTemplate");
const cartLines = $("cartLines");
const cartEmpty = $("cartEmpty");
const countPill = $("countPill");
const countMini = $("countMini");
const limitNote = $("limitNote");
const totalValue = $("totalValue");
const payButton = $("payButton");
const payMessage = $("payMessage");
const clearButton = $("clearButton");
const toast = $("toast");

const BOTTLE_ICON = `
  <svg class="bottle-icon" viewBox="0 0 48 72" aria-hidden="true">
    <rect x="17" y="2" width="14" height="7" rx="2" fill="currentColor"/>
    <path d="M19 9h10v6c0 2 7 5 7 12v35a6 6 0 0 1-6 6H18a6 6 0 0 1-6-6V27c0-7 7-10 7-12z"
          fill="none" stroke="currentColor" stroke-width="3.5" stroke-linejoin="round"/>
    <path d="M14 40h20v21a4 4 0 0 1-4 4H18a4 4 0 0 1-4-4z" fill="currentColor" opacity="0.18"/>
  </svg>`;

// ---------- คำนวณ ----------
const totalCount = () => [...cart.values()].reduce((a, b) => a + b, 0);
const findDrink = (id) => drinks.find((d) => d.id === id);
const totalPrice = () =>
  [...cart].reduce((sum, [id, qty]) => sum + findDrink(id).price * qty, 0);
const baht = (n) => `${Math.round(n)} บาท`;

/* =========================================================
   API — จุดเชื่อมกับ backend (Flask)
   รูปแบบข้อมูลที่ UI คาดหวัง (ต้องตกลงกับเพื่อนที่ทำ backend):
     POST /api/orders            body: { items: [{ drink_id, quantity }] }
                                 ตอบ:  { id, total, qr_url, expires_at }   (expires_at = ISO 8601)
                                 ตอบ error ใด ๆ (เช่น ของไม่พอ, server ขัดข้อง) → หน้า ⑦
     GET  /api/orders/<id>       ตอบ:  { id, status }  status = pending | paid | expired | cancelled
                                 จ่ายแล้วและบอท Telegram พร้อม มี receipt { items, total, qr_url } ด้วย
     POST /api/orders/<id>/cancel
     GET  /api/settings          ตอบ:  { shop_name, max_items, payment_timeout_min,
                                         contact_text, line_id, line_qr }
                                 (ค่าที่หน้าตู้ใช้ ตั้งในหลังบ้านหน้า A6; ไม่ต้องมี PromptPay ID)
                                 line_qr = รูป QR เพิ่มเพื่อน LINE (data URL หรือ URL ของรูป) หรือ null
   ========================================================= */
const mock = { orders: new Map(), failNext: false };

async function apiCreateOrder(items) {
  if (USE_MOCK) {
    if (mock.failNext) {
      mock.failNext = false;
      throw new Error("MOCK_SERVER_ERROR");
    }
    const id = await MockStore.nextOrderId();
    const order = {
      id,
      total: Math.round(totalPrice()),
      qr_url: null,
      expiresAt: Date.now() + paymentTimeoutS * 1000,
    };
    mock.orders.set(id, { status: "pending", order, items, stockDeducted: false });
    // เก็บลงประวัติการขาย (หน้า A4) เหมือนที่ backend บันทึกลงฐานข้อมูล
    await MockStore.saveOrder({
      id,
      created_at: new Date().toISOString(),
      expires_at: new Date(order.expiresAt).toISOString(),
      paid_at: null,
      status: "pending",
      total: order.total,
      items: items.map(({ drink_id, quantity }) => {
        const d = findDrink(drink_id);
        return { drink_id, name: d.name, price: d.price, quantity };
      }),
      resolution: null,
    });
    return order;
  }
  const res = await fetch("/api/orders", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items }),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data = await res.json();
  return { ...data, expiresAt: Date.parse(data.expires_at) };
}

async function apiGetOrder(id) {
  if (USE_MOCK) {
    const m = mock.orders.get(id);
    const before = m.status;
    if (m.status === "pending" && Date.now() >= m.order.expiresAt) m.status = "expired";
    if (m.status !== before || (m.status === "paid" && !m.stockDeducted)) {
      await MockStore.saveOrder({
        id,
        status: m.status,
        paid_at: m.status === "paid" ? new Date().toISOString() : null,
      });
    }
    if (m.status === "paid" && !m.stockDeducted) {
      // จำลองสิ่งที่ backend ทำเมื่อเงินเข้า: ตัดสต็อก
      m.stockDeducted = true;
      const all = await MockStore.getDrinks();
      for (const { drink_id, quantity } of m.items) {
        const d = all.find((x) => x.id === drink_id);
        if (d) d.stock = Math.max(0, d.stock - quantity);
      }
      MockStore.saveDrinks(all);
    }
    return { status: m.status };
  }
  const res = await fetch(`/api/orders/${id}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function apiCancelOrder(id) {
  if (USE_MOCK) {
    mock.orders.get(id).status = "cancelled";
    await MockStore.saveOrder({ id, status: "cancelled" });
    return;
  }
  await fetch(`/api/orders/${id}/cancel`, { method: "POST" });
}

/* =========================================================
   สลับหน้าจอ
   ========================================================= */
function showView(name) {
  document.querySelectorAll(".view").forEach((v) => (v.hidden = v.id !== `view-${name}`));
  view = name;
  resetIdleTimer();
}

function stopPaymentTimers() {
  clearInterval(tickTimer);
  clearInterval(pollTimer);
  clearInterval(returnTimer);
  tickTimer = pollTimer = returnTimer = null;
}

// หน้าแจ้งผล (④ ⑤ ⑥): นับถอยหลังแล้วกลับหน้าแรกเอง
function showStatusScreen(name, seconds) {
  stopPaymentTimers();
  currentOrder = null;
  showView(name);
  const counter = $(`view-${name}`).querySelector(".countdown");
  let s = seconds;
  counter.textContent = s;
  returnTimer = setInterval(() => {
    s -= 1;
    counter.textContent = s;
    if (s <= 0) backToStart();
  }, 1000);
}

// ⑦ ผิดพลาด (ระบบขัดข้อง): ไม่นับถอยหลัง ให้ลูกค้าอ่านแล้วกดเอง
// (ไม่มีคนใช้ 60 วินาทีจึงกลับเอง)
function showError() {
  stopPaymentTimers();
  currentOrder = null;
  showView("error");
}

document.querySelectorAll(".home-button").forEach((b) => b.addEventListener("click", backToStart));

// กลับไปหน้าแรก ล้างตะกร้า และโหลดสต็อกใหม่
function backToStart() {
  stopPaymentTimers();
  currentOrder = null;
  cart.clear();
  payMessage.textContent = "";
  loadDrinks();
  showView("select");
}

/* =========================================================
   ① เลือกน้ำ
   ========================================================= */
async function apiListDrinks() {
  if (USE_MOCK) return MockStore.getDrinks();
  const res = await fetch("/api/drinks", { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function apiGetSettings() {
  if (USE_MOCK) return MockStore.getSettings();
  const res = await fetch("/api/settings", { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

// ค่าตั้งร้าน: โหลดไม่ได้ก็ใช้ค่าที่จำไว้ล่าสุด (หรือค่าเดิม) ต่อ ไม่ให้ตู้หยุดขาย
async function loadSettings() {
  let s = null;
  try {
    s = await apiGetSettings();
    try {
      localStorage.setItem(SETTINGS_CACHE_KEY, JSON.stringify(s));
    } catch { /* เครื่องเก็บไม่ได้ก็ไม่เป็นไร */ }
  } catch (err) {
    console.error("โหลดค่าตั้งร้านไม่สำเร็จ ใช้ค่าที่จำไว้:", err);
    try {
      s = JSON.parse(localStorage.getItem(SETTINGS_CACHE_KEY));
    } catch { s = null; }
  }
  if (s) {
    shopName = s.shop_name || shopName;
    maxItems = s.max_items || maxItems;
    paymentTimeoutS = (s.payment_timeout_min || paymentTimeoutS / 60) * 60;
    renderContact(s);
  }
  document.title = shopName;
  document.querySelectorAll(".brand").forEach((el) => (el.textContent = shopName));
  $("catalogNote").textContent = `เลือกได้สูงสุด ${maxItems} ขวดต่อครั้ง`;
  limitNote.textContent = `ครบ ${maxItems} ขวดแล้ว`;
}

// ช่องทางติดต่อร้าน (ตั้งในหลังบ้าน A6): แสดงท้ายหัวหน้าเลือกน้ำ + หน้า ⑤ หมดเวลา + ⑦ ผิดพลาด
// ยังไม่ได้ตั้ง → ใช้ข้อความเดิม "กรุณาติดต่อเจ้าของร้าน"
function renderContact(s) {
  const text = (s.contact_text || "").trim();
  const lineId = (s.line_id || "").trim();
  const qr = s.line_qr || "";
  const has = Boolean(text || lineId || qr);
  const lineLabel = lineId ? (lineId.startsWith("@") ? `LINE: ${lineId}` : `LINE ID: ${lineId}`) : "";

  document.querySelectorAll("[data-contact-lead]").forEach((p) => {
    p.dataset.contactDefault ??= p.textContent;
    p.textContent = has ? p.dataset.contactLead : p.dataset.contactDefault;
  });

  document.querySelectorAll(".contact-box").forEach((box) => {
    box.hidden = !has;
    box.replaceChildren();
    if (!has) return;
    if (qr) {
      const img = document.createElement("img");
      img.className = "contact-qr";
      img.src = qr;
      img.alt = "QR เพิ่มเพื่อน LINE ของร้าน";
      img.draggable = false;
      img.onerror = () => img.remove();
      box.append(img);
    }
    const info = document.createElement("div");
    info.className = "contact-info";
    if (text) {
      const t = document.createElement("span");
      t.className = "contact-text";
      t.textContent = text;
      info.append(t);
    }
    if (lineLabel) {
      const l = document.createElement("strong");
      l.className = "contact-line";
      l.textContent = lineLabel;
      info.append(l);
    }
    if (qr) {
      const hint = document.createElement("span");
      hint.className = "contact-hint";
      hint.textContent = "สแกน QR เพื่อเพิ่มเพื่อน";
      info.append(hint);
    }
    box.append(info);
  });

  const help = $("catalogHelp");
  help.hidden = !(lineLabel || text);
  help.textContent = lineLabel ? `มีปัญหา ติดต่อร้าน ${lineLabel}` : `มีปัญหา: ${text}`;
}

async function loadDrinks() {
  await loadSettings();
  try {
    const all = await apiListDrinks();
    // แสดงเฉพาะน้ำที่เปิดขาย เรียงตามลำดับที่ตั้งในหลังบ้าน
    drinks = all
      .filter((d) => d.is_active !== false)
      .sort((a, b) => (a.sort_order ?? a.id) - (b.sort_order ?? b.id));
    pruneCart();
    setOffline(false);
    renderCards();
    render();
  } catch (err) {
    console.error("โหลดรายการน้ำไม่สำเร็จ:", err);
    setOffline(true);
  }
}

// ตู้ยังไม่พร้อม: ซ่อนการ์ดน้ำ ล้างตะกร้า ปิดตะกร้า แล้วลองโหลดใหม่เองเรื่อย ๆ จนสำเร็จ
function setOffline(on) {
  const kiosk = document.querySelector(".kiosk");
  kiosk.classList.toggle("is-offline", on);
  $("loadError").hidden = !on;
  document.querySelector(".cart").inert = on;
  clearTimeout(retryTimer);
  retryTimer = null;
  if (on) {
    drinks = [];
    cart.clear();
    grid.replaceChildren();
    payMessage.textContent = "";
    render();
    cartEmpty.textContent = "ยังไม่พร้อมใช้งาน";
    retryTimer = setTimeout(() => {
      if (view === "select") loadDrinks();
    }, RETRY_MS);
  } else {
    cartEmpty.textContent = "ยังไม่ได้เลือกน้ำ";
  }
}

// ข้อมูลน้ำเปลี่ยน (เช่น เจ้าของร้านแก้ในหลังบ้าน): ตัดของในตะกร้าที่เกินสต็อกหรือถูกปิดขายออก
function pruneCart() {
  for (const [id, qty] of cart) {
    const d = findDrink(id);
    if (!d || d.stock <= 0) cart.delete(id);
    else if (qty > d.stock) cart.set(id, d.stock);
  }
  // หลังบ้านลดจำนวนขวดสูงสุด: ตัดจากรายการที่เพิ่มล่าสุดก่อน
  while (totalCount() > maxItems) {
    const [lastId, qty] = [...cart].pop();
    if (qty > 1) cart.set(lastId, qty - 1);
    else cart.delete(lastId);
  }
}

// โหมดจำลอง: หน้า admin แก้ข้อมูลในแท็บอื่น → หน้าตู้โหลดใหม่ทันทีถ้าอยู่หน้าเลือกน้ำ
// (หน้าอื่นจะได้ข้อมูลใหม่ตอนกลับหน้าแรกอยู่แล้ว)
window.addEventListener("storage", (e) => {
  const watched = e.key === MockStore.KEY || e.key === MockStore.SETTINGS_KEY;
  if (USE_MOCK && watched && view === "select") loadDrinks();
});

function renderCards() {
  grid.innerHTML = "";
  for (const d of drinks) {
    const card = template.content.firstElementChild.cloneNode(true);
    card.dataset.id = d.id;

    const image = card.querySelector(".drink-image");
    if (d.image_url) {
      const img = document.createElement("img");
      img.src = d.image_url;
      img.alt = "";
      img.draggable = false;
      img.onerror = () => { image.innerHTML = BOTTLE_ICON; };
      image.appendChild(img);
    } else {
      image.innerHTML = BOTTLE_ICON;
    }

    card.querySelector(".drink-name").textContent = d.name;
    card.querySelector(".drink-size").textContent = `${d.size_ml} มล.`;
    card.querySelector(".drink-price").textContent = baht(d.price);
    card.querySelector(".minus-button").setAttribute("aria-label", `ลดจำนวน ${d.name}`);
    card.querySelector(".plus-button").setAttribute("aria-label", `เพิ่มจำนวน ${d.name}`);

    if (d.stock <= 0) {
      card.classList.add("is-sold-out");
      card.querySelector(".sold-out-pill").hidden = false;
      card.querySelectorAll(".qty-button").forEach((b) => (b.disabled = true));
    }
    grid.appendChild(card);
  }
}

// รายการในตะกร้าเป็น <li> (ใช้ทั้งในแผงตะกร้าและหน้ายืนยัน)
function cartLineItems() {
  const items = [];
  for (const d of drinks) {
    const qty = cart.get(d.id);
    if (qty) items.push(lineItem(d.name, d.price, qty));
  }
  return items;
}

function lineItem(name, price, quantity) {
  const li = document.createElement("li");
  li.innerHTML = `<span>${escapeHtml(name)} <span class="line-qty">× ${quantity}</span></span>
                  <span class="line-total">${baht(price * quantity)}</span>`;
  return li;
}

function render() {
  const count = totalCount();
  const full = count >= maxItems;

  for (const card of grid.children) {
    const d = findDrink(Number(card.dataset.id));
    if (d.stock <= 0) continue;
    const qty = cart.get(d.id) || 0;
    card.querySelector(".quantity-value").textContent = qty;
    card.classList.toggle("is-selected", qty > 0);
    card.querySelector(".minus-button").disabled = qty === 0;
    card.querySelector(".plus-button").disabled = full || qty >= d.stock;
  }

  cartLines.replaceChildren(...cartLineItems());
  cartEmpty.hidden = count > 0;
  cartLines.hidden = count === 0;

  countPill.textContent = `${count} / ${maxItems}`;
  countMini.textContent = `${count} / ${maxItems} ขวด`;
  limitNote.hidden = !full;
  totalValue.textContent = baht(totalPrice());
  payButton.classList.toggle("is-empty", count === 0);
  clearButton.disabled = count === 0;
  if (count > 0) payMessage.textContent = "";
}

grid.addEventListener("click", (e) => {
  const btn = e.target.closest(".qty-button");
  if (!btn || btn.disabled) return;
  const id = Number(btn.closest(".drink-card").dataset.id);
  const d = findDrink(id);
  const step = Number(btn.dataset.step);
  const next = (cart.get(id) || 0) + step;

  // ตรวจกฎซ้ำอีกชั้น เผื่อปุ่มยังไม่ทัน disable
  if (next < 0 || next > d.stock) return;
  if (step > 0 && totalCount() >= maxItems) return;

  if (next === 0) cart.delete(id);
  else cart.set(id, next);
  render();
});

clearButton.addEventListener("click", () => {
  cart.clear();
  payMessage.textContent = "";
  render();
});

payButton.addEventListener("click", () => {
  if (totalCount() === 0) {
    payMessage.textContent = "เลือกน้ำอย่างน้อย 1 ขวด";
    return;
  }
  goToConfirm();
});

/* =========================================================
   ② ยืนยันรายการ
   ========================================================= */
function goToConfirm() {
  $("confirmLines").replaceChildren(...cartLineItems());
  $("confirmCount").textContent = `(${totalCount()} ขวด)`;
  $("confirmTotal").textContent = baht(totalPrice());
  $("confirmPay").disabled = false;
  showView("confirm");
}

$("confirmEdit").addEventListener("click", () => showView("select"));

$("confirmCancel").addEventListener("click", () => {
  // ยังไม่ได้สร้างบิล จึงไม่ต้องแจ้ง backend
  showStatusScreen("cancelled", CANCELLED_RETURN_S);
});

$("confirmPay").addEventListener("click", startPayment);

/* =========================================================
   ③ ชำระเงิน
   ========================================================= */
async function startPayment() {
  const btn = $("confirmPay");
  btn.disabled = true; // กันกดซ้ำ ระหว่างรอ backend สร้างบิล
  const items = [...cart].map(([drink_id, quantity]) => ({ drink_id, quantity }));

  try {
    currentOrder = await apiCreateOrder(items);
  } catch (err) {
    console.error("สร้างคำสั่งซื้อไม่สำเร็จ:", err);
    showError();
    return;
  }

  $("payAmount").textContent = baht(currentOrder.total);
  $("payOrderId").textContent = `#${currentOrder.id}`;
  $("payCancel").disabled = false;
  renderQr(currentOrder);
  updateTimer();
  showView("pay");

  tickTimer = setInterval(updateTimer, 250);
  pollTimer = setInterval(checkPayment, POLL_MS);
}

function secondsLeft() {
  return Math.max(0, Math.ceil((currentOrder.expiresAt - Date.now()) / 1000));
}

function updateTimer() {
  if (!currentOrder) return;
  const s = secondsLeft();
  const timer = $("payTimer");
  timer.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  const low = s <= WARN_AT_S;
  timer.classList.toggle("is-low", low);
  $("payWarn").textContent = low ? "ใกล้หมดเวลา กรุณาชำระเงิน" : "";
  if (s === 0) checkPayment(); // หมดเวลาแล้ว ถาม backend อีกครั้งก่อนตัดสิน
}

let checking = false;
async function checkPayment() {
  if (!currentOrder || checking) return;
  checking = true;
  const orderId = currentOrder.id;
  try {
    const { status, receipt } = await apiGetOrder(orderId);
    if (!currentOrder || currentOrder.id !== orderId) return; // ออกจากหน้านี้ไปแล้ว
    if (status === "paid") handlePaid(receipt);
    else if (status === "expired" || secondsLeft() === 0) handleExpired();
    else if (status === "cancelled") backToStart();
  } catch (err) {
    console.warn("เช็กสถานะการชำระเงินไม่สำเร็จ (จะลองใหม่):", err);
  } finally {
    checking = false;
  }
}

function handleExpired() {
  showStatusScreen("expired", EXPIRED_RETURN_S);
}

$("payCancel").addEventListener("click", async () => {
  if (!currentOrder) return;
  $("payCancel").disabled = true;
  const id = currentOrder.id;
  stopPaymentTimers();
  try {
    await apiCancelOrder(id);
  } catch (err) {
    console.error("ยกเลิกคำสั่งซื้อไม่สำเร็จ:", err);
  }
  showStatusScreen("cancelled", CANCELLED_RETURN_S);
});

// QR: ใช้รูปจาก backend ถ้ามี / โหมดจำลองวาดลาย QR ตัวอย่าง (สแกนไม่ได้)
function renderQr(order) {
  const box = $("qrBox");
  if (order.qr_url) {
    const img = document.createElement("img");
    img.src = order.qr_url;
    img.alt = "QR พร้อมเพย์สำหรับชำระเงิน";
    img.draggable = false;
    box.replaceChildren(img);
    $("qrDemoNote").hidden = true;
    return;
  }
  box.innerHTML = fakeQrSvg(order.id);
  $("qrDemoNote").hidden = false;
}

function fakeQrSvg(seed) {
  const N = 25;
  let s = seed * 7919;
  const rand = () => ((s = (s * 9301 + 49297) % 233280) / 233280);
  const finder = (x, y) => {
    for (const [fx, fy] of [[0, 0], [N - 7, 0], [0, N - 7]]) {
      const a = x - fx, b = y - fy;
      if (a >= 0 && a < 7 && b >= 0 && b < 7)
        return a === 0 || a === 6 || b === 0 || b === 6 || (a >= 2 && a <= 4 && b >= 2 && b <= 4);
    }
    return null;
  };
  let rects = "";
  for (let y = 0; y < N; y++) {
    for (let x = 0; x < N; x++) {
      const f = finder(x, y);
      const on = f === null ? rand() > 0.5 : f;
      if (on) rects += `<rect x="${x}" y="${y}" width="1" height="1"/>`;
    }
  }
  return `<svg viewBox="0 0 ${N} ${N}" shape-rendering="crispEdges" fill="#0B0F14" aria-label="QR ตัวอย่าง">${rects}</svg>`;
}

/* =========================================================
   ④ สำเร็จ
   ========================================================= */
function handlePaid(receipt) {
  // ประตูปลดล็อกเป็นหน้าที่ของ backend (GPIO) เมื่อยืนยันว่าเงินเข้าแล้ว
  renderReceipt(receipt);
  showStatusScreen("success", receipt ? RECEIPT_RETURN_S : SUCCESS_RETURN_S);
}

// บิลพร้อม QR รับใบเสร็จทาง Telegram; ไม่มี receipt (ร้านไม่ได้เปิดบอท / เน็ตล่ม) = หน้าสำเร็จแบบเดิม
function renderReceipt(receipt) {
  $("receipt").hidden = $("receiptDone").hidden = !receipt;
  $("successIcon").hidden = Boolean(receipt); // เว้นที่ให้บิล
  if (!receipt) return;
  $("receiptOrderId").textContent = `#${currentOrder.id}`;
  // ราคาจาก server ไม่ใช่จากตะกร้า: ร้านแก้ราคาตอนหน้านี้เปิดค้าง บิลก็ยังบวกตรงกับยอดที่จ่าย
  $("receiptLines").replaceChildren(...receipt.items.map((i) => lineItem(i.name, i.price, i.quantity)));
  $("receiptTotal").textContent = baht(receipt.total);
  $("receiptQr").src = receipt.qr_url;
}

// รูป QR โหลดไม่ได้ (บอทเพิ่งหลุดพอดี): ซ่อนบิล ไม่ให้ลูกค้าเห็นรูปแตก
$("receiptQr").addEventListener("error", () => {
  $("receipt").hidden = true;
  $("successIcon").hidden = false;
});

/* =========================================================
   ส่วนกลาง
   ========================================================= */
function showToast(text) {
  toast.textContent = text;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toast.hidden = true), TOAST_MS);
}

// ไม่มีคนใช้นาน: หน้า ① ล้างตะกร้า / หน้า ② และ ⑦ กลับหน้าแรก
// (หน้า ③ มีเวลานับถอยหลังของตัวเอง, หน้า ④ ⑤ ⑥ กลับเองอยู่แล้ว)
function resetIdleTimer() {
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => {
    if (view === "select" && totalCount() > 0) {
      cart.clear();
      payMessage.textContent = "";
      render();
    } else if (view === "confirm" || view === "error") {
      backToStart();
    }
  }, IDLE_RESET_MS);
}
["mousemove", "mousedown", "wheel", "keydown", "touchstart"].forEach((ev) =>
  document.addEventListener(ev, resetIdleTimer, { passive: true })
);

// ความปลอดภัยของตู้ kiosk
document.addEventListener("contextmenu", (e) => e.preventDefault()); // ปิดคลิกขวา
document.addEventListener("dragstart", (e) => e.preventDefault());   // ห้ามลากรูป
document.addEventListener("selectstart", (e) => e.preventDefault()); // ห้ามเลือกข้อความ

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
  );
}

// ---------- โหมดทดสอบ: เปิดด้วย index.html?demo=1 (ใช้ได้เฉพาะ USE_MOCK) ----------
if (USE_MOCK && new URLSearchParams(location.search).has("demo")) {
  $("demoPanel").hidden = false;
  $("demoPanel").addEventListener("click", (e) => {
    const action = e.target.dataset.demo;
    if (action === "server-error") {
      mock.failNext = true;
      showToast("ครั้งถัดไปที่กด \"ไปหน้าชำระเงิน\" จะจำลองว่าระบบขัดข้อง");
      return;
    }
    if (!action || view !== "pay" || !currentOrder) return;
    const m = mock.orders.get(currentOrder.id);
    if (action === "paid") m.status = "paid";
    if (action === "one-minute") currentOrder.expiresAt = Date.now() + 61 * 1000;
    if (action === "expire") currentOrder.expiresAt = Date.now();
    m.order.expiresAt = currentOrder.expiresAt;
    checkPayment();
    updateTimer();
  });
}

loadDrinks();
showView("select");
