/* =========================================================
   ChillSip — หลังบ้าน: ส่วนที่ทุกหน้าใช้ร่วมกัน
   (โหลดก่อนสคริปต์ของแต่ละหน้า: admin.js, settings.js)
   ========================================================= */

// USE_MOCK = true  → ใช้ข้อมูลจำลองใน ../mock-store.js (หน้าตู้เห็นผลทันที)
// USE_MOCK = false → เรียก API ของ Flask
const USE_MOCK = false;

const TOAST_MS = 2500;

const $ = (id) => document.getElementById(id);

async function request(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  if (res.status === 401 && !USE_MOCK) {
    goToLogin();
    throw new Error("HTTP 401");
  }
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.status === 204 ? null : res.json();
}

// session หมดอายุ / ยังไม่ล็อกอิน → หน้าเข้าสู่ระบบ แล้วกลับมาหน้าเดิม
function goToLogin() {
  location.href = `login.html?next=${encodeURIComponent(location.pathname + location.search)}`;
}

/* =========================================================
   API ตั้งค่าร้าน (A6) — ใช้ทั้งหน้าตั้งค่าและหน้าจัดการน้ำ (เกณฑ์ใกล้หมด)
     GET /api/admin/settings  ตอบ: { shop_name, payment_timeout_min, max_items,
                                     low_stock_threshold, promptpay_masked,
                                     contact_text, line_id, line_qr }
                              promptpay_masked = PromptPay ID แบบปิดบางส่วน เช่น "xxx-xxx-1234"
                              (ห้ามส่งเลขเต็มมาที่หน้าเว็บ)
                              contact_text = ข้อความติดต่อ (≤ 80 ตัว), line_id = LINE ID (≤ 21 ตัว)
                              line_qr = รูป QR เพิ่มเพื่อน LINE แบบ data URL "data:image/png;base64,..."
                                        (ย่อเหลือด้านยาว ≤ 360px แล้ว) หรือ null
     PUT /api/admin/settings  body: { shop_name, payment_timeout_min, max_items, low_stock_threshold,
                                      contact_text, line_id, line_qr? }
                              line_qr: ไม่ส่ง = ไม่เปลี่ยนรูป, null = ลบรูป, data URL = รูปใหม่
                              ตอบ: ค่าทั้งหมดหลังบันทึก (รูปแบบเดียวกับ GET)
                              ไม่รับ PromptPay ID ทางนี้ (ตั้งที่ server ด้วย CHILLSIP_PROMPTPAY_ID)
   ========================================================= */
async function apiGetSettings() {
  if (USE_MOCK) return MockStore.getSettings();
  return request("GET", "/api/admin/settings");
}

async function apiSaveSettings(data) {
  if (USE_MOCK) return MockStore.saveSettings(data);
  return request("PUT", "/api/admin/settings", data);
}

/* ---------- toast ---------- */
let toastTimer = null;
function showToast(text) {
  const toast = $("toast");
  toast.textContent = text;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toast.hidden = true), TOAST_MS);
}

/* ---------- กล่องยืนยัน (#confirmDialog ในแต่ละหน้า) ---------- */
function confirmAction(title, text, okLabel) {
  const dialog = $("confirmDialog");
  $("confirmTitle").textContent = title;
  $("confirmText").textContent = text;
  $("confirmOk").textContent = okLabel;
  dialog.returnValue = "";
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"), { once: true });
  });
}

/* ---------- ตัวเลขเตือนที่เมนู (ทุกหน้า) ---------- */
function setSideCount(href, count, title) {
  const link = document.querySelector(`.side-link[href="${href}"]`);
  if (!link) return;
  let badge = link.querySelector(".side-count");
  if (!badge) {
    badge = document.createElement("span");
    badge.className = "side-count";
    link.append(badge);
  }
  badge.hidden = count === 0;
  badge.textContent = count;
  badge.title = title;
}

/* เมนู "ประวัติการขาย": บิลจ่ายช้ารอจัดการ
   ส่ง count มาได้ถ้ารู้อยู่แล้ว ไม่ส่งจะถาม API เอง
   (API: GET /api/admin/orders?status=paid_late&unresolved=1 ดูใน orders.js) */
async function refreshLateBadge(count) {
  if (count === undefined) {
    try {
      const late = USE_MOCK
        ? (await MockStore.getOrders()).filter((o) => o.status === "paid_late" && !o.resolution)
        : await request("GET", "/api/admin/orders?status=paid_late&unresolved=1");
      count = late.length;
    } catch {
      return; // โหลดไม่ได้ก็ไม่แสดงตัวเลข
    }
  }
  setSideCount("orders.html", count, `บิลจ่ายช้ารอจัดการ ${count} บิล`);
}

/* เมนู "จัดการน้ำ": น้ำที่หมด + ใกล้หมด (นับเฉพาะน้ำที่เปิดขาย)
   ส่ง drinks + lowStock มาได้ถ้ามีอยู่แล้ว ไม่ส่งจะถาม API เอง
   (API: GET /api/admin/drinks ดูใน admin.js, GET /api/admin/settings) */
