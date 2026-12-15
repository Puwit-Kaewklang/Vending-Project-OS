# CLAUDE.md

ChillSip คือโมเดลตู้แช่น้ำแบบลูกค้าจ่ายเอง: เลือกน้ำบนจอ → สแกนจ่าย PromptPay → ประตูปลดล็อก
ทำบน Raspberry Pi 3 เป็นงานกลุ่มวิชา Operating Systems (เป็นโมเดลย่อส่วน ไม่ใช่ตู้จริง)

- **ตอบผู้ใช้เป็นภาษาไทย**
- อ่าน [handoff.md](handoff.md) ก่อนเริ่มงาน: บอกสถานะล่าสุด เรื่องที่ตัดสินแล้ว และเรื่องที่ยังค้าง

## คำสั่ง

ใช้ venv ที่ `.venv` ใน root (บนเครื่องนี้เป็น Windows: `.venv\Scripts\python`, บน Pi: `.venv/bin/python`)

```powershell
.venv\Scripts\python -m pip install -r requirements.txt   # Pi ใช้ requirements-pi.txt
.venv\Scripts\python -m pytest -q                          # test ทั้งหมด (~25 วินาที: scrypt ช้า)
.venv\Scripts\python -m backend                            # รัน server ที่ http://localhost:8000
.venv\Scripts\python -m backend create-admin <ชื่อ>        # สร้าง/เปลี่ยนรหัสบัญชีหลังบ้าน
```

- หน้าตู้: `http://localhost:8000/` · หลังบ้าน: `http://localhost:8000/admin/`
- **ต้องเปิดหน้าเว็บผ่าน server นี้เท่านั้น** ห้ามใช้ Live Server ของ VS Code (port 5500) เพราะหน้าเว็บเรียก API จริงแล้ว (`USE_MOCK = false`) ล็อกอินจะขึ้นแค่ "เข้าสู่ระบบไม่สำเร็จ"
- ทดสอบในเบราว์เซอร์ให้รัน server แยกที่ port อื่น และใช้ฐานข้อมูลแยก ห้ามแตะ `chillsip.db` ของผู้ใช้:
  `CHILLSIP_DB=<scratch>/demo.db CHILLSIP_PORT=8767 CHILLSIP_TELEGRAM_TOKEN= .venv/Scripts/python -m backend`
  (token ว่าง = ปิดบอท ไม่แย่งกับ server ที่ผู้ใช้เปิดอยู่ Telegram ให้ token หนึ่งตัวใช้ได้ทีละ server)
- ค่าตั้งทั้งหมดเป็น env `CHILLSIP_*` ดูตารางใน [backend/README.md](backend/README.md)

## โครงสร้าง

