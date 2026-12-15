/* =========================================================
   ChillSip — ข้อมูลจำลองที่ใช้ร่วมกัน (ใช้เมื่อ USE_MOCK = true เท่านั้น)

   เก็บรายการน้ำไว้ใน localStorage ของเบราว์เซอร์ หน้าตู้ลูกค้ากับหน้า admin
   จึงเห็นข้อมูลชุดเดียวกัน: แก้ราคา/สต็อก/ปิดขายในหน้า admin แล้วหน้าตู้เปลี่ยนตาม
   ทดสอบได้โดยไม่ต้องมี backend

   เมื่อ backend พร้อม ไฟล์นี้จะไม่ถูกใช้ (ข้อมูลจริงอยู่ใน SQLite บน Pi)
   ========================================================= */

const MockStore = (() => {
  const KEY = "chillsip.mock.drinks.v1";

  // drinks.json อยู่ในโฟลเดอร์ frontend/ คำนวณ path จากที่อยู่ของไฟล์นี้
  // หน้าตู้ (/) และหน้า admin (/admin/) จึงหาไฟล์เจอทั้งคู่
  const SEED_URL = new URL("drinks.json", document.currentScript.src).href;

  function read() {
    try {
      const raw = localStorage.getItem(KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function write(drinks) {
    localStorage.setItem(KEY, JSON.stringify(drinks));
  }

  async function seed() {
    const res = await fetch(SEED_URL, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const drinks = (await res.json()).map((d, i) => ({
      is_active: true,
      sort_order: i + 1,
      ...d,
    }));
    write(drinks);
    return drinks;
  }

  // ---------- ตั้งค่าร้าน (A6) ----------
  const SETTINGS_KEY = "chillsip.mock.settings.v1";
  const DEFAULT_SETTINGS = {
    shop_name: "ChillSip",
    payment_timeout_min: 5,
    max_items: 10,
    low_stock_threshold: 3,
    // backend ส่งมาแค่แบบปิดบางส่วน ไม่ส่งเลขเต็มมาที่หน้าเว็บ
    promptpay_masked: "xxx-xxx-1234",
  };

  function readSettings() {
    try {
      const raw = localStorage.getItem(SETTINGS_KEY);
      return { ...DEFAULT_SETTINGS, ...(raw ? JSON.parse(raw) : {}) };
    } catch {
      return { ...DEFAULT_SETTINGS };
    }
  }

  return {
    KEY,
    SETTINGS_KEY,

    /** รายการน้ำทั้งหมด (รวมที่ปิดขาย) */
    async getDrinks() {
      return read() || seed();
    },

    /** บันทึกรายการน้ำทั้งชุด */
    saveDrinks(drinks) {
      write(drinks);
    },

    /** ค่าตั้งร้าน (ถ้ายังไม่เคยบันทึก ใช้ค่าเริ่มต้น) */
    getSettings() {
      return readSettings();
    },

    /** บันทึกเฉพาะฟิลด์ที่ส่งมา (promptpay_masked แก้ไม่ได้) */
    saveSettings(patch) {
      const { promptpay_masked, ...rest } = patch;
      const next = { ...readSettings(), ...rest };
      localStorage.setItem(SETTINGS_KEY, JSON.stringify(next));
      return next;
    },

    /** ล้างข้อมูลจำลองทั้งหมด กลับไปใช้ค่าเริ่มต้น (drinks.json + ตั้งค่าร้านเริ่มต้น) */
    async reset() {
      localStorage.removeItem(KEY);
      localStorage.removeItem(SETTINGS_KEY);
      return seed();
    },
  };
})();
