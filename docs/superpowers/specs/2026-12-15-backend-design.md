# ChillSip Backend — Design

วันที่ 2026-12-15 · อนุมัติแล้วในแชท

## เป้าหมาย

ทำ backend ให้หน้าเว็บที่เสร็จแล้ว (หน้าตู้ + หลังบ้าน) ทำงานจริงบน Raspberry Pi 3 ได้ครบวงจร
เลือกน้ำ → จ่าย → ประตูเปิด → ปิดแล้วล็อก เพื่อเดโมส่งอาจารย์ วิชา OS

- **ทำ:** ทุก endpoint ใน `frontend/API.md`, ยืนยันเงินเข้าด้วยมือ, QR PromptPay, คุมล็อกประตู, รันบน Pi ด้วย systemd
- **ไม่ทำ (ตอนนี้):** ตรวจเงินเข้าอัตโนมัติจากธนาคาร, ระบบล็อกอินหลังบ้าน (ทำแยกทีหลัง)
- **ถือว่าล้มเหลว ถ้า:** ประตูเปิดโดยไม่มีการยืนยันเงิน, สต็อกติดลบเมื่อมีสองบิลพร้อมกัน, บิลเก่าเปลี่ยนเมื่อแก้ราคา, ส่งเลข PromptPay เต็มไปหน้าเว็บ

## ข้อจำกัด

- Pi 3 (armv7l, RAM 1 GB), Raspberry Pi OS, ไม่ใช้ Docker
- Stack ตาม `Architecture.md`: Python 3 + Flask + SQLite (`sqlite3`) + gpiozero + qrcode/Pillow + waitress + systemd
- พัฒนาบนโน้ตบุ๊ก (Windows) ต้องรันได้โดยไม่มี GPIO
- รูปแบบข้อมูลต้องตรงกับ `frontend/API.md` เพราะหน้าเว็บเขียนตามนั้นแล้ว
- เวลา: เก็บเป็น UTC ในฐานข้อมูล ส่งออกเป็น ISO 8601 เวลาไทย (+07:00); การแบ่งวันใน `from`/`to` ใช้ Asia/Bangkok

## แนวทางที่พิจารณา (การตรวจเงินเข้า)

| แนวทาง | ข้อดี / ข้อเสีย |
|---|---|
| **ยืนยันด้วยมือ (เลือก)** | ฟรี ทำได้ทันที เดโมได้แน่นอน / ต้องมีคนกด |
| API ตรวจสลิป | อัตโนมัติ / ส่วนใหญ่เสียเงิน ต้องใช้เน็ต |
| API ร้านค้าธนาคาร / แอปส่งต่อแจ้งเตือน | อัตโนมัติ / ต้องมีบัญชีร้านค้าหรือทำแอปเพิ่ม |

เลือกยืนยันด้วยมือ (ผู้ใช้ตัดสิน) แต่ออกแบบให้เปลี่ยนเป็นแบบอัตโนมัติภายหลังได้โดยไม่แก้ส่วนอื่น:
ทุกช่องทางเรียกฟังก์ชันเดียว `confirm_payment(order_id)`

## สิ่งที่ตัดสินแล้ว

1. **โครงสร้าง:** โฟลเดอร์ `backend/` เป็นแอป Flask เสิร์ฟ `frontend/` เป็น static (`/` และ `/admin/`) + JSON API
2. **ฐานข้อมูล:** SQLite ตาม ER ใน `Architecture.md` (drinks, orders, order_items, settings) + ตาราง `events` (event log)
   ใส่น้ำตั้งต้นจาก `frontend/drinks.json` ตอนสร้างฐานข้อมูลครั้งแรก; constraint `stock >= 0`, `price > 0`, `status IN (...)`
   `order_items` เก็บชื่อและราคา ณ ตอนขาย
3. **ยืนยันเงินเข้า 2 ช่องทาง** → `confirm_payment()` เดียวกัน
   - หลังบ้าน: ปุ่ม "ยืนยันเงินเข้า" ในหน้าต่างบิล (บิล `pending` / `expired`) → `POST /api/admin/orders/<id>/confirm-payment`
   - ภายนอก: `POST /api/orders/<id>/paid` ต้องมี header `X-Payment-Secret` ตรงกับ config (สำหรับต่อระบบอัตโนมัติภายหลัง / ทดสอบด้วย curl)
   - กติกา: `pending` และยังไม่หมดเวลา → `paid` ตัดสต็อก ปลดล็อก; หมดเวลาแล้ว (`expired` หรือ `pending` ที่เลย `expires_at`) → `paid_late` ไม่ปลดล็อก ไม่ตัดสต็อก; สถานะอื่นหรือยืนยันซ้ำ → error / ไม่ปลดล็อกซ้ำ
4. **หมดเวลา:** backend ตัดสินจาก `expires_at` แบบ lazy — ทุกครั้งที่อ่านบิล จะเปลี่ยน `pending` ที่เลยเวลาเป็น `expired` ก่อน
5. **QR:** สร้างบน Pi เอง (payload PromptPay EMVCo + CRC16 → PNG ด้วย qrcode) ที่ `GET /api/orders/<id>/qr.png`
   เลข PromptPay อยู่ใน config ฝั่ง server เท่านั้น หน้าเว็บได้แค่ `promptpay_masked`
6. **ล็อกประตู:** คลาส controller 2 แบบ เลือกด้วย config — `gpio` (gpiozero: relay = OutputDevice, reed switch = Button) และ `mock` (เขียน log)
   ปลดล็อกแล้วล็อกกลับเมื่อเซนเซอร์บอกว่าประตูเปิดแล้วปิด หรือครบเวลา (ค่าเริ่มต้น 60 วินาที) ทุกขั้นบันทึกลง event log
7. **กันสต็อกติดลบ:** ตัดสต็อกใน transaction (`BEGIN IMMEDIATE`) + constraint; ถ้าสต็อกไม่พอตอนยืนยันเงิน บิลยังเป็น `paid` แต่บันทึก event เตือน (เงินเข้าแล้ว ต้องให้ลูกค้าหยิบ)
8. **"ให้น้ำลูกค้าแล้ว" (`gave_drinks`):** ตัดสต็อก (ไม่ต่ำกว่า 0) และปลดล็อกประตูหนึ่งรอบ
9. **ตรวจข้อมูลซ้ำที่ backend** ตามช่วงใน API.md (ชื่อ, ราคา, สต็อก, ค่าตั้งร้าน, line_id, note ฯลฯ); `MAX_CONTENT_LENGTH` 1 MB
10. **Config:** ไฟล์ `backend/config.py` อ่านจาก environment (`CHILLSIP_DB`, `CHILLSIP_PROMPTPAY_ID`, `CHILLSIP_LOCK`, `CHILLSIP_PAYMENT_SECRET`, พิน GPIO, เวลาล็อกกลับ)
11. **รัน:** `python -m backend` (waitress) บน Pi; มี `deploy/chillsip.service` และวิธีติดตั้งใน README; หน้าเว็บเปลี่ยน `USE_MOCK = false`
12. **Test:** pytest ครอบคลุม API, กติกาสถานะบิล, การตัดสต็อก, payload PromptPay (CRC), ตัวคุมประตูแบบ mock

## ปล่อยให้ผู้สร้างตัดสินเอง

- ชื่อไฟล์/โมดูลภายใน `backend/`
- รูปแบบข้อความ error (หน้าเว็บดูแค่ status code)
- endpoint อ่าน event log (ยังไม่มีหน้าเว็บใช้ — ไม่ทำ)
