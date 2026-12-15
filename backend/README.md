# ChillSip Backend

Flask + SQLite เสิร์ฟหน้าเว็บใน `frontend/` และ API ตาม [frontend/API.md](../frontend/API.md)
ออกแบบไว้ใน [docs/superpowers/specs/2026-12-15-backend-design.md](../docs/superpowers/specs/2026-12-15-backend-design.md)

## โครงสร้าง

| ไฟล์ | หน้าที่ |
|---|---|
| `__init__.py` | `create_app()` สร้างแอป เสิร์ฟหน้าเว็บ ลงทะเบียน API |
| `__main__.py` | `python -m backend` รัน server ด้วย waitress |
| `config.py` | ค่าตั้งจาก environment variable |
| `db.py`, `schema.sql` | SQLite: ตาราง, น้ำตั้งต้นจาก `frontend/drinks.json`, transaction |
| `orders.py` | กติกาบิล: สร้าง, หมดเวลา, ยกเลิก, **ยืนยันเงินเข้า**, จัดการบิลจ่ายช้า |
| `drinks.py`, `settings_store.py` | จัดการน้ำและค่าตั้งร้าน + ตรวจข้อมูล |
| `promptpay.py` | สร้าง QR PromptPay บน Pi เอง |
| `lock.py` | คุม relay + เซนเซอร์ประตู (`gpio`) หรือจำลอง (`mock`) |
| `events.py` | event log ในฐานข้อมูล (ตาราง `events`) |
| `api_kiosk.py`, `api_admin.py` | endpoint ของหน้าตู้และหลังบ้าน |

## รันบนโน้ตบุ๊ก (ไม่มี GPIO)

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt      # Windows (Linux/Mac: .venv/bin/pip)
.venv/Scripts/python -m backend                   # http://localhost:8000
```

- หน้าตู้ `http://localhost:8000/` · หลังบ้าน `http://localhost:8000/admin/`
- ประตูเป็นแบบจำลอง: การปลดล็อก/ล็อกขึ้นใน log ของ terminal
- ฐานข้อมูลอยู่ที่ `chillsip.db` (ลบทิ้งได้ถ้าอยากเริ่มใหม่ จะสร้างใหม่พร้อมน้ำตั้งต้น)

ทดสอบ: `.venv/Scripts/python -m pytest -q`

## ขั้นตอนขาย (เดโม)

1. ลูกค้าเลือกน้ำบนหน้าตู้ → กดชำระเงิน → ขึ้น QR PromptPay + นับถอยหลัง
2. เจ้าของร้านเห็นเงินเข้าแอปธนาคาร → หลังบ้าน **ประวัติการขาย** → เปิดบิล → **ยืนยันเงินเข้า**
3. ทันเวลา → บิล `paid` ตัดสต็อก ประตูปลดล็อก หน้าตู้ขึ้น "ชำระเงินสำเร็จ"
   หมดเวลาแล้ว → บิล `paid_late` ประตูไม่เปิด จัดการต่อด้วย "คืนเงินแล้ว" / "ให้น้ำแล้ว" (ให้น้ำ = ปลดล็อกหนึ่งรอบ)
4. ประตูล็อกกลับเมื่อเซนเซอร์เห็นว่าเปิดแล้วปิด หรือครบ `CHILLSIP_RELOCK_SECONDS`

## ค่าตั้ง (environment variable)

| ตัวแปร | ค่าเริ่มต้น | ความหมาย |
|---|---|---|
| `CHILLSIP_PROMPTPAY_ID` | ว่าง | เบอร์มือถือ 10 หลัก หรือเลขประจำตัว 13 หลักของร้าน ว่างในโหมด `mock` = ใช้เลขตัวอย่าง `0812345678`; โหมด `gpio` **ต้องตั้ง** ไม่งั้น server ไม่ยอมเปิด |
| `CHILLSIP_LOCK` | `mock` | `gpio` บน Pi จริง |
| `CHILLSIP_RELAY_PIN` | `17` | ขา GPIO (BCM) ของ relay |
| `CHILLSIP_DOOR_PIN` | `27` | ขา GPIO (BCM) ของ reed switch (ต่อลง GND) |
| `CHILLSIP_RELOCK_SECONDS` | `60` | ล็อกกลับเองหลังปลดล็อกกี่วินาที |
| `CHILLSIP_PAYMENT_SECRET` | ว่าง | รหัสลับของ `POST /api/orders/<id>/paid` ว่าง = ปิดช่องทางนี้ |
| `CHILLSIP_DB` | `chillsip.db` | ไฟล์ฐานข้อมูล |
| `CHILLSIP_HOST` / `CHILLSIP_PORT` | `0.0.0.0` / `8000` | ที่อยู่ server |

## ติดตั้งบน Raspberry Pi

```bash
git clone https://github.com/Puwit-Kaewklang/Vending-Project-OS.git ~/Vending-Project-OS
cd ~/Vending-Project-OS
python3 -m venv --system-site-packages .venv   # ใช้ gpiozero/lgpio ที่มากับ Pi OS
.venv/bin/pip install -r requirements-pi.txt

# เวลาต้องตรง: ทั้งการนับถอยหลังและการแบ่งวันในประวัติการขายใช้เวลา
sudo timedatectl set-timezone Asia/Bangkok
timedatectl status          # ต้องเห็น "System clock synchronized: yes"

sudo usermod -aG gpio pi    # ให้ user เข้าถึงขา GPIO ได้

# ค่าตั้งของร้าน (ไม่อยู่ใน git)
sudo tee /etc/chillsip.env <<'EOF'
CHILLSIP_LOCK=gpio
CHILLSIP_PROMPTPAY_ID=0812345678
CHILLSIP_DB=/home/pi/Vending-Project-OS/chillsip.db
EOF

sudo cp deploy/chillsip.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now chillsip
journalctl -u chillsip -f
```

อัปเดต: `git pull && sudo systemctl restart chillsip`

จอหน้าตู้: เปิด Chromium แบบ kiosk ที่ `http://localhost:8000/`

> ⚠️ **หลังบ้านยังไม่มีระบบเข้าสู่ระบบ** ใครเข้าถึง port 8000 ได้ (เช่นต่อ Wi-Fi เดียวกับ Pi) ก็กด "ยืนยันเงินเข้า" เพื่อเปิดประตูได้โดยไม่จ่ายเงิน
> ให้ Pi อยู่ในเครือข่ายที่ลูกค้าเข้าไม่ได้ เข้าหลังบ้านจากที่อื่นผ่าน Tailscale เท่านั้น อย่าเปิด port ออกอินเทอร์เน็ต และควรทำระบบเข้าสู่ระบบก่อนใช้จริง

## ช่องทางยืนยันเงินจากระบบภายนอก

ตั้ง `CHILLSIP_PAYMENT_SECRET` แล้วเรียก

```bash
curl -X POST -H "X-Payment-Secret: <รหัสลับ>" http://localhost:8000/api/orders/1001/paid
```

## ดู event log

```bash
sqlite3 chillsip.db "SELECT at, kind, order_id, detail FROM events ORDER BY id DESC LIMIT 30"
```

เวลาในฐานข้อมูลเป็น UTC (เวลาไทย = +7 ชั่วโมง)