async function refreshStockBadge(drinks, lowStock) {
  if (drinks === undefined) {
    try {
      const settings = await apiGetSettings();
      lowStock = settings.low_stock_threshold;
      drinks = USE_MOCK ? await MockStore.getDrinks() : await request("GET", "/api/admin/drinks");
    } catch {
      return;
    }
  }
  const active = drinks.filter((d) => d.is_active);
  const out = active.filter((d) => d.stock === 0).length;
  const low = active.filter((d) => d.stock > 0 && d.stock <= lowStock).length;
  setSideCount("./", out + low, `หมด ${out} · ใกล้หมด ${low}`);
}

if (!document.getElementById("page-orders")) refreshLateBadge();
if (!document.getElementById("page-drinks")) refreshStockBadge();

// โหมดจำลอง: หน้าตู้ขายน้ำ / แท็บอื่นแก้ข้อมูล → อัปเดตตัวเลขที่เมนู
// (หน้าจัดการน้ำ / ประวัติการขาย อัปเดตตัวเลขของตัวเองตอน render อยู่แล้ว)
if (USE_MOCK) {
  window.addEventListener("storage", (e) => {
    if (e.key === MockStore.ORDERS_KEY && !document.getElementById("page-orders")) refreshLateBadge();
    if ((e.key === MockStore.KEY || e.key === MockStore.SETTINGS_KEY) && !document.getElementById("page-drinks")) refreshStockBadge();
  });
}

/* =========================================================
   บัญชี + ปลดล็อกประตู (ท้ายเมนูซ้ายทุกหน้า)
     GET  /api/admin/me           ตอบ: { username }
     POST /api/admin/door/unlock  ตอบ: { unlocked: true } · 503 = ฮาร์ดแวร์ขัดข้อง
     POST /api/admin/logout
   ========================================================= */
async function setupAccount() {
  const foot = document.querySelector(".side-foot");
  if (!foot) return;
  const box = document.createElement("div");
  box.className = "side-account";
  box.innerHTML = `
    <span class="side-user">เข้าสู่ระบบเป็น <strong></strong></span>
    <button type="button" class="side-link side-unlock" id="unlockDoor">
      <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 7.5-2"/></svg>
      <span>ปลดล็อกประตู</span>
    </button>
    <button type="button" class="side-link" id="logout">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 4h4a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-4M10 17l5-5-5-5M15 12H4"/></svg>
      <span>ออกจากระบบ</span>
    </button>`;
  foot.append(box);

  if (USE_MOCK) {
    box.querySelector("strong").textContent = "โหมดจำลอง";
  } else {
    try {
      box.querySelector("strong").textContent = (await request("GET", "/api/admin/me")).username;
    } catch { /* 401 → request() พาไปหน้าเข้าสู่ระบบแล้ว */ }
  }

  $("unlockDoor").addEventListener("click", async () => {
    const ok = await confirmAction(
      "ปลดล็อกประตูตู้?",
      "ประตูจะล็อกเองเมื่อเปิดแล้วปิด หรือครบเวลาที่ตั้งไว้ (ค่าเริ่มต้น 60 วินาที)",
      "ปลดล็อก"
    );
    if (!ok) return;
    const button = $("unlockDoor");
    button.disabled = true;
    try {
      if (!USE_MOCK) await request("POST", "/api/admin/door/unlock");
      showToast("ปลดล็อกประตูแล้ว");
    } catch (err) {
      console.error("ปลดล็อกประตูไม่สำเร็จ:", err);
      showToast("ปลดล็อกไม่สำเร็จ ตรวจสอบตู้หรือ log ของ server");
    } finally {
      button.disabled = false;
    }
  });

  $("logout").addEventListener("click", async () => {
    if (!USE_MOCK) {
      try { await request("POST", "/api/admin/logout"); } catch { /* ออกอยู่แล้ว */ }
    }
    location.href = "login.html";
  });
}
setupAccount();

/* ---------- เมนูที่ยังไม่ได้ทำ ---------- */
document.querySelectorAll("[data-soon]").forEach((a) =>
  a.addEventListener("click", (e) => {
    e.preventDefault();
    showToast("หน้านี้กำลังจะมาเร็ว ๆ นี้");
  })
);

/* ---------- โหมดจำลอง: ปุ่มรีเซ็ตข้อมูล ----------
   แต่ละหน้ากำหนด window.onMockReset เพื่อโหลดข้อมูลใหม่หลังรีเซ็ต */
if (USE_MOCK) {
  const reset = $("resetMock");
  reset.hidden = false;
  reset.addEventListener("click", async () => {
    const ok = await confirmAction(
      "รีเซ็ตข้อมูลจำลอง?",
      "รายการน้ำ สต็อก และค่าตั้งร้านทั้งหมดจะกลับไปเป็นค่าเริ่มต้น",
      "รีเซ็ต"
    );
    if (!ok) return;
    await MockStore.reset();
    if (window.onMockReset) await window.onMockReset();
    if (!document.getElementById("page-orders")) refreshLateBadge();
    if (!document.getElementById("page-drinks")) refreshStockBadge();
    showToast("รีเซ็ตข้อมูลจำลองแล้ว");
  });
}
