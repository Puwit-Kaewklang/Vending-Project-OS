/* =========================================================
   ChillSip — หลังบ้าน: A3 จัดการน้ำ (Vanilla JS)
   ========================================================= */

// ---------- ตั้งค่า ----------
// USE_MOCK = true  → แก้ข้อมูลจำลองใน mock-store.js (หน้าตู้เห็นผลทันที)
// USE_MOCK = false → เรียก API ของ Flask (ดูส่วน "API" ด้านล่าง)
const USE_MOCK = true;

const LOW_STOCK = 3;          // สต็อก 1–3 = "ใกล้หมด"
const STOCK_SAVE_DELAY = 600; // หยุดกด −/+ แล้ว 0.6 วินาทีจึงบันทึก
const TOAST_MS = 2500;

const LIMITS = {
  name: 40,
  size_ml: [1, 9999],
  price: [1, 999],
  stock: [0, 999],
};

// ---------- สถานะ ----------
let drinks = [];        // ทุกรายการ รวมที่ปิดขาย เรียงตาม sort_order
let filter = "all";
let editingId = null;   // null = เพิ่มน้ำใหม่
const stockTimers = new Map();
let toastTimer = null;

// ---------- อ้างอิง element ----------
const $ = (id) => document.getElementById(id);
const rows = $("drinkRows");
const rowTemplate = $("rowTemplate");
const drinkDialog = $("drinkDialog");
const drinkForm = $("drinkForm");
const confirmDialog = $("confirmDialog");
const toast = $("toast");

const BOTTLE_ICON = `
  <svg class="bottle-icon" viewBox="0 0 48 72" aria-hidden="true">
    <rect x="17" y="2" width="14" height="7" rx="2" fill="currentColor"/>
    <path d="M19 9h10v6c0 2 7 5 7 12v35a6 6 0 0 1-6 6H18a6 6 0 0 1-6-6V27c0-7 7-10 7-12z"
          fill="none" stroke="currentColor" stroke-width="3.5" stroke-linejoin="round"/>
    <path d="M14 40h20v21a4 4 0 0 1-4 4H18a4 4 0 0 1-4-4z" fill="currentColor" opacity="0.18"/>
  </svg>`;

/* =========================================================
   API — จุดเชื่อมกับ backend (Flask)
   รูปแบบที่หน้า admin คาดหวัง (ต้องตกลงกับเพื่อนที่ทำ backend):
     GET  /api/admin/drinks        ตอบ: [{ id, name, size_ml, price, image_url, stock, is_active, sort_order }]
                                   (รวมน้ำที่ปิดขาย)
     POST /api/admin/drinks        body: { name, size_ml, price, stock }      ตอบ: drink ที่สร้าง
     PUT  /api/admin/drinks/<id>   body: ฟิลด์ที่เปลี่ยน เช่น { stock } หรือ { is_active }
                                   ตอบ: drink หลังแก้
     PUT  /api/admin/drinks/order  body: { ids: [3, 1, 2, ...] }  ลำดับใหม่ทั้งชุด
   ========================================================= */
async function apiListDrinks() {
  if (USE_MOCK) return structuredClone(await MockStore.getDrinks());
  return request("GET", "/api/admin/drinks");
}

async function apiCreateDrink(data) {
  if (USE_MOCK) {
    const all = await MockStore.getDrinks();
    const drink = {
      id: Math.max(0, ...all.map((d) => d.id)) + 1,
      image_url: "",
      is_active: true,
      sort_order: Math.max(0, ...all.map((d) => d.sort_order)) + 1,
      ...data,
    };
    MockStore.saveDrinks([...all, drink]);
    return structuredClone(drink);
  }
  return request("POST", "/api/admin/drinks", data);
}

async function apiUpdateDrink(id, patch) {
  if (USE_MOCK) {
    const all = await MockStore.getDrinks();
    const d = all.find((x) => x.id === id);
    if (!d) throw new Error("NOT_FOUND");
    Object.assign(d, patch);
    MockStore.saveDrinks(all);
    return structuredClone(d);
  }
  return request("PUT", `/api/admin/drinks/${id}`, patch);
}

async function apiSaveOrder(ids) {
  if (USE_MOCK) {
    const all = await MockStore.getDrinks();
    ids.forEach((id, i) => {
      const d = all.find((x) => x.id === id);
      if (d) d.sort_order = i + 1;
    });
    MockStore.saveDrinks(all);
    return;
  }
  return request("PUT", "/api/admin/drinks/order", { ids });
}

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
   โหลด + แสดงตาราง
   ========================================================= */
