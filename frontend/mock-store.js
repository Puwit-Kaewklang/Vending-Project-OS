/* =========================================================
   ChillSip — ข้อมูลจำลองที่ใช้ร่วมกัน (ใช้เมื่อ USE_MOCK = true เท่านั้น)

   เก็บรายการน้ำ ค่าตั้งร้าน และบิลไว้ใน localStorage ของเบราว์เซอร์ หน้าตู้ลูกค้ากับหน้า admin
   จึงเห็นข้อมูลชุดเดียวกัน: แก้ราคา/สต็อก/ปิดขายในหน้า admin แล้วหน้าตู้เปลี่ยนตาม
   ซื้อบนตู้แล้วบิลไปโผล่ในหน้าประวัติการขาย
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
    // ช่องทางติดต่อร้าน (แสดงบนตู้) ว่าง = ตู้ใช้ข้อความ "กรุณาติดต่อเจ้าของร้าน"
    contact_text: "",
    line_id: "",
    line_qr: null, // รูป QR เพิ่มเพื่อน LINE แบบ data URL (PNG) หรือ null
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

  // ---------- บิล (A4 ประวัติการขาย) ----------
  // รูปแบบบิล: { id, created_at, expires_at, paid_at, status, total,
  //              items: [{ drink_id, name, price, quantity }],
  //              resolution: null | { action: "refund" | "gave_drinks", note, resolved_at } }
  // status = pending | paid | paid_late | expired | cancelled
  const ORDERS_KEY = "chillsip.mock.orders.v1";

  function readOrders() {
    try {
      const raw = localStorage.getItem(ORDERS_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function writeOrders(orders) {
    localStorage.setItem(ORDERS_KEY, JSON.stringify(orders));
  }

  // บิลตัวอย่างย้อนหลัง 30 วัน สุ่มแบบกำหนดผลได้ (เปิดกี่ครั้งก็ได้ชุดเดิม เทียบกับวันที่สร้าง)
  async function seedOrders() {
    const drinks = read() || (await seed());
    let s = 20261215;
    const rand = () => ((s = (s * 1103515245 + 12345) % 2147483648) / 2147483648);
    const pick = (arr) => arr[Math.floor(rand() * arr.length)];
    const day = 24 * 3600 * 1000;
    const timeoutMs = readSettings().payment_timeout_min * 60 * 1000;
    const today = new Date();
    today.setHours(0, 0, 0, 0);

    const orders = [];
    for (let d = 29; d >= 0; d--) {
      const count = d === 0 ? 6 : 3 + Math.floor(rand() * 5);
      const times = Array.from({ length: count }, () => 7 * 3600e3 + rand() * 15 * 3600e3).sort((a, b) => a - b);
      for (const t of times) {
        const created = today.getTime() - d * day + Math.round(t);
        if (created > Date.now()) continue; // ไม่สร้างบิลในอนาคตของวันนี้
        const kinds = 1 + Math.floor(rand() * 3);
        const items = [];
        for (let k = 0; k < kinds; k++) {
          const dr = pick(drinks);
          if (items.some((i) => i.drink_id === dr.id)) continue;
          items.push({ drink_id: dr.id, name: dr.name, price: dr.price, quantity: 1 + Math.floor(rand() * 3) });
        }
        const r = rand();
        const status = r < 0.8 ? "paid" : r < 0.88 ? "expired" : r < 0.96 ? "cancelled" : "paid_late";
        orders.push({
          id: 0,
          created_at: new Date(created).toISOString(),
          expires_at: new Date(created + timeoutMs).toISOString(),
          paid_at: status === "paid" ? new Date(created + 20e3 + rand() * 120e3).toISOString()
            : status === "paid_late" ? new Date(created + timeoutMs + 30e3 + rand() * 90e3).toISOString()
            : null,
          status,
          total: items.reduce((sum, i) => sum + i.price * i.quantity, 0),
          items,
          resolution: null,
        });
      }
    }

    // ให้มีบิลจ่ายช้ารอจัดการอย่างน้อย 2 ใบ (เมื่อวาน + วันนี้) และใบเก่าที่จัดการแล้ว
    const late = orders.filter((o) => o.status === "paid_late");
    late.forEach((o, i) => {
      if (i < late.length - 2) {
        o.resolution = {
          action: i % 2 ? "gave_drinks" : "refund",
          note: i % 2 ? "เจ้าของเปิดตู้ให้หยิบเอง" : "โอนคืนทาง PromptPay",
          resolved_at: new Date(Date.parse(o.paid_at) + 3600e3).toISOString(),
        };
      }
    });
    for (const back of [1, 0]) {
      const o = orders.filter((x) => x.status === "paid" && Date.parse(x.created_at) >= today.getTime() - back * day).pop();
      if (o && late.filter((x) => !x.resolution).length < 2) {
        o.status = "paid_late";
        o.paid_at = new Date(Date.parse(o.expires_at) + 45e3).toISOString();
        late.push(o);
      }
    }

    orders.forEach((o, i) => (o.id = 1001 + i));
    writeOrders(orders);
    return orders;
  }

  return {
    KEY,
    SETTINGS_KEY,
    ORDERS_KEY,

    /** บิลทั้งหมด (เรียงจากเก่าไปใหม่) */
    async getOrders() {
      return readOrders() || seedOrders();
    },

    /** เลขบิลถัดไป */
    async nextOrderId() {
      const orders = await this.getOrders();
      return Math.max(1000, ...orders.map((o) => o.id)) + 1;
    },

    /** เพิ่มบิลใหม่ หรือแก้บิลเดิม (เทียบด้วย id) */
    async saveOrder(order) {
      const orders = await this.getOrders();
      const i = orders.findIndex((o) => o.id === order.id);
      if (i >= 0) orders[i] = { ...orders[i], ...order };
      else orders.push(order);
      writeOrders(orders);
      return i >= 0 ? orders[i] : order;
    },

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

    /** ล้างข้อมูลจำลองทั้งหมด กลับไปใช้ค่าเริ่มต้น (drinks.json + ตั้งค่าร้าน + บิลตัวอย่าง) */
    async reset() {
      localStorage.removeItem(KEY);
      localStorage.removeItem(SETTINGS_KEY);
      localStorage.removeItem(ORDERS_KEY);
      const drinks = await seed();
      await seedOrders();
      return drinks;
    },
  };
})();
