/* =========================================================
   ChillSip — หลังบ้าน: A6 ตั้งค่าร้าน (Vanilla JS)
   USE_MOCK, $, apiGetSettings, apiSaveSettings, showToast, confirmAction อยู่ใน common.js
   ========================================================= */

const LINE_ID_RE = /^@?[A-Za-z0-9._-]{3,20}$/;

// ฟิลด์ข้อความ/ตัวเลขในฟอร์ม (รูป QR จัดการแยกด้านล่าง)
const FIELDS = {
  shop_name:           { type: "text", max: 30, required: "กรุณาใส่ชื่อร้าน" },
  contact_text:        { type: "text", max: 80 },
  line_id:             { type: "text", max: 21, pattern: LINE_ID_RE,
                         patternMsg: "ใช้ได้เฉพาะ a–z 0–9 . _ - ยาว 3–20 ตัว (ขึ้นต้นด้วย @ ได้)" },
  payment_timeout_min: { type: "int", range: [1, 15] },
  max_items:           { type: "int", range: [1, 20] },
  low_stock_threshold: { type: "int", range: [1, 20] },
};

// แต่ละฟิลด์อยู่แท็บไหน (ใช้กับจุดบอกว่าแท็บมีการแก้ และพาไปแท็บที่มีช่องผิด)
const FIELD_TAB = {
  shop_name: "shop", payment_timeout_min: "shop", max_items: "shop", low_stock_threshold: "shop",
  contact_text: "contact", line_id: "contact",
};
const TABS = ["shop", "contact", "telegram"];

const QR_MAX_FILE = 5 * 1024 * 1024; // ไฟล์ต้นฉบับไม่เกิน 5 MB
const QR_SIZE = 360;                 // ย่อรูปให้ด้านยาวสุด 360px ก่อนเก็บ

const form = $("settingsForm");
const saveButton = $("saveSettings");
const discardButton = $("discardChanges");
const saveBar = $("saveBar");
let saved = null;     // ค่าที่บันทึกอยู่ตอนนี้ (ใช้เทียบว่ามีการแก้หรือยัง)
let qrDraft;          // undefined = ไม่ได้แตะรูป, null = ลบรูป, string = รูปใหม่ (data URL)
let saving = false;

/* ---------- แท็บ ----------
   จำแท็บที่เปิดไว้ใน URL (#shop / #contact / #telegram) รีเฟรชแล้วอยู่แท็บเดิม */
function showTab(name, focus = false) {
  if (!TABS.includes(name)) name = "shop";
  for (const tab of document.querySelectorAll(".settings-tab")) {
    const on = tab.dataset.tab === name;
    tab.setAttribute("aria-selected", on);
    tab.tabIndex = on ? 0 : -1;
    tab.classList.toggle("is-active", on);
    if (on && focus) tab.focus();
  }
  for (const t of TABS) $(`panel-${t}`).hidden = t !== name;
  history.replaceState(null, "", `#${name}`);
}

$("settingsTabs").addEventListener("click", (e) => {
  const tab = e.target.closest(".settings-tab");
  if (tab) showTab(tab.dataset.tab);
});

// คีย์บอร์ด: ลูกศรซ้าย/ขวา, Home, End สลับแท็บ
$("settingsTabs").addEventListener("keydown", (e) => {
  const i = TABS.indexOf(document.activeElement?.dataset?.tab);
  if (i < 0) return;
  const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: TABS.length - 1 }[e.key];
  if (next === undefined) return;
  e.preventDefault();
  showTab(TABS[(next + TABS.length) % TABS.length], true);
});

showTab(location.hash.slice(1));

/* ---------- โหลด ---------- */
async function loadSettings() {
  try {
    saved = await apiGetSettings();
    $("loadError").hidden = true;
    $("settingsBody").hidden = false;
    fillForm(saved);
  } catch (err) {
    console.error("โหลดค่าตั้งร้านไม่สำเร็จ:", err);
    $("loadError").hidden = false;
    $("settingsBody").hidden = true;
  }
  updateDirty();
}