async function loadDrinks() {
  try {
    drinks = (await apiListDrinks()).sort((a, b) => a.sort_order - b.sort_order);
    $("loadError").hidden = true;
  } catch (err) {
    console.error("โหลดรายการน้ำไม่สำเร็จ:", err);
    drinks = [];
    $("loadError").hidden = false;
  }
  render();
}

const isLow = (d) => d.stock > 0 && d.stock <= LOW_STOCK;
const FILTERS = {
  all: () => true,
  active: (d) => d.is_active,
  inactive: (d) => !d.is_active,
  low: (d) => isLow(d),
  out: (d) => d.stock === 0,
};

function render() {
  // ตัวเลขบนป้ายตัวกรอง
  document.querySelectorAll(".filter-chip").forEach((chip) => {
    const f = chip.dataset.filter;
    chip.querySelector(".chip-count").textContent = drinks.filter(FILTERS[f]).length;
    chip.classList.toggle("is-active", f === filter);
    chip.setAttribute("aria-selected", f === filter);
  });

  const list = drinks.filter(FILTERS[filter]);
  const canReorder = filter === "all";
  rows.replaceChildren(...list.map((d, i) => buildRow(d, i, list.length, canReorder)));

  $("tableEmpty").hidden = list.length > 0 || !$("loadError").hidden;
  $("orderHint").hidden = canReorder || list.length === 0;
}

function buildRow(d, index, total, canReorder) {
  const tr = rowTemplate.content.firstElementChild.cloneNode(true);
  tr.dataset.id = d.id;
  tr.classList.toggle("is-inactive", !d.is_active);
  tr.classList.toggle("is-out", d.stock === 0);

  // ลำดับ
  const [up, down] = tr.querySelectorAll(".order-buttons button");
  up.disabled = !canReorder || index === 0;
  down.disabled = !canReorder || index === total - 1;
  up.setAttribute("aria-label", `เลื่อน ${d.name} ขึ้น`);
  down.setAttribute("aria-label", `เลื่อน ${d.name} ลง`);

  // รูป
  const thumb = tr.querySelector(".thumb");
  if (d.image_url) {
    const img = document.createElement("img");
    img.src = d.image_url;
    img.alt = "";
    img.onerror = () => { thumb.innerHTML = BOTTLE_ICON; };
    thumb.appendChild(img);
  } else {
    thumb.innerHTML = BOTTLE_ICON;
  }

  // ชื่อ + ป้ายสถานะ
  tr.querySelector(".drink-name").textContent = d.name;
  tr.querySelector(".drink-size").textContent = `${d.size_ml} มล.`;
  tr.querySelector(".drink-price").textContent = `${d.price} บาท`;
  const badge = tr.querySelector(".badge");
  const status = !d.is_active ? ["is-off", "ปิดขาย"]
    : d.stock === 0 ? ["is-out", "หมด"]
    : isLow(d) ? ["is-low", "ใกล้หมด"]
    : null;
  if (status) {
    badge.hidden = false;
    badge.classList.add(status[0]);
    badge.textContent = status[1];
  }

  // สต็อก
  const input = tr.querySelector(".stock-input");
  input.value = d.stock;
  input.setAttribute("aria-label", `สต็อก ${d.name}`);
  tr.querySelector('[data-action="stock-down"]').disabled = d.stock <= LIMITS.stock[0];
  tr.querySelector('[data-action="stock-up"]').disabled = d.stock >= LIMITS.stock[1];

  // เปิด/ปิดขาย
  const sw = tr.querySelector(".switch");
  sw.setAttribute("aria-checked", d.is_active);
  sw.setAttribute("aria-label", `${d.is_active ? "ปิดขาย" : "เปิดขาย"} ${d.name}`);

  tr.querySelector(".edit-button").setAttribute("aria-label", `แก้ไข ${d.name}`);
  return tr;
}

const findDrink = (id) => drinks.find((d) => d.id === id);

/* =========================================================
   การกดในตาราง
   ========================================================= */
rows.addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-action]");
  if (!btn || btn.disabled) return;
  const id = Number(btn.closest("tr").dataset.id);
  const action = btn.dataset.action;

  if (action === "stock-up") changeStock(id, findDrink(id).stock + 1);
  if (action === "stock-down") changeStock(id, findDrink(id).stock - 1);
  if (action === "toggle") toggleActive(id);
  if (action === "edit") openDialog(id);
  if (action === "up") move(id, -1);
  if (action === "down") move(id, +1);
});