| ที่ | หน้าที่ |
|---|---|
| `frontend/` | HTML/CSS/JS ล้วน ไม่มี build step · `app.js` หน้าตู้ · `admin/` หลังบ้าน · `mock-store.js` ข้อมูลจำลอง |
| `frontend/API.md` | **สัญญา API ระหว่างหน้าเว็บกับ backend** แก้ API แล้วต้องแก้ไฟล์นี้ด้วย |
| `backend/__init__.py` | `create_app(config)`, เสิร์ฟไฟล์ static, บังคับล็อกอินหน้า `admin/*.html`, route `/images/<ชื่อ>` |
| `backend/api/kiosk.py` / `admin.py` | API หน้าตู้ / หลังบ้าน (`/api/admin/*` ต้องล็อกอินทุกตัว ยกเว้น `/login`) |
| `backend/core/orders.py` | บิล: สร้าง, หมดเวลา, ยกเลิก, `confirm_payment()` (จุดเดียวที่ตัดสต็อก + ปลดล็อก), จ่ายช้า |
| `backend/core/drinks.py` / `images.py` | น้ำ, ปรับสต็อกแบบส่วนต่าง, รูปน้ำ (เก็บเป็นไฟล์) |
| `backend/core/auth.py` | บัญชีหลังบ้าน, session cookie, กันเดารหัส |
| `backend/core/promptpay.py` | สร้าง payload EMVCo + รูป QR เอง |
| `backend/core/telegram.py` | บอท Telegram: QR ในบิลที่จ่ายแล้ว → ลูกค้ากด Start → ส่งใบเสร็จ (รอรับใน thread แยก, `start()` เรียกจาก `__main__.py` เท่านั้น) |
| `backend/core/owners.py` | เจ้าของร้านที่รับแจ้งเตือนทาง Telegram: เชื่อมด้วย QR ในหน้าตั้งค่าร้าน, ข้อความว่าน้ำอะไรออกจากตู้ |
| `backend/core/` อื่น ๆ | `settings_store.py` ค่าตั้งร้าน, `events.py` `log_event()` |
| `backend/hardware/lock.py` | กลอนประตู `MockDoor` / `GpioDoor` (relay + reed switch, `CHILLSIP_RELAY_ACTIVE_LOW`) |
| `backend/db/` | connection + `transaction()` (`__init__.py`), `schema.sql`: drinks, orders, order_items, settings, events, admins, telegram_owners |
| `backend/config.py`, `errors.py`, `timeutil.py` | ค่าตั้ง env, `ApiError`, แปลงเวลา (ใช้ร่วมทุกส่วน) |
| `tests/` | pytest · `conftest.py` มี `FakeClock`, fixture `client` (ล็อกอินแล้ว), `anon`, `conn`, `door`, `live` (บอทที่ต่อกับ Telegram ปลอม) |
| `docs/superpowers/` | design (`specs/`) และแผน (`plans/`) ของแต่ละงาน |
| `deploy/chillsip.service` | systemd บน Pi |

## กติกาของโค้ด

- **ทำ test ก่อน:** เขียน test ที่ fail ก่อน แล้วค่อยแก้โค้ด ปิดงานด้วย `pytest` ผ่านทั้งหมด
- Python ต้องรันบน Pi ได้ (Python 3.9): ทุกไฟล์ใน `backend/` (รวมโฟลเดอร์ย่อย) ขึ้นต้นด้วย `from __future__ import annotations`
- SQLite เปิดแบบ `isolation_level=None` เขียนหลายแถวให้ครอบด้วย `with transaction(conn):` (`BEGIN IMMEDIATE`)
- เวลาเก็บเป็น UTC ในฐานข้อมูล ส่งออก API เป็น `+07:00` (`timeutil.py`) · ใช้ `now()` จาก `app.config["CLOCK"]` ห้ามเรียกนาฬิการะบบตรง ๆ (test ใช้นาฬิกาปลอม)
- บิลหมดเวลาแบบ lazy: `expire_due()` ทำงานทุกครั้งที่อ่าน ไม่มี background job
- error ของ API: `raise ApiError(status, "ข้อความ")` แล้วจะตอบเป็น JSON
- เหตุการณ์สำคัญให้ `log_event(conn, kind, order_id, detail)` ลงตาราง `events`
- ห้ามส่งเลข PromptPay เต็มไปหน้าเว็บ (หลังบ้านเห็นแค่ `promptpay_masked`)
- คอมเมนต์และข้อความบนหน้าเว็บเป็นภาษาไทย
- ไฟล์ที่ไม่อยู่ใน git: `chillsip.db*`, `*.secret`, `images/`, `.venv/`, `.superpowers/`

## Git

- งานใหม่ทำบน branch ไม่ commit ตรงเข้า `main` · ห้าม push / merge ถ้าผู้ใช้ไม่ได้สั่ง
- repo: `Puwit-Kaewklang/Vending-Project-OS` · เครื่องนี้ไม่มีคำสั่ง `gh` เปิด PR ผ่านหน้าเว็บ GitHub (`/compare/main...<branch>?expand=1`)
