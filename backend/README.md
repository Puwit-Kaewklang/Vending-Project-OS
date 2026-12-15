# ChillSip Backend

Flask + SQLite เสิร์ฟหน้าเว็บใน `frontend/` และ API ตาม [frontend/API.md](../frontend/API.md)
ออกแบบไว้ใน [docs/superpowers/specs/2026-12-15-backend-design.md](../docs/superpowers/specs/2026-12-15-backend-design.md)

## โครงสร้าง

```
backend/
├── __init__.py        create_app() สร้างแอป เสิร์ฟหน้าเว็บ ลงทะเบียน API
├── __main__.py        python -m backend รัน server ด้วย waitress / create-admin
├── config.py          ค่าตั้งจาก environment variable (CHILLSIP_*) และไฟล์ telegram.secret
├── errors.py          ApiError → ตอบเป็น JSON
├── timeutil.py        เวลา UTC ในฐานข้อมูล ↔ +07:00 ใน API
├── api/               endpoint (Flask blueprint)
│   ├── kiosk.py       หน้าตู้ /api/*
│   └── admin.py       หลังบ้าน /api/admin/* (ต้องล็อกอิน)
├── core/              กติกาของร้าน ไม่ขึ้นกับ HTTP
│   ├── orders.py      บิล: สร้าง, หมดเวลา, ยกเลิก, ยืนยันเงินเข้า, จ่ายช้า
│   ├── drinks.py      น้ำและสต็อก
│   ├── images.py      รูปน้ำ (เก็บเป็นไฟล์)
│   ├── settings_store.py  ค่าตั้งร้าน
│   ├── auth.py        บัญชีหลังบ้าน, session, กันเดารหัส
│   ├── events.py      event log (ตาราง events)
│   ├── promptpay.py   สร้าง QR PromptPay เอง
│   ├── telegram.py    บอท Telegram: ส่งใบเสร็จให้ลูกค้าที่สแกน QR ในบิล
│   └── owners.py      เจ้าของร้านที่รับแจ้งเตือนทาง Telegram เมื่อน้ำออกจากตู้
├── db/                SQLite: connection, transaction, น้ำตั้งต้นจาก frontend/drinks.json
│   └── schema.sql
└── hardware/
    └── lock.py        relay + เซนเซอร์ประตู (gpio) หรือจำลอง (mock)
```

ทิศทางการ import: `api/` → `core/` → `db/` และ `errors.py` / `timeutil.py` · `hardware/` ไม่ import ส่วนอื่น

## รันบนโน้ตบุ๊ก (ไม่มี GPIO)

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt      # Windows (Linux/Mac: .venv/bin/pip)
.venv/Scripts/python -m backend create-admin owner  # สร้างบัญชีหลังบ้าน (ถามรหัสผ่าน)
.venv/Scripts/python -m backend                   # http://localhost:8000
```

- หน้าตู้ `http://localhost:8000/` · หลังบ้าน `http://localhost:8000/admin/` (ต้องเข้าสู่ระบบ)
- ประตูเป็นแบบจำลอง: การปลดล็อก/ล็อกขึ้นใน log ของ terminal
- ฐานข้อมูลอยู่ที่ `chillsip.db` (ลบทิ้งได้ถ้าอยากเริ่มใหม่ จะสร้างใหม่พร้อมน้ำตั้งต้น)

ทดสอบ: `.venv/Scripts/python -m pytest -q`

## ขั้นตอนขาย (เดโม)

1. ลูกค้าเลือกน้ำบนหน้าตู้ → กดชำระเงิน → ขึ้น QR PromptPay + นับถอยหลัง
2. เจ้าของร้านเห็นเงินเข้าแอปธนาคาร → หลังบ้าน **ประวัติการขาย** → เปิดบิล → **ยืนยันเงินเข้า**
3. ทันเวลา → บิล `paid` ตัดสต็อก ประตูปลดล็อก หน้าตู้ขึ้น "ชำระเงินสำเร็จ" พร้อมบิลและ QR รับใบเสร็จ (ถ้าเปิดบอท Telegram)
   หมดเวลาแล้ว → บิล `paid_late` ประตูไม่เปิด จัดการต่อด้วย "คืนเงินแล้ว" / "ให้น้ำแล้ว" (ให้น้ำ = ปลดล็อกหนึ่งรอบ)
4. ประตูล็อกกลับเมื่อเซนเซอร์เห็นว่าเปิดแล้วปิด หรือครบ `CHILLSIP_RELOCK_SECONDS`

## ค่าตั้ง (environment variable)

