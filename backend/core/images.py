"""รูปน้ำ: รับ JPEG แบบ data URL จากหลังบ้าน เก็บเป็นไฟล์ในโฟลเดอร์ images/

เก็บเป็นไฟล์ (ไม่ใช่ data URL ในฐานข้อมูล) เพื่อให้ /api/drinks เบา และเบราว์เซอร์ cache รูปได้
ชื่อไฟล์สุ่มใหม่ทุกครั้งที่เปลี่ยนรูป เบราว์เซอร์จึงไม่ค้างรูปเก่า
"""

from __future__ import annotations

import base64
import binascii
import re
import secrets
from pathlib import Path

from ..errors import ApiError

PREFIX = "data:image/jpeg;base64,"
MAX_BYTES = 1024 * 1024  # หลังถอด base64 (หน้าเว็บย่อเหลือ ~50–100 KB อยู่แล้ว)
URL_PREFIX = "/images/"
NAME_RE = re.compile(r"^drink-\d+-[0-9a-f]{12}\.jpg$")


def decode(value) -> bytes:
    """ตรวจ data URL แล้วคืน bytes ของ JPEG (ผิดรูปแบบ → 400)"""
    if not isinstance(value, str) or not value.startswith(PREFIX):
        raise ApiError(400, "image must be a JPEG data URL or null")
    body = value[len(PREFIX):]
    if len(body) > MAX_BYTES * 4 // 3 + 4:
        raise ApiError(400, "image is too large (max 1 MB)")
    try:
        data = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError):
        raise ApiError(400, "image is not valid base64")
    if not data.startswith(b"\xff\xd8\xff"):
        raise ApiError(400, "image must be a JPEG")
    if len(data) > MAX_BYTES:
        raise ApiError(400, "image is too large (max 1 MB)")
    return data


def save(images_dir: str, drink_id: int, data: bytes) -> str:
    """เขียนไฟล์ใหม่ คืน image_url"""
    folder = Path(images_dir)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"drink-{drink_id}-{secrets.token_hex(6)}.jpg"
    (folder / name).write_bytes(data)
    return URL_PREFIX + name


def delete(images_dir: str, url: str) -> None:
    """ลบไฟล์ของ image_url (เฉพาะไฟล์ที่ระบบนี้สร้าง)"""
    if not url or not url.startswith(URL_PREFIX):
        return
    name = url[len(URL_PREFIX):]
    if NAME_RE.match(name):
        (Path(images_dir) / name).unlink(missing_ok=True)
