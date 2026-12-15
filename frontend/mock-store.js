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

  return {
    KEY,

    /** รายการน้ำทั้งหมด (รวมที่ปิดขาย) */
    async getDrinks() {
      return read() || seed();
    },

    /** บันทึกรายการน้ำทั้งชุด */
    saveDrinks(drinks) {
      write(drinks);
    },

    /** ล้างข้อมูลจำลอง กลับไปใช้ค่าเริ่มต้นจาก drinks.json */
    async reset() {
      localStorage.removeItem(KEY);
      return seed();
    },
  };
})();
