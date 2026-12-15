"""บัญชีหลังบ้านและการเข้าสู่ระบบ

- รหัสผ่านเก็บเป็น hash (werkzeug.security) ไม่เก็บตัวจริง
- session เก็บ admin_id + pw_tag (ท้าย hash): เปลี่ยนรหัสผ่านแล้ว session เก่าใช้ไม่ได้ทันที
"""

from __future__ import annotations

import os
import re
import secrets
import sqlite3
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

from .timeutil import to_db, utcnow

USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
PASSWORD_MIN = 8
TAG_LEN = 16


def _tag(password_hash: str) -> str:
    return password_hash[-TAG_LEN:]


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
    if row is None or not check_password_hash(row["password_hash"], password):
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