| ตัวแปร | ค่าเริ่มต้น | ความหมาย |
|---|---|---|
| `CHILLSIP_PROMPTPAY_ID` | ว่าง | เบอร์มือถือ 10 หลัก หรือเลขประจำตัว 13 หลักของร้าน ว่างในโหมด `mock` = ใช้เลขตัวอย่าง `0812345678`; โหมด `gpio` **ต้องตั้ง** ไม่งั้น server ไม่ยอมเปิด |
| `CHILLSIP_LOCK` | `mock` | `gpio` บน Pi จริง |
| `CHILLSIP_RELAY_PIN` | `17` | ขา GPIO (BCM) ของ relay |
| `CHILLSIP_RELAY_ACTIVE_LOW` | `0` | `1` = กลับด้านขา relay: ล็อกอยู่ = HIGH, ปลดล็อก = LOW ใช้กับบอร์ด relay แบบ low-level trigger หรือถ้าอยากให้ LED ติดตอนล็อก |
| `CHILLSIP_DOOR_PIN` | `27` | ขา GPIO (BCM) ของ reed switch (ต่อลง GND) |
| `CHILLSIP_RELOCK_SECONDS` | `60` | ล็อกกลับเองหลังปลดล็อกกี่วินาที |
| `CHILLSIP_PAYMENT_SECRET` | ว่าง | รหัสลับของ `POST /api/orders/<id>/paid` ว่าง = ปิดช่องทางนี้ |
| `CHILLSIP_TELEGRAM_TOKEN` | ว่าง | token ของบอทจาก @BotFather ว่าง = ปิดบอท บิลบนจอไม่มี QR ใบเสร็จ และไม่แจ้งเตือนเจ้าของร้าน |
| `CHILLSIP_DB` | `chillsip.db` | ไฟล์ฐานข้อมูล |
| `CHILLSIP_IMAGES_DIR` | `images/` ข้างไฟล์ฐานข้อมูล | โฟลเดอร์เก็บรูปน้ำที่อัปโหลดจากหลังบ้าน |
| `CHILLSIP_SECRET_KEY` | สร้างไฟล์ `<DB>.secret` เอง | กุญแจลงลายเซ็น cookie ของหลังบ้าน |
| `CHILLSIP_HOST` / `CHILLSIP_PORT` | `0.0.0.0` / `8000` | ที่อยู่ server |

## ติดตั้งบน Raspberry Pi

ตู้จริงใช้ user `g2` และโปรเจคอยู่ที่ `/opt/vending-project/Vending-Project-OS`
ถ้าเปลี่ยน user หรือโฟลเดอร์ ต้องแก้ `User=`, `WorkingDirectory=`, `ExecStart=` ใน [deploy/chillsip.service](../deploy/chillsip.service) และ `CHILLSIP_DB` ให้ตรงกัน

```bash
APP=/opt/vending-project/Vending-Project-OS
sudo mkdir -p /opt/vending-project
sudo chown g2:g2 /opt/vending-project
git clone https://github.com/Puwit-Kaewklang/Vending-Project-OS.git $APP
cd $APP
python3 -m venv --system-site-packages .venv   # ใช้ gpiozero/lgpio ที่มากับ Pi OS
.venv/bin/pip install -r requirements-pi.txt

# server ต้องเขียน chillsip.db, chillsip.db.secret และ images/ ในโฟลเดอร์นี้ได้
sudo chown -R g2:g2 $APP

# เวลาต้องตรง: ทั้งการนับถอยหลังและการแบ่งวันในประวัติการขายใช้เวลา
sudo timedatectl set-timezone Asia/Bangkok
timedatectl status          # ต้องเห็น "System clock synchronized: yes"

sudo usermod -aG gpio g2    # ให้ user เข้าถึงขา GPIO ได้ (เช็กด้วย: id g2)

# ค่าตั้งของร้าน (ไม่อยู่ใน git) ดูตัวแปรทั้งหมดในตารางด้านบน
sudo tee /etc/chillsip.env > /dev/null <<'EOF'
CHILLSIP_LOCK=gpio
CHILLSIP_PROMPTPAY_ID=0812345678
CHILLSIP_DB=/opt/vending-project/Vending-Project-OS/chillsip.db
CHILLSIP_RELAY_ACTIVE_LOW=1
EOF
sudo chown root:g2 /etc/chillsip.env && sudo chmod 640 /etc/chillsip.env

# บัญชีหลังบ้าน: โหลดค่าจาก env ก่อน จะได้ใช้ฐานข้อมูลเดียวกับ server
set -a; source /etc/chillsip.env; set +a
.venv/bin/python -m backend create-admin owner

sudo cp deploy/chillsip.service /etc/systemd/system/
sudo chmod 644 /etc/systemd/system/chillsip.service
sudo systemctl daemon-reload
sudo systemctl enable --now chillsip
journalctl -u chillsip -f   # ต้องเห็น "ChillSip listening on http://0.0.0.0:8000 (lock=gpio, telegram=off)"
```

