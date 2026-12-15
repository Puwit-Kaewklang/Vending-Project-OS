"""ค่าตั้งฝั่ง server อ่านจาก environment variable (ตั้งใน /etc/chillsip.env บน Pi)"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger("chillsip.config")

ROOT = Path(__file__).resolve().parent.parent
TELEGRAM_FILE = ROOT / "telegram.secret"


def _int(name, default):
    return int(os.environ.get(name, default))


def _bool(name, default=False):
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _telegram_file() -> dict:
    """ค่าใน telegram.secret (บรรทัดละ ชื่อ=ค่า) วาง token ครั้งเดียว ไม่ต้องตั้ง env ทุกครั้งที่รันเอง"""
    try:
        lines = TELEGRAM_FILE.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except FileNotFoundError:
        return {}
    except OSError as err:  # เช่น เป็นไฟล์ของผู้ใช้อื่น: เปิดตู้ขายต่อได้ แค่ไม่มีบอท
        log.warning("cannot read %s, telegram is off: %s", TELEGRAM_FILE.name, err)
        return {}
    return {name.strip(): value for name, _, value in (line.partition("=") for line in lines)}


def load_config() -> dict:
    telegram = {**_telegram_file(), **os.environ}  # env ชนะไฟล์
    return {
        "DB_PATH": os.environ.get("CHILLSIP_DB", str(ROOT / "chillsip.db")),
        # เลข PromptPay เต็ม อยู่ที่ server เท่านั้น ห้ามส่งไปหน้าเว็บ
        # ว่าง + โหมด mock → ใช้เลขตัวอย่าง; ว่าง + โหมด gpio → ไม่ยอมเปิด server
        "PROMPTPAY_ID": os.environ.get("CHILLSIP_PROMPTPAY_ID", ""),
        # mock = ไม่มีฮาร์ดแวร์ (โน้ตบุ๊ก), gpio = Raspberry Pi จริง
        "LOCK": os.environ.get("CHILLSIP_LOCK", "mock"),
        # ว่าง = ปิดช่องทาง POST /api/orders/<id>/paid
        "PAYMENT_SECRET": os.environ.get("CHILLSIP_PAYMENT_SECRET", ""),
        # token ว่าง = ปิดบอททั้งหมด; chat id ว่าง = ส่งใบเสร็จให้ลูกค้าได้ แต่ไม่แจ้งเจ้าของร้าน
        "TELEGRAM_TOKEN": telegram.get("CHILLSIP_TELEGRAM_TOKEN", "").strip(),
        "TELEGRAM_CHAT_ID": telegram.get("CHILLSIP_TELEGRAM_CHAT_ID", "").strip(),
        "RELAY_PIN": _int("CHILLSIP_RELAY_PIN", 17),
        # 1 = ขา relay กลับด้าน: ล็อกอยู่ = HIGH, ปลดล็อก = LOW (บอร์ด relay แบบ low-level trigger)
        "RELAY_ACTIVE_LOW": _bool("CHILLSIP_RELAY_ACTIVE_LOW"),
        "DOOR_PIN": _int("CHILLSIP_DOOR_PIN", 27),
        "RELOCK_SECONDS": _int("CHILLSIP_RELOCK_SECONDS", 60),
        "HOST": os.environ.get("CHILLSIP_HOST", "0.0.0.0"),
        "PORT": _int("CHILLSIP_PORT", 8000),
        # ว่าง = โฟลเดอร์ images/ ข้างไฟล์ฐานข้อมูล
        "IMAGES_DIR": os.environ.get("CHILLSIP_IMAGES_DIR", ""),
        "FRONTEND_DIR": str(ROOT / "frontend"),
        "SEED_PATH": str(ROOT / "frontend" / "drinks.json"),
    }