// พิมพ์จำนวนสต็อกเอง: บันทึกเมื่อกด Enter หรือออกจากช่อง
rows.addEventListener("change", (e) => {
  if (!e.target.classList.contains("stock-input")) return;
  const id = Number(e.target.closest("tr").dataset.id);
  const n = Number(e.target.value);
  if (!isIntIn(n, LIMITS.stock)) {
    e.target.classList.add("is-invalid");
    showToast(`สต็อกต้องเป็นจำนวนเต็ม ${LIMITS.stock[0]}–${LIMITS.stock[1]}`);
    e.target.value = findDrink(id).stock;
    setTimeout(() => e.target.classList.remove("is-invalid"), 1200);
    return;
  }
  changeStock(id, n, 0);
});
rows.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.classList.contains("stock-input")) e.target.blur();
});

/* ---------- สต็อก: แสดงผลทันที บันทึกเมื่อหยุดกด ---------- */
function changeStock(id, value, delay = STOCK_SAVE_DELAY) {
  const d = findDrink(id);
  const next = Math.min(LIMITS.stock[1], Math.max(LIMITS.stock[0], value));
  if (!stockTimers.has(id)) stockTimers.set(id, { from: d.stock, timer: null });
  d.stock = next;
  render();

  const pending = stockTimers.get(id);
  clearTimeout(pending.timer);
  pending.timer = setTimeout(async () => {
    stockTimers.delete(id);
    if (pending.from === next) return; // กดไปกลับจนเท่าเดิม ไม่ต้องบันทึก
    try {
      const saved = await apiUpdateDrink(id, { stock: next });
      Object.assign(d, saved);
      showToast(`บันทึกแล้ว: ${d.name} สต็อก ${pending.from} → ${saved.stock}`);
    } catch (err) {
      console.error("บันทึกสต็อกไม่สำเร็จ:", err);
      d.stock = pending.from;
      showToast("บันทึกสต็อกไม่สำเร็จ กรุณาลองใหม่");
    }
    render();
  }, delay);
}

/* ---------- เปิด/ปิดขาย ---------- */
async function toggleActive(id) {
  const d = findDrink(id);
  const turnOn = !d.is_active;
  if (!turnOn) {
    const ok = await confirmAction(
      `ปิดขาย ${d.name}?`,
      "ลูกค้าจะไม่เห็นน้ำนี้บนตู้ เปิดขายใหม่ได้ทุกเมื่อ",
      "ปิดขาย"
    );
    if (!ok) return;
  }
  try {
    Object.assign(d, await apiUpdateDrink(id, { is_active: turnOn }));
    showToast(turnOn ? `เปิดขาย ${d.name} แล้ว` : `ปิดขาย ${d.name} แล้ว`);
  } catch (err) {
    console.error("เปลี่ยนสถานะไม่สำเร็จ:", err);
    showToast("บันทึกไม่สำเร็จ กรุณาลองใหม่");
  }
  render();
}

/* ---------- จัดลำดับ (ใช้ได้เมื่อดู "ทั้งหมด") ---------- */
async function move(id, step) {
  const i = drinks.findIndex((d) => d.id === id);
  const j = i + step;
  if (j < 0 || j >= drinks.length) return;
  const before = drinks.slice();
  [drinks[i], drinks[j]] = [drinks[j], drinks[i]];
  drinks.forEach((d, k) => (d.sort_order = k + 1));
  render();
  try {
    await apiSaveOrder(drinks.map((d) => d.id));
  } catch (err) {
    console.error("บันทึกลำดับไม่สำเร็จ:", err);
    drinks = before;
    drinks.forEach((d, k) => (d.sort_order = k + 1));
    showToast("บันทึกลำดับไม่สำเร็จ กรุณาลองใหม่");
    render();
  }
}

/* =========================================================
   ฟอร์มเพิ่ม / แก้ไข
   ========================================================= */
$("addDrink").addEventListener("click", () => openDialog(null));
$("dialogCancel").addEventListener("click", () => drinkDialog.close());

function openDialog(id) {
  editingId = id;
  const d = id ? findDrink(id) : { name: "", size_ml: "", price: "", stock: 0 };
  $("dialogTitle").textContent = id ? `แก้ไข ${d.name}` : "เพิ่มน้ำ";
  for (const key of ["name", "size_ml", "price", "stock"]) {
    drinkForm.elements[key].value = d[key];
  }
  clearErrors();
  drinkDialog.showModal();
  drinkForm.elements.name.focus();
}