- `CHILLSIP_RELAY_ACTIVE_LOW=1`: ล็อกอยู่ = ขา relay HIGH (LED ติด), ปลดล็อก = LOW (LED ดับ) ใช้กับบอร์ด relay แบบ low-level trigger ด้วย ตั้ง `0` หรือลบบรรทัดทิ้ง = กลับด้าน
- ทดสอบ relay: เข้า `http://<IP ของ Pi>:8000/admin/` กด **ปลดล็อกประตู** แล้วดูว่าขาเปลี่ยน และกลับเองเมื่อครบ `CHILLSIP_RELOCK_SECONDS`
- ระหว่างบูตหรือตอน service หยุด ขา relay ไม่มีใครคุม (ไม่มีไฟออก) เลือกกลอนให้สอดคล้องกับเรื่องนี้

### อัปเดตโค้ด

```bash
cd /opt/vending-project/Vending-Project-OS
git pull
.venv/bin/pip install -r requirements-pi.txt          # เฉพาะเมื่อ requirements-pi.txt เปลี่ยน
sudo cp deploy/chillsip.service /etc/systemd/system/ && sudo systemctl daemon-reload   # เฉพาะเมื่อไฟล์ service เปลี่ยน
sudo systemctl restart chillsip
```

แก้ `/etc/chillsip.env` แล้วต้อง `sudo systemctl restart chillsip` ค่าใหม่ถึงจะมีผล

### เจอปัญหา (`journalctl -u chillsip -n 30 --no-pager`)

| ใน log | สาเหตุ / วิธีแก้ |
|---|---|
| `status=217/USER` | ไม่มี user ตาม `User=` หรือ group ตาม `SupplementaryGroups=` · เช็ก `systemctl cat chillsip` ว่าเป็นไฟล์ล่าสุด แล้ว `daemon-reload` |
| `status=203/EXEC` | path ใน `ExecStart=` ผิด หรือยังไม่ได้สร้าง `.venv` |
| `Failed to cat ...: Permission denied` | สิทธิ์ไฟล์ service ผิด: `sudo chmod 644 /etc/systemd/system/chillsip.service` |
| `Address already in use` | มีโปรแกรมใช้ port 8000 อยู่ (เช่นรัน `python -m backend` ค้างไว้เอง) ดูด้วย `sudo ss -ltnp \| grep :8000` แล้วปิดตัวนั้น หรือตั้ง `CHILLSIP_PORT` |
| `PROMPTPAY` | โหมด `gpio` ต้องตั้ง `CHILLSIP_PROMPTPAY_ID` |
| `unable to open database` / `Permission denied` ในโฟลเดอร์โปรเจค | `sudo chown -R g2:g2 /opt/vending-project/Vending-Project-OS` |

จอหน้าตู้: เปิด Chromium แบบ kiosk ที่ `http://localhost:8000/`

## บัญชีหลังบ้าน

- หลังบ้านทุกหน้าและทุก `/api/admin/*` ต้องเข้าสู่ระบบ หน้าตู้ลูกค้าไม่ต้อง
- สร้างบัญชี / เปลี่ยนรหัสผ่าน: `python -m backend create-admin <ชื่อ>` (รหัสอย่างน้อย 8 ตัว) เปลี่ยนรหัสแล้วเครื่องที่ล็อกอินค้างไว้ต้องเข้าใหม่
- ลบบัญชี: `sqlite3 chillsip.db "DELETE FROM admins WHERE username = '<ชื่อ>'"`
- ล็อกอินค้างไว้ 7 วัน · ใส่รหัสผิด 5 ครั้งจากเครื่องเดียวกัน ต้องรอ 5 นาที
- กุญแจของ session อยู่ในไฟล์ `chillsip.db.secret` (สร้างเองครั้งแรก ห้ามแชร์ ลบทิ้ง = ทุกคนต้องล็อกอินใหม่) หรือตั้ง `CHILLSIP_SECRET_KEY`
- ปุ่ม **ปลดล็อกประตู** ท้ายเมนูซ้าย ใช้ตอนเติมน้ำหรือประตูไม่เปิดให้ลูกค้า ล็อกกลับเองเหมือนปกติ และบันทึกใน event log ว่าใครกด

> ⚠️ ระบบใช้ HTTP ธรรมดา รหัสผ่านวิ่งในเครือข่ายแบบไม่เข้ารหัส เข้าหลังบ้านจากที่อื่นผ่าน Tailscale เท่านั้น (Tailscale เข้ารหัสให้) อย่าเปิด port ออกอินเทอร์เน็ต

