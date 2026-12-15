"""ค่าตั้งร้าน (ตาราง settings เก็บค่าเป็น JSON)

PromptPay ID ไม่อยู่ที่นี่: ตั้งใน config ฝั่ง server เท่านั้น หน้าเว็บเห็นแค่แบบปิดบางส่วน
"""

from __future__ import annotations

import json
import re
import sqlite3

from ..db import DEFAULT_SETTINGS, transaction
from ..errors import ApiError
from .promptpay import mask_id

INT_RANGES = {"payment_timeout_min": (1, 15), "max_items": (1, 20), "low_stock_threshold": (1, 20)}
LINE_ID_RE = re.compile(r"^@?[A-Za-z0-9._-]{3,20}$")
LINE_QR_PREFIX = "data:image/png;base64,"
LINE_QR_MAX = 200_000  # ตัวอักษร (~150 KB) รูปจริงหลังย่อแค่ 10–30 KB
PUBLIC_KEYS = ("shop_name", "max_items", "payment_timeout_min", "contact_text", "line_id", "line_qr")


def get_settings(conn: sqlite3.Connection) -> dict:
    data = dict(DEFAULT_SETTINGS)
    for row in conn.execute("SELECT key, value FROM settings"):
        if row["key"] in data:
            data[row["key"]] = json.loads(row["value"])
    return data


def public_settings(conn: sqlite3.Connection) -> dict:
    """ค่าที่หน้าตู้ใช้"""
    s = get_settings(conn)
    return {k: s[k] for k in PUBLIC_KEYS}


def admin_settings(conn: sqlite3.Connection, promptpay_id: str) -> dict:
    return {**get_settings(conn), "promptpay_masked": mask_id(promptpay_id)}


def _validate(key: str, value):
    if key == "shop_name":
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 30:
            raise ApiError(400, "shop_name must be 1-30 characters")
        return value.strip()
    if key in INT_RANGES:
        lo, hi = INT_RANGES[key]
        if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
            raise ApiError(400, f"{key} must be an integer {lo}-{hi}")
        return value
    if key == "contact_text":
        if not isinstance(value, str) or len(value.strip()) > 80:
            raise ApiError(400, "contact_text must be up to 80 characters")
        return value.strip()
    if key == "line_id":
        if not isinstance(value, str):
            raise ApiError(400, "line_id must be text")
        value = value.strip()
        if value and not LINE_ID_RE.match(value):
            raise ApiError(400, "line_id is not a valid LINE ID")
        return value
    if key == "line_qr":
        if value is None:
            return None
        if not isinstance(value, str) or not value.startswith(LINE_QR_PREFIX) or len(value) > LINE_QR_MAX:
            raise ApiError(400, "line_qr must be a PNG data URL or null")
        return value
    raise ApiError(400, f"unknown field: {key}")


def save_settings(conn: sqlite3.Connection, data) -> dict:
    """บันทึกเฉพาะฟิลด์ที่ส่งมา (line_qr: ไม่ส่ง = ไม่เปลี่ยน, null = ลบ)"""
    if not isinstance(data, dict):
        raise ApiError(400, "body must be an object")
    data = {k: v for k, v in data.items() if k != "promptpay_masked"}
    clean = {k: _validate(k, v) for k, v in data.items()}
    with transaction(conn):
        conn.executemany(
            "INSERT INTO settings (key, value) VALUES (?, ?)"
            " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            [(k, json.dumps(v, ensure_ascii=False)) for k, v in clean.items()],
        )
    return get_settings(conn)