function fillForm(s) {
  for (const key of Object.keys(FIELDS)) form.elements[key].value = s[key] ?? "";
  $("promptpayMasked").textContent = s.promptpay_masked || "ยังไม่ได้ตั้งค่า";
  qrDraft = undefined;
  showQr(s.line_qr);
  $("qrError").textContent = "";
  showErrors({}, false);
}

/* ---------- รูป QR LINE ---------- */
const currentQr = () => (qrDraft === undefined ? saved?.line_qr ?? null : qrDraft);

function showQr(src) {
  $("qrImage").hidden = !src;
  $("qrEmpty").hidden = Boolean(src);
  if (src) $("qrImage").src = src;
  else $("qrImage").removeAttribute("src");
  $("qrRemove").hidden = !src;
  $("qrPick").textContent = src ? "เปลี่ยนรูป" : "เลือกรูป";
}

$("qrFile").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = ""; // เลือกไฟล์เดิมซ้ำได้
  if (!file) return;
  $("qrError").textContent = "";
  if (!/^image\/(png|jpeg|webp)$/.test(file.type)) {
    $("qrError").textContent = "ใช้ได้เฉพาะรูป PNG, JPG หรือ WebP";
    return;
  }
  if (file.size > QR_MAX_FILE) {
    $("qrError").textContent = "รูปใหญ่เกิน 5 MB";
    return;
  }
  try {
    qrDraft = await shrinkImage(file, QR_SIZE);
    showQr(qrDraft);
    updateDirty();
  } catch (err) {
    console.error("อ่านรูปไม่สำเร็จ:", err);
    $("qrError").textContent = "เปิดรูปนี้ไม่ได้ ลองใช้รูปอื่น";
  }
});

$("qrRemove").addEventListener("click", () => {
  qrDraft = null;
  showQr(null);
  updateDirty();
});

// ย่อรูปด้วย canvas แล้วเก็บเป็น PNG (QR ต้องคมชัด จึงไม่ใช้ JPG)
async function shrinkImage(file, maxSide) {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#fff"; // รูปพื้นโปร่งใสจะได้พื้นขาว สแกนง่าย
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return canvas.toDataURL("image/png");
}

/* ---------- อ่าน + ตรวจ ---------- */
function readForm() {
  const data = {};
  for (const [key, f] of Object.entries(FIELDS)) {
    const raw = form.elements[key].value;
    data[key] = f.type === "text"
      ? raw.trim().replace(/\s+/g, " ")
      : raw === "" ? NaN : Number(raw);
  }
  // LINE ID: ไม่มีช่องว่าง เก็บตามที่พิมพ์ (ถ้าลืม @ ก็ยังใช้ได้ เป็น ID บัญชีทั่วไป)
  data.line_id = data.line_id.replace(/\s/g, "");
  return data;
}

function validate(data) {
  const errors = {};
  for (const [key, f] of Object.entries(FIELDS)) {
    const v = data[key];
    if (f.type === "text") {
      if (!v) { if (f.required) errors[key] = f.required; }
      else if (v.length > f.max) errors[key] = `ยาวได้ไม่เกิน ${f.max} ตัวอักษร`;
      else if (f.pattern && !f.pattern.test(v)) errors[key] = f.patternMsg;
    } else {
      const [min, max] = f.range;
      if (!(Number.isInteger(v) && v >= min && v <= max)) errors[key] = `จำนวนเต็ม ${min}–${max}`;
    }
  }
  return errors;
}

function showErrors(errors, focus = true) {
  for (const el of form.querySelectorAll(".field-error[data-for]")) {
    const key = el.dataset.for;
    el.textContent = errors[key] || "";
    form.elements[key].classList.toggle("is-invalid", Boolean(errors[key]));
  }
  const first = Object.keys(errors)[0];
  if (focus && first) {
    showTab(FIELD_TAB[first]); // ช่องที่ผิดอาจอยู่อีกแท็บ
    form.elements[first].focus();
  }
}

/* ---------- มีการแก้หรือยัง ---------- */
// รายชื่อสิ่งที่แก้แล้วยังไม่บันทึก (ชื่อฟิลด์ + "line_qr" ถ้าเปลี่ยนรูป)
function changedKeys() {
  if (!saved) return [];
  const keys = Object.keys(FIELDS).filter(
    (key) => String(form.elements[key].value).trim() !== String(saved[key] ?? "")
  );
  if (currentQr() !== (saved.line_qr ?? null)) keys.push("line_qr");
  return keys;
}

