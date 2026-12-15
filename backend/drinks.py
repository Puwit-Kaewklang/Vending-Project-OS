"""รายการน้ำ: อ่าน / เพิ่ม / แก้ / เรียงลำดับ"""

from __future__ import annotations

import sqlite3

from .db import transaction
from .errors import ApiError
from .events import log_event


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


# ---------- ตรวจข้อมูล (ช่วงตาม frontend/API.md) ----------

INT_RANGES = {"size_ml": (1, 9999), "price": (1, 999), "stock": (0, 999)}
NAME_MAX = 40
EDITABLE = ("name", "size_ml", "price", "stock", "is_active")


def _clean(patch: dict) -> dict:
    """ตรวจเฉพาะฟิลด์ที่ส่งมา คืนค่าที่พร้อมเขียนลงฐานข้อมูล"""
    if not isinstance(patch, dict):
        raise ApiError(400, "body must be an object")
    unknown = set(patch) - set(EDITABLE)
    if unknown:
        raise ApiError(400, f"unknown fields: {', '.join(sorted(unknown))}")
    out = {}
    for key, value in patch.items():
        if key == "name":
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= NAME_MAX:
                raise ApiError(400, f"name must be 1-{NAME_MAX} characters")
            out[key] = value.strip()
        elif key == "is_active":
            if not isinstance(value, bool):
                raise ApiError(400, "is_active must be true or false")
            out[key] = int(value)
        else:
            lo, hi = INT_RANGES[key]
            if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
                raise ApiError(400, f"{key} must be an integer {lo}-{hi}")
            out[key] = value
    return out


def create_drink(conn: sqlite3.Connection, data) -> dict:
    fields = ("name", "size_ml", "price", "stock")
    if not isinstance(data, dict) or any(f not in data for f in fields):
        raise ApiError(400, "name, size_ml, price and stock are required")
    clean = _clean({f: data[f] for f in fields})
    next_order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM drinks").fetchone()[0]
    cur = conn.execute(
        "INSERT INTO drinks (name, size_ml, price, stock, image_url, is_active, sort_order)"
        " VALUES (?, ?, ?, ?, '', 1, ?)",
        (clean["name"], clean["size_ml"], clean["price"], clean["stock"], next_order),
    )
    return get_drink(conn, cur.lastrowid)


def update_drink(conn: sqlite3.Connection, drink_id: int, patch) -> dict:
    clean = _clean(patch)
    if not clean:
        raise ApiError(400, "nothing to update")
    get_drink(conn, drink_id)  # 404 ถ้าไม่มี
    sets = ", ".join(f"{k} = ?" for k in clean)
    conn.execute(f"UPDATE drinks SET {sets} WHERE id = ?", (*clean.values(), drink_id))
    return get_drink(conn, drink_id)


def reorder(conn: sqlite3.Connection, ids) -> None:
    """ids = id ของน้ำทุกตัวเรียงตามลำดับใหม่ → sort_order 1, 2, 3, …"""
    all_ids = {r[0] for r in conn.execute("SELECT id FROM drinks")}
    if (not isinstance(ids, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids)
            or len(ids) != len(set(ids)) or set(ids) != all_ids):
        raise ApiError(400, "ids must list every drink exactly once")
    with transaction(conn):
        conn.executemany("UPDATE drinks SET sort_order = ? WHERE id = ?",
                         [(pos, i) for pos, i in enumerate(ids, start=1)])


MAX_STOCK_CHANGES = 200
STOCK_DELTA = (-999, 999)


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def adjust_stock(conn: sqlite3.Connection, changes, by: str) -> list[dict]:
    """บวกส่วนต่างเข้ากับสต็อกปัจจุบัน หลายรายการในครั้งเดียว (สำเร็จทั้งหมดหรือไม่บันทึกเลย)

    ส่งส่วนต่างแทนตัวเลขสุดท้าย เพื่อไม่ให้ทับยอดที่ลูกค้าซื้อระหว่างเจ้าของร้านกำลังแก้
    changes = [{"id": 3, "delta": 5}, ...] → คืนน้ำที่แก้แล้วตามลำดับเดิม
    """
    if not isinstance(changes, list) or not 1 <= len(changes) <= MAX_STOCK_CHANGES:
        raise ApiError(400, f"changes must be a list of 1-{MAX_STOCK_CHANGES} items")
    lo, hi = STOCK_DELTA
    for c in changes:
        if (not isinstance(c, dict) or set(c) != {"id", "delta"} or not _is_int(c["id"])
                or not _is_int(c["delta"]) or not lo <= c["delta"] <= hi):
            raise ApiError(400, f"each change must be {{id, delta}} with delta {lo}..{hi}")
    ids = [c["id"] for c in changes]
    if len(ids) != len(set(ids)):
        raise ApiError(400, "each drink may appear once")

    smin, smax = INT_RANGES["stock"]
    with transaction(conn):
        for c in changes:
            row = conn.execute("SELECT name, stock FROM drinks WHERE id = ?", (c["id"],)).fetchone()
            if row is None:
                raise ApiError(404, f"drink {c['id']} not found")
            if c["delta"] == 0:
                continue
            new = min(max(row["stock"] + c["delta"], smin), smax)
            conn.execute("UPDATE drinks SET stock = ? WHERE id = ?", (new, c["id"]))
            log_event(conn, "stock_adjusted", None,
                      f"drink={c['id']} {row['name']}: {row['stock']} → {new} ({c['delta']:+d}) by={by}")
    return [get_drink(conn, i) for i in ids]
