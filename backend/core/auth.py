"""บัญชีหลังบ้านและการเข้าสู่ระบบ

- รหัสผ่านเก็บเป็น hash (werkzeug.security) ไม่เก็บตัวจริง
- session เก็บ admin_id + pw_tag (ท้าย hash): เปลี่ยนรหัสผ่านแล้ว session เก่าใช้ไม่ได้ทันที
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

from ..timeutil import to_db, utcnow

USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
PASSWORD_MIN = 8
TAG_LEN = 16


def _tag(password_hash: str) -> str:
    """ค่าที่เก็บใน cookie: hash ของ hash (cookie อ่านได้ ห้ามมีส่วนของ hash รหัสผ่านจริง)"""
    return hashlib.sha256(password_hash.encode()).hexdigest()[:TAG_LEN]


_dummy_hash: str | None = None


def _dummy() -> str:
    """hash หลอกสำหรับชื่อที่ไม่มีอยู่ ให้เวลาตอบเท่ากัน (เดาไม่ได้ว่าชื่อไหนมีจริง)"""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = generate_password_hash(secrets.token_hex(16))
    return _dummy_hash


def set_password(conn: sqlite3.Connection, username: str, password: str) -> None:
    """สร้างบัญชีใหม่ หรือเปลี่ยนรหัสผ่านของบัญชีเดิม"""
    if not isinstance(username, str) or not USERNAME_RE.match(username):
        raise ValueError("ชื่อผู้ใช้ต้องเป็น a-z 0-9 . _ - ยาว 3–32 ตัว")
    if not isinstance(password, str) or len(password) < PASSWORD_MIN:
        raise ValueError(f"รหัสผ่านต้องยาวอย่างน้อย {PASSWORD_MIN} ตัว")
    pw_hash = generate_password_hash(password)
    conn.execute(
        "INSERT INTO admins (username, password_hash, created_at) VALUES (?, ?, ?)"
        " ON CONFLICT (username) DO UPDATE SET password_hash = excluded.password_hash",
        (username, pw_hash, to_db(utcnow())),
    )


def _user(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "username": row["username"], "pw_tag": _tag(row["password_hash"])}


def check_password(conn: sqlite3.Connection, username, password) -> dict | None:
    if not isinstance(username, str) or not isinstance(password, str):
        return None
    row = conn.execute("SELECT * FROM admins WHERE username = ?", (username,)).fetchone()
    if row is None:
        check_password_hash(_dummy(), password)
        return None
    if not check_password_hash(row["password_hash"], password):
        return None
    return _user(row)


def get_admin(conn: sqlite3.Connection, admin_id: int, pw_tag: str) -> dict | None:
    row = conn.execute("SELECT * FROM admins WHERE id = ?", (admin_id,)).fetchone()
    if row is None or not secrets.compare_digest(_tag(row["password_hash"]), pw_tag or ""):
        return None
    return _user(row)


def load_secret_key(config: dict) -> str:
    """CHILLSIP_SECRET_KEY ถ้ามี ไม่งั้นสร้างไฟล์ <DB_PATH>.secret ครั้งแรกแล้วใช้ต่อ"""
    env = os.environ.get("CHILLSIP_SECRET_KEY")
    if env:
        return env
    path = Path(config["DB_PATH"] + ".secret")
    if path.exists():
        return path.read_text(encoding="ascii").strip()
    key = secrets.token_hex(32)
    path.write_text(key, encoding="ascii")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return key


# ---------- กันเดารหัสผ่าน ----------

class LoginThrottle:
    """ผิด MAX_FAILURES ครั้งต่อ IP → ห้ามลองอีก BLOCK_SECONDS (เก็บในหน่วยความจำ รีสตาร์ตแล้วหาย)"""

    MAX_FAILURES = 5
    BLOCK_SECONDS = 300

    def __init__(self):
        self._lock = threading.Lock()
        self._failures: dict[str, list] = {}  # ip → [จำนวนครั้ง, เวลาเริ่มบล็อก]

    def blocked(self, ip: str, now: datetime) -> bool:
        with self._lock:
            entry = self._failures.get(ip)
            if not entry or entry[1] is None:
                return False
            if (now - entry[1]).total_seconds() >= self.BLOCK_SECONDS:
                del self._failures[ip]
                return False
            return True

    def fail(self, ip: str, now: datetime) -> None:
        with self._lock:
            entry = self._failures.setdefault(ip, [0, None])
            entry[0] += 1
            if entry[0] >= self.MAX_FAILURES:
                entry[1] = now

    def reset(self, ip: str) -> None:
        with self._lock:
            self._failures.pop(ip, None)


# ---------- session ----------

def current_admin() -> dict | None:
    """แอดมินที่ล็อกอินอยู่ใน request นี้ (ตรวจกับฐานข้อมูลทุกครั้ง)"""
    from flask import g, session

    from ..db import get_db

    if "admin" not in g:
        admin_id, tag = session.get("admin_id"), session.get("pw_tag")
        g.admin = get_admin(get_db(), admin_id, tag) if admin_id else None
    return g.admin


def start_session(user: dict) -> None:
    from flask import session

    session.clear()
    session.permanent = True
    session["admin_id"] = user["id"]
    session["pw_tag"] = user["pw_tag"]