const isDirty = () => changedKeys().length > 0;

// แถบบันทึกด้านล่างขึ้นเฉพาะตอนมีการแก้ + จุดที่แท็บที่มีการแก้
function updateDirty() {
  const keys = changedKeys();
  const n = keys.length;
  saveBar.hidden = n === 0;
  document.body.classList.toggle("has-stock-bar", n > 0); // ยก toast ขึ้นพ้นแถบ
  $("saveBarText").textContent = `แก้ไข ${n} รายการ ยังไม่บันทึก`;
  saveButton.disabled = saving;
  discardButton.disabled = saving;
  saveButton.textContent = saving ? "กำลังบันทึก…" : "บันทึก";

  const dirtyTabs = new Set(keys.map((k) => FIELD_TAB[k] || "contact")); // line_qr อยู่แท็บติดต่อ
  for (const tab of document.querySelectorAll(".settings-tab")) {
    const dot = tab.querySelector(".tab-dot");
    if (dot) dot.hidden = !dirtyTabs.has(tab.dataset.tab);
  }
}

form.addEventListener("input", (e) => {
  // แก้ช่องไหน ล้างข้อความผิดของช่องนั้น
  const name = e.target.name;
  if (name) {
    e.target.classList.remove("is-invalid");
    const err = form.querySelector(`.field-error[data-for="${name}"]`);
    if (err) err.textContent = "";
  }
  updateDirty();
});

/* ---------- บันทึก ---------- */
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!isDirty() || saving) return;
  const data = readForm();
  const errors = validate(data);
  showErrors(errors);
  if (Object.keys(errors).length) return;
  if (qrDraft !== undefined) data.line_qr = qrDraft;

  saving = true;
  updateDirty();
  try {
    saved = await apiSaveSettings(data);
    fillForm(saved);
    showToast("บันทึกค่าตั้งร้านแล้ว");
    refreshStockBadge(); // เกณฑ์ "ใกล้หมด" อาจเปลี่ยน
  } catch (err) {
    console.error("บันทึกค่าตั้งร้านไม่สำเร็จ:", err);
    showToast("บันทึกไม่สำเร็จ กรุณาลองใหม่");
  } finally {
    saving = false;
    updateDirty();
  }
});

discardButton.addEventListener("click", () => {
  if (saved) fillForm(saved);
  updateDirty();
});

// ออกจากหน้าโดยยังไม่บันทึก: เบราว์เซอร์ถามก่อน
window.addEventListener("beforeunload", (e) => {
  if (isDirty()) e.preventDefault();
});

/* =========================================================
   แจ้งเตือนทาง Telegram: คนที่ได้รับ + QR เชื่อมคนใหม่ (มีผลทันที ไม่เกี่ยวกับปุ่มบันทึก)
     GET    /api/admin/telegram              ตอบ: { bot, owners: [{ id, name, added_at }] }  bot = null คือบอทไม่พร้อม
     POST   /api/admin/telegram/link         ตอบ: { url, qr, expires_in }  qr = รูปแบบ data URL · 503 = บอทไม่พร้อม
     DELETE /api/admin/telegram/owners/<id>
   ========================================================= */
const TELEGRAM_POLL_MS = 3000;
const fmtSince = new Intl.DateTimeFormat("th-TH", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });

let telegram = null;  // คำตอบล่าสุดของ GET /api/admin/telegram
let telegramAsk = 0;  // เลขคำขอล่าสุด: คำตอบเก่าที่มาช้าต้องไม่ทับของใหม่
let linkTimer = null;

