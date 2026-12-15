"""การเชื่อมต่อ SQLite: หนึ่ง connection ต่อหนึ่ง request (เก็บใน flask.g)

isolation_level=None → ไม่เปิด transaction เอง ใช้ with transaction(conn) เมื่อต้องการ
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import current_app, g

SCHEMA = Path(__file__).with_name("schema.sql")

DEFAULT_SETTINGS = {
    "shop_name": "ChillSip",
    "payment_timeout_min": 5,
    "max_items": 10,
    "low_stock_threshold": 3,
    "contact_text": "",
    "line_id": "",
    "line_qr": None,
}

FIRST_ORDER_ID = 1001


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=5, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect(current_app.config["DB_PATH"])
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection, immediate: bool = True):
    """BEGIN IMMEDIATE จองสิทธิ์เขียนก่อน กันสอง request ตัดสต็อกพร้อมกัน"""
    conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def init_db(conn: sqlite3.Connection, seed_path: str) -> None:
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    with transaction(conn):
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, json.dumps(value, ensure_ascii=False)),
            )
        # เลขบิลเริ่มที่ 1001 (ตรงกับข้อมูลจำลองของหน้าเว็บ)
        if conn.execute("SELECT 1 FROM sqlite_sequence WHERE name = 'orders'").fetchone() is None:
            conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('orders', ?)", (FIRST_ORDER_ID - 1,))
        if conn.execute("SELECT COUNT(*) FROM drinks").fetchone()[0] == 0:
            _seed_drinks(conn, seed_path)


def _seed_drinks(conn, seed_path):
    path = Path(seed_path)
    if not path.exists():
        return
    drinks = json.loads(path.read_text(encoding="utf-8"))
    for i, d in enumerate(drinks, start=1):
        conn.execute(
            "INSERT INTO drinks (id, name, size_ml, price, image_url, stock, is_active, sort_order)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (d["id"], d["name"], d["size_ml"], d["price"], d.get("image_url", ""),
             d.get("stock", 0), 1 if d.get("is_active", True) else 0, d.get("sort_order", i)),
        )
