"""กติกาของบิล

pending ──เงินเข้าก่อนหมดเวลา──▶ paid        (ตัดสต็อก + ปลดล็อกประตู)
   ├──ลูกค้ายกเลิก──▶ cancelled
   └──หมดเวลา──▶ expired ──เงินเข้าทีหลัง──▶ paid_late  (ไม่เปิดประตู เจ้าของร้านจัดการ)

backend เป็นคนตัดสินว่าหมดเวลาจาก expires_at: ทุกครั้งที่อ่านบิลจะเรียก expire_due() ก่อน
ทุกช่องทางยืนยันเงิน (หลังบ้าน / API ภายนอก) ต้องผ่าน confirm_payment() ที่เดียว
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta

from ..db import transaction
from ..errors import ApiError
from . import owners
from .events import log_event
from .settings_store import get_settings
from ..timeutil import bkk_day_bounds, to_api, to_db

STATUSES = ("pending", "paid", "cancelled", "expired", "paid_late")
ACTIONS = ("refund", "gave_drinks")
NOTE_MAX = 100

log = logging.getLogger("chillsip")


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


# ---------- สร้าง ----------

def _parse_items(items) -> dict[int, int]:
    """ตรวจรูปแบบ แล้วรวมบรรทัดที่ drink_id ซ้ำ → {drink_id: quantity}"""
    if not isinstance(items, list) or not items:
        raise ApiError(400, "items must be a non-empty list")
    merged: dict[int, int] = {}
    for line in items:
        if not isinstance(line, dict):
            raise ApiError(400, "each item must be an object")
        drink_id, qty = line.get("drink_id"), line.get("quantity")
        if not _is_int(drink_id) or not _is_int(qty) or qty < 1:
            raise ApiError(400, "drink_id and quantity must be positive integers")
        merged[drink_id] = merged.get(drink_id, 0) + qty
    return merged


def create_order(conn: sqlite3.Connection, now: datetime, items) -> dict:
    wanted = _parse_items(items)
    settings = get_settings(conn)
    if sum(wanted.values()) > settings["max_items"]:
        raise ApiError(409, f"at most {settings['max_items']} bottles per order")

    expires = now + timedelta(minutes=settings["payment_timeout_min"])
    with transaction(conn):
        lines = []
        for drink_id, qty in wanted.items():
            d = conn.execute("SELECT * FROM drinks WHERE id = ?", (drink_id,)).fetchone()
            if d is None or not d["is_active"]:
                raise ApiError(409, f"drink {drink_id} is not available")
            if d["stock"] < qty:
                raise ApiError(409, f"not enough stock for drink {drink_id}")
            lines.append((drink_id, d["name"], d["price"], qty))  # ราคาจากฐานข้อมูลเท่านั้น
        total = sum(price * qty for _, _, price, qty in lines)
        cur = conn.execute(
            "INSERT INTO orders (total, status, created_at, expires_at) VALUES (?, 'pending', ?, ?)",
            (total, to_db(now), to_db(expires)),
        )
        order_id = cur.lastrowid
        conn.executemany(
            "INSERT INTO order_items (order_id, drink_id, name, unit_price, quantity) VALUES (?, ?, ?, ?, ?)",
            [(order_id, *line) for line in lines],
        )
        log_event(conn, "order_created", order_id, f"total={total}", at=now)
    return {"id": order_id, "total": total, "expires_at": to_api(expires)}


# ---------- อ่าน ----------

def expire_due(conn: sqlite3.Connection, now: datetime) -> None:
    conn.execute(
        "UPDATE orders SET status = 'expired' WHERE status = 'pending' AND expires_at <= ?",
        (to_db(now),),
    )


def _to_dict(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    items = [
        {"drink_id": i["drink_id"], "name": i["name"], "price": i["unit_price"], "quantity": i["quantity"]}
        for i in conn.execute(
            "SELECT * FROM order_items WHERE order_id = ? ORDER BY id", (row["id"],)
        )
    ]
    resolution = None
    if row["resolution_action"]:
        resolution = {
            "action": row["resolution_action"],
            "note": row["resolution_note"] or "",
            "resolved_at": to_api(row["resolved_at"]),
        }
    return {
        "id": row["id"],
        "created_at": to_api(row["created_at"]),
        "expires_at": to_api(row["expires_at"]),
        "paid_at": to_api(row["paid_at"]),
        "status": row["status"],
        "total": row["total"],
        "items": items,
        "resolution": resolution,
    }


def _fetch(conn: sqlite3.Connection, order_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if row is None:
        raise ApiError(404, "order not found")
    return row


def get_order(conn: sqlite3.Connection, now: datetime, order_id: int) -> dict:
    expire_due(conn, now)
    return _to_dict(conn, _fetch(conn, order_id))


def list_orders(conn: sqlite3.Connection, now: datetime, from_date: str | None = None,
                to_date: str | None = None, status: str | None = None,
                unresolved: bool = False) -> list[dict]:
    expire_due(conn, now)
    where, args = [], []
    if from_date or to_date:
        try:
            start, end = bkk_day_bounds(from_date or to_date, to_date or from_date)
        except ValueError:
            raise ApiError(400, "dates must be YYYY-MM-DD")
        where.append("created_at >= ? AND created_at < ?")
        args += [start, end]
    if status:
        if status not in STATUSES:
            raise ApiError(400, "unknown status")
        where.append("status = ?")
        args.append(status)
    if unresolved:
        where.append("resolution_action IS NULL")
    sql = "SELECT * FROM orders"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC"
    return [_to_dict(conn, r) for r in conn.execute(sql, args).fetchall()]


# ---------- ยกเลิก ----------

def cancel_order(conn: sqlite3.Connection, now: datetime, order_id: int) -> None:
    """ยกเลิกได้เฉพาะ pending; สถานะอื่นไม่ทำอะไร (หน้าตู้อาจกดยกเลิกพร้อมกับที่บิลหมดเวลา)"""
    with transaction(conn):
        expire_due(conn, now)
        row = _fetch(conn, order_id)
        if row["status"] == "pending":
            conn.execute("UPDATE orders SET status = 'cancelled' WHERE id = ?", (order_id,))
            log_event(conn, "order_cancelled", order_id, at=now)


# ---------- ตัดสต็อก ----------

def _deduct_stock(conn: sqlite3.Connection, order_id: int, now: datetime) -> list[dict]:
    """ตัดสต็อกตามบิล ไม่ให้ต่ำกว่า 0; ถ้าไม่พอบันทึก stock_short ให้เจ้าของร้านเห็น

    คืนรายการที่ออกจากตู้ [{name, quantity, left}] left ติดลบ = ในตู้มีไม่พอ
    """
    out = []
    for item in conn.execute(
        "SELECT oi.drink_id, oi.name, oi.quantity, d.stock FROM order_items oi"
        " JOIN drinks d ON d.id = oi.drink_id WHERE oi.order_id = ? ORDER BY oi.id", (order_id,)
    ).fetchall():
        if item["stock"] < item["quantity"]:
            log_event(conn, "stock_short", order_id,
                      f"drink={item['drink_id']} need={item['quantity']} have={item['stock']}", at=now)
        conn.execute(
            "UPDATE drinks SET stock = MAX(stock - ?, 0) WHERE id = ?",
            (item["quantity"], item["drink_id"]),
        )
        out.append({"name": item["name"], "quantity": item["quantity"], "left": item["stock"] - item["quantity"]})
    return out


def _hand_over(conn: sqlite3.Connection, lock, telegram, reason: str, order_id: int, out: list[dict],
               now: datetime) -> None:
    """ปลดล็อกหลัง commit แล้ว และบอกเจ้าของร้านว่าน้ำอะไรออกไป (out จาก _deduct_stock)

    ถ้าฮาร์ดแวร์พัง บิลยังถูกต้อง แค่บันทึกและแจ้งให้เจ้าของร้านเห็น
    """
    try:
        lock.unlock(reason, order_id)
        door_ok = True
    except Exception as err:
        door_ok = False
        log.exception("unlock failed for order %s", order_id)
        log_event(conn, "unlock_failed", order_id, f"{reason}: {err}", at=now)
    owners.notify_items_out(conn, now, telegram, get_order(conn, now, order_id), out, door_ok)


# ---------- ยืนยันเงินเข้า ----------

def confirm_payment(conn: sqlite3.Connection, now: datetime, order_id: int, lock, source: str,
                    telegram=None) -> dict:
    """ทุกช่องทางที่บอกว่า "เงินเข้าแล้ว" ต้องมาที่นี่

    ทันเวลา → paid + ตัดสต็อก + ปลดล็อก + แจ้งเจ้าของร้าน, หมดเวลาแล้ว → paid_late (ไม่เปิดประตู ไม่แจ้ง)
    สถานะอื่น (จ่ายแล้ว / ยกเลิก) → 409 ประตูจึงไม่มีทางเปิดซ้ำ
    """
    with transaction(conn):
        expire_due(conn, now)
        row = _fetch(conn, order_id)
        if row["status"] == "pending":
            new_status = "paid"
            conn.execute("UPDATE orders SET status = 'paid', paid_at = ? WHERE id = ?", (to_db(now), order_id))
            out = _deduct_stock(conn, order_id, now)
        elif row["status"] == "expired":
            new_status = "paid_late"
            conn.execute("UPDATE orders SET status = 'paid_late', paid_at = ? WHERE id = ?",
                         (to_db(now), order_id))
        else:
            raise ApiError(409, f"order is {row['status']}")
        log_event(conn, "payment_confirmed", order_id, f"source={source} status={new_status}", at=now)

    if new_status == "paid":
        _hand_over(conn, lock, telegram, "paid", order_id, out, now)
    return get_order(conn, now, order_id)


# ---------- จัดการบิลจ่ายช้า ----------

def resolve_order(conn: sqlite3.Connection, now: datetime, order_id: int, action, note, lock,
                  telegram=None) -> dict:
    if action not in ACTIONS:
        raise ApiError(400, "action must be refund or gave_drinks")
    if note is None:
        note = ""
    if not isinstance(note, str) or len(note.strip()) > NOTE_MAX:
        raise ApiError(400, f"note must be text up to {NOTE_MAX} characters")
    note = note.strip()

    with transaction(conn):
        row = _fetch(conn, order_id)
        if row["status"] != "paid_late" or row["resolution_action"]:
            raise ApiError(409, "only unresolved late payments can be resolved")
        conn.execute(
            "UPDATE orders SET resolution_action = ?, resolution_note = ?, resolved_at = ? WHERE id = ?",
            (action, note, to_db(now), order_id),
        )
        if action == "gave_drinks":
            out = _deduct_stock(conn, order_id, now)
        log_event(conn, "late_resolved", order_id, f"action={action}", at=now)

    if action == "gave_drinks":
        _hand_over(conn, lock, telegram, "gave_drinks", order_id, out, now)
    return get_order(conn, now, order_id)