## ช่องทางยืนยันเงินจากระบบภายนอก

ตั้ง `CHILLSIP_PAYMENT_SECRET` แล้วเรียก

```bash
curl -X POST -H "X-Payment-Secret: <รหัสลับ>" http://localhost:8000/api/orders/1001/paid
```

## ใบเสร็จทาง Telegram

จ่ายสำเร็จแล้วบิลบนหน้าตู้มี QR ลูกค้าที่อยากได้ใบเสร็จสแกนแล้วกด **Start** บอทส่งให้ทันที ใครไม่อยากได้ก็ข้ามไป
(Telegram ไม่ให้บอททักคนก่อน จึงให้ลูกค้าพิมพ์ชื่อ Telegram แล้วส่งไปเลยไม่ได้)

ตั้งค่าครั้งเดียว:

1. ใน Telegram คุยกับ **@BotFather** → `/newbot` → ตั้งชื่อ → ได้ token
2. สร้างไฟล์ `telegram.secret` ในโฟลเดอร์โปรเจค (ไม่ขึ้น git) ใส่บรรทัดเดียว: `CHILLSIP_TELEGRAM_TOKEN=<token>`
3. เปิด server ใหม่ ต้องขึ้น `telegram=on` แล้วตามด้วย `telegram connected as @<ชื่อบอท>`

บน Pi ใส่บรรทัดเดียวกันใน `/etc/chillsip.env` แทน แล้ว `sudo systemctl restart chillsip` (ตั้งทั้งสองที่ ใช้ค่าใน env)

- **token หนึ่งตัวใช้ได้ทีละ server** เปิดสองเครื่องพร้อมกัน Telegram ตอบ `409 Conflict` และ QR จะมา ๆ หาย ๆ ทดสอบบนโน้ตบุ๊กให้สร้างบอทแยกอีกตัว
- token = สิทธิ์คุมบอท ห้ามใส่ใน git หรือส่งต่อในแชท ถ้าหลุดให้พิมพ์ `/revoke` ใน BotFather แล้วใช้ token ใหม่
- เน็ตล่มหรือต่อ Telegram ไม่ได้ บิลจะไม่มี QR การขายและประตูทำงานปกติ ต่อได้แล้ว QR กลับมาเอง
- ผลการส่งอยู่ใน event log: `telegram_sent` / `telegram_failed` พร้อมสาเหตุ (`customer` = ลูกค้า, `shop <ชื่อ>` = เจ้าของร้าน)

## แจ้งเตือนเจ้าของร้านทาง Telegram

ใช้บอทตัวเดียวกับใบเสร็จ ทุกครั้งที่น้ำออกจากตู้ บอทบอกทุกคนที่เชื่อมไว้:

```
📦 น้ำออกจากตู้ (บิล #1003)
• น้ำดื่ม × 2 (เหลือ 10 ขวด)
• โคล่า × 1 (เหลือ 2 ขวด ⚠️ ใกล้หมด)
รวม 37 บาท

วันนี้ออกไปแล้ว 8 ขวด: น้ำดื่ม 5, โคล่า 3
```

เชื่อม: หลังบ้าน → **ตั้งค่าร้าน** → แจ้งเตือนทาง Telegram → **เชื่อม Telegram** → สแกน QR ด้วยมือถือของคนที่จะรับ → กด **Start**
เชื่อมได้หลายคน เอาออกได้ด้วยปุ่ม "เลิกแจ้ง" ที่ชื่อ

- แจ้งเมื่อบิลจ่ายทันเวลา และเมื่อกด "ให้น้ำแล้ว" กับบิลจ่ายช้า · ถ้าประตูไม่ยอมเปิด ข้อความขึ้นต้นด้วย "⚠️ ประตูไม่เปิด" แทน
- "ใกล้หมด" ใช้เกณฑ์เดียวกับในหน้าตั้งค่าร้าน
- QR เชื่อมใช้ได้ 10 นาที ใครสแกนก็เห็นยอดขาย ตรวจได้จากรายชื่อในการ์ดเดียวกัน
- เน็ตล่มตอนขาย: ลองส่ง 3 ครั้งแล้วข้าม ข้อความของบิลนั้นไม่ตามมาทีหลัง แต่ยอด "วันนี้" ในข้อความถัดไปยังครบ
- เปลี่ยนบอทหรือเริ่มฐานข้อมูลใหม่ ทุกคนต้องเชื่อมอีกครั้ง

## ดู event log

```bash
sqlite3 chillsip.db "SELECT at, kind, order_id, detail FROM events ORDER BY id DESC LIMIT 30"
```

เวลาในฐานข้อมูลเป็น UTC (เวลาไทย = +7 ชั่วโมง)
