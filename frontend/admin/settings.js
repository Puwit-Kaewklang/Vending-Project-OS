/* =========================================================
   ChillSip — หลังบ้าน: A6 ตั้งค่าร้าน (Vanilla JS)
   USE_MOCK, $, apiGetSettings, apiSaveSettings, showToast, confirmAction อยู่ใน common.js
   ========================================================= */

const FIELDS = {
  shop_name:           { type: "text", max: 30 },
  payment_timeout_min: { type: "int", range: [1, 15] },
  max_items:           { type: "int", range: [1, 20] },
  low_stock_threshold: { type: "int", range: [1, 20] },
};

const form = $("settingsForm");
const saveButton = $("saveSettings");
const discardButton = $("discardChanges");
let saved = null;   // ค่าที่บันทึกอยู่ตอนนี้ (ใช้เทียบว่ามีการแก้หรือยัง)
let saving = false;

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
  for (const key of Object.keys(FIELDS)) form.elements[key].value = s[key];
  $("promptpayMasked").textContent = s.promptpay_masked || "ยังไม่ได้ตั้งค่า";
  showErrors({}, false);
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
  return data;
}

function validate(data) {
  const errors = {};
  for (const [key, f] of Object.entries(FIELDS)) {
    const v = data[key];
    if (f.type === "text") {
      if (!v) errors[key] = "กรุณาใส่ชื่อร้าน";
      else if (v.length > f.max) errors[key] = `ยาวได้ไม่เกิน ${f.max} ตัวอักษร`;
    } else {
      const [min, max] = f.range;
      if (!(Number.isInteger(v) && v >= min && v <= max)) errors[key] = `จำนวนเต็ม ${min}–${max}`;
    }
  }
  return errors;
}

function showErrors(errors, focus = true) {
  for (const el of form.querySelectorAll(".field-error")) {
    const key = el.dataset.for;
    el.textContent = errors[key] || "";
    form.elements[key].classList.toggle("is-invalid", Boolean(errors[key]));
  }
  const first = Object.keys(errors)[0];
  if (focus && first) form.elements[first].focus();
}

/* ---------- มีการแก้หรือยัง ---------- */
function isDirty() {
  if (!saved) return false;
  return Object.keys(FIELDS).some((key) => String(form.elements[key].value).trim() !== String(saved[key]));
}

function updateDirty() {
  const dirty = isDirty();
  saveButton.disabled = !dirty || saving;
  discardButton.disabled = !dirty || saving;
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

  saving = true;
  updateDirty();
  try {
    saved = await apiSaveSettings(data);
    fillForm(saved);
    showToast("บันทึกค่าตั้งร้านแล้ว");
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

// โหมดจำลอง: รีเซ็ตแล้วโหลดใหม่ + แท็บอื่นแก้ค่า (ถ้าหน้านี้ไม่มีอะไรค้างแก้อยู่)
if (USE_MOCK) {
  window.onMockReset = loadSettings;
  window.addEventListener("storage", (e) => {
    if (e.key === MockStore.SETTINGS_KEY && !isDirty()) loadSettings();
  });
}

loadSettings();