async function loadTelegram() {
  const ask = ++telegramAsk;
  let next;
  try {
    next = USE_MOCK ? { bot: null, owners: [] } : await request("GET", "/api/admin/telegram");
  } catch {
    return; // รอบหน้าถามใหม่
  }
  if (ask !== telegramAsk || JSON.stringify(next) === JSON.stringify(telegram)) return;
  // เชื่อมซ้ำได้ id เดิมแต่เวลาใหม่ จึงเทียบทั้งสองอย่าง
  const joined = telegram && next.owners.find((o) => !telegram.owners.some((x) => x.id === o.id && x.added_at === o.added_at));
  if (joined && !$("ownerLink").hidden) {
    hideLink();
    showToast(`เชื่อมกับ ${joined.name} แล้ว`);
  }
  telegram = next;
  renderTelegram();
}

function renderTelegram() {
  const { bot, owners } = telegram;
  $("botOff").hidden = Boolean(bot);
  $("ownerAdd").hidden = !bot;
  if (!bot) hideLink();
  $("ownerEmpty").hidden = owners.length > 0 || !bot;
  $("ownerList").hidden = owners.length === 0;
  $("ownerList").replaceChildren(...owners.map((o) => {
    const li = document.createElement("li");
    li.className = "owner-row";
    li.innerHTML = `
      <div class="owner-who"><span class="owner-name"></span><span class="owner-since"></span></div>
      <button type="button" class="text-button owner-remove">เลิกแจ้ง</button>`;
    li.querySelector(".owner-name").textContent = o.name;
    li.querySelector(".owner-name").title = o.name;
    li.querySelector(".owner-since").textContent = `เชื่อมเมื่อ ${fmtSince.format(new Date(o.added_at))}`;
    const remove = li.querySelector(".owner-remove");
    remove.setAttribute("aria-label", `เลิกแจ้ง ${o.name}`);
    remove.addEventListener("click", () => removeOwner(o));
    return li;
  }));
}

function hideLink() {
  clearTimeout(linkTimer);
  $("ownerLink").hidden = true;
  $("ownerAdd").textContent = "เชื่อม Telegram";
}

$("ownerAdd").addEventListener("click", async () => {
  if (!$("ownerLink").hidden) return hideLink();
  const button = $("ownerAdd");
  button.disabled = true;
  try {
    const link = await request("POST", "/api/admin/telegram/link");
    $("ownerQr").src = link.qr;
    $("ownerOpen").href = link.url;
    $("ownerLink").hidden = false;
    button.textContent = "ซ่อน QR";
    linkTimer = setTimeout(hideLink, link.expires_in * 1000);
  } catch (err) {
    console.error("สร้าง QR เชื่อม Telegram ไม่สำเร็จ:", err);
    showToast("สร้าง QR ไม่สำเร็จ บอทอาจหลุดการเชื่อมต่อ");
  } finally {
    button.disabled = false;
  }
});

async function removeOwner(o) {
  const ok = await confirmAction(
    `เลิกแจ้ง ${o.name}?`,
    "คนนี้จะไม่ได้รับข้อความเมื่อน้ำออกจากตู้อีก เชื่อมใหม่ได้ทุกเมื่อ",
    "เลิกแจ้ง"
  );
  if (!ok) return;
  try {
    await request("DELETE", `/api/admin/telegram/owners/${o.id}`);
    showToast(`เลิกแจ้ง ${o.name} แล้ว`);
  } catch (err) {
    console.error("เลิกแจ้งเตือนไม่สำเร็จ:", err);
    showToast("เลิกแจ้งไม่สำเร็จ กรุณาลองใหม่");
  }
  loadTelegram();
}

// ถามซ้ำเรื่อย ๆ: มีคนกด Start, แท็บอื่นเลิกแจ้ง หรือบอทหลุด/กลับมา หน้านี้จะเปลี่ยนตามเอง
(async function pollTelegram() {
  if (!document.hidden) await loadTelegram();
  setTimeout(pollTelegram, TELEGRAM_POLL_MS);
})();

// โหมดจำลอง: รีเซ็ตแล้วโหลดใหม่ + แท็บอื่นแก้ค่า (ถ้าหน้านี้ไม่มีอะไรค้างแก้อยู่)
if (USE_MOCK) {
  window.onMockReset = loadSettings;
  window.addEventListener("storage", (e) => {
    if (e.key === MockStore.SETTINGS_KEY && !isDirty()) loadSettings();
  });
}

loadSettings();
