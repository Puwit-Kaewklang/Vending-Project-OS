"""รายการน้ำ: อ่าน / เพิ่ม / แก้ / เรียงลำดับ"""

from __future__ import annotations

import sqlite3

from .errors import ApiError


def _row_to_drink(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "size_ml": row["size_ml"],
        "price": row["price"],
        "image_url": row["image_url"],
        "stock": row["stock"],
        "is_active": bool(row["is_active"]),
        "sort_order": row["sort_order"],
    }


def list_drinks(conn: sqlite3.Connection, active_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM drinks"
    if active_only:
        sql += " WHERE is_active = 1"
    sql += " ORDER BY sort_order, id"
    return [_row_to_drink(r) for r in conn.execute(sql)]


def get_drink(conn: sqlite3.Connection, drink_id: int) -> dict:
    row = conn.execute("SELECT * FROM drinks WHERE id = ?", (drink_id,)).fetchone()
    if row is None:
        raise ApiError(404, "drink not found")
    return _row_to_drink(row)
