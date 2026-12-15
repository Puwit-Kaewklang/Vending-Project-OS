"""ค่าตั้งร้าน (ตาราง settings เก็บค่าเป็น JSON)"""

from __future__ import annotations

import json
import sqlite3

from .db import DEFAULT_SETTINGS


def get_settings(conn: sqlite3.Connection) -> dict:
    data = dict(DEFAULT_SETTINGS)
    for row in conn.execute("SELECT key, value FROM settings"):
        if row["key"] in data:
            data[row["key"]] = json.loads(row["value"])
    return data