drinkForm.addEventListener("submit", async (e) => {
  e.preventDefault(); // ตรวจข้อมูลก่อน ค่อยปิดหน้าต่างเอง
  const data = readForm();
  const errors = validate(data);
  showErrors(errors);
  if (Object.keys(errors).length) return;

  const save = $("dialogSave");
  save.disabled = true;
  try {
    if (editingId) {
      const d = findDrink(editingId);
      Object.assign(d, await apiUpdateDrink(editingId, data));
      showToast(`บันทึก ${d.name} แล้ว`);
    } else {
      const d = await apiCreateDrink(data);
      drinks.push(d);
      filter = "all";
      showToast(`เพิ่ม ${d.name} แล้ว`);
    }
    drinkDialog.close();
    render();
  } catch (err) {
    console.error("บันทึกน้ำไม่สำเร็จ:", err);
    showToast("บันทึกไม่สำเร็จ กรุณาลองใหม่");
  } finally {
    save.disabled = false;
  }
});

function readForm() {
  const f = drinkForm.elements;
  return {
    name: f.name.value.trim().replace(/\s+/g, " "),
    size_ml: f.size_ml.value === "" ? NaN : Number(f.size_ml.value),
    price: f.price.value === "" ? NaN : Number(f.price.value),
    stock: f.stock.value === "" ? NaN : Number(f.stock.value),
  };
}

const isIntIn = (n, [min, max]) => Number.isInteger(n) && n >= min && n <= max;

function validate(data) {
  const errors = {};
  if (!data.name) errors.name = "กรุณาใส่ชื่อน้ำ";
  else if (data.name.length > LIMITS.name) errors.name = `ชื่อยาวได้ไม่เกิน ${LIMITS.name} ตัวอักษร`;
  else if (drinks.some((d) => d.id !== editingId && d.name.toLowerCase() === data.name.toLowerCase())) {
    errors.name = "มีน้ำชื่อนี้อยู่แล้ว";
  }
  if (!isIntIn(data.size_ml, LIMITS.size_ml)) errors.size_ml = `จำนวนเต็ม ${LIMITS.size_ml.join("–")}`;
  if (!isIntIn(data.price, LIMITS.price)) errors.price = `จำนวนเต็ม ${LIMITS.price.join("–")}`;
  if (!isIntIn(data.stock, LIMITS.stock)) errors.stock = `จำนวนเต็ม ${LIMITS.stock.join("–")}`;
  return errors;
}

function showErrors(errors) {
  for (const el of drinkForm.querySelectorAll(".field-error")) {
    const key = el.dataset.for;
    el.textContent = errors[key] || "";
    drinkForm.elements[key].classList.toggle("is-invalid", Boolean(errors[key]));
  }
  const first = Object.keys(errors)[0];
  if (first) drinkForm.elements[first].focus();
}

function clearErrors() {
  showErrors({});
}

/* =========================================================
   กล่องยืนยัน
   ========================================================= */
function confirmAction(title, text, okLabel) {
  $("confirmTitle").textContent = title;
  $("confirmText").textContent = text;
  $("confirmOk").textContent = okLabel;
  confirmDialog.returnValue = "";
  confirmDialog.showModal();
  return new Promise((resolve) => {
    confirmDialog.addEventListener("close", () => resolve(confirmDialog.returnValue === "ok"), { once: true });
  });
}

/* =========================================================
   ส่วนกลาง
   ========================================================= */
document.getElementById("filters").addEventListener("click", (e) => {
  const chip = e.target.closest(".filter-chip");
  if (!chip) return;
  filter = chip.dataset.filter;
  render();
});

// หน้า A4 / A6 ยังไม่ได้ทำ
document.querySelectorAll("[data-soon]").forEach((a) =>
  a.addEventListener("click", (e) => {
    e.preventDefault();
    showToast("หน้านี้กำลังจะมาเร็ว ๆ นี้");
  })
);

function showToast(text) {
  toast.textContent = text;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toast.hidden = true), TOAST_MS);
}

// โหมดจำลอง: ปุ่มรีเซ็ตข้อมูล + ซิงก์เมื่อหน้าตู้ขายน้ำ (ตัดสต็อก) ในแท็บอื่น
if (USE_MOCK) {
  const reset = $("resetMock");
  reset.hidden = false;
  reset.addEventListener("click", async () => {
    const ok = await confirmAction(
      "รีเซ็ตข้อมูลจำลอง?",
      "รายการน้ำ ราคา และสต็อกทั้งหมดจะกลับไปเป็นค่าเริ่มต้นจาก drinks.json",
      "รีเซ็ต"
    );
    if (!ok) return;
    await MockStore.reset();
    await loadDrinks();
    showToast("รีเซ็ตข้อมูลจำลองแล้ว");
  });

  window.addEventListener("storage", (e) => {
    if (e.key === MockStore.KEY && stockTimers.size === 0) loadDrinks();
  });
}

loadDrinks();
