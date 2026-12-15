/* =========================================================
   ChillSip — หลังบ้าน: ส่วนที่ทุกหน้าใช้ร่วมกัน
   (โหลดก่อนสคริปต์ของแต่ละหน้า: admin.js, settings.js)
   ========================================================= */

// USE_MOCK = true  → ใช้ข้อมูลจำลองใน ../mock-store.js (หน้าตู้เห็นผลทันที)
// USE_MOCK = false → เรียก API ของ Flask
const USE_MOCK = true;

const TOAST_MS = 2500;

const $ = (id) => document.getElementById(id);

async function request(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.status === 204 ? null : res.json();
}

/* =========================================================
   API ตั้งค่าร้าน (A6) — ใช้ทั้งหน้าตั้งค่าและหน้าจัดการน้ำ (เกณฑ์ใกล้หมด)
     GET /api/admin/settings  ตอบ: { shop_name, payment_timeout_min, max_items,
                                     low_stock_threshold, promptpay_masked }
                              promptpay_masked = PromptPay ID แบบปิดบางส่วน เช่น "xxx-xxx-1234"
                              (ห้ามส่งเลขเต็มมาที่หน้าเว็บ)
     PUT /api/admin/settings  body: { shop_name, payment_timeout_min, max_items, low_stock_threshold }
                              ตอบ: ค่าทั้งหมดหลังบันทึก (รูปแบบเดียวกับ GET)
                              ยังไม่รับ PromptPay ID จนกว่าจะมีระบบเข้าสู่ระบบ (A1)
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
    showToast("รีเซ็ตข้อมูลจำลองแล้ว");
  });
}
