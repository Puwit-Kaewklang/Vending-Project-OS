"""เจ้าของร้านที่รับแจ้งเตือนทาง Telegram: น้ำอะไรออกจากตู้ เหลือเท่าไหร่ วันนี้ออกไปแล้วอะไรบ้าง

เชื่อม: หน้าตั้งค่าร้านแสดง QR ที่มีรหัสอายุ 10 นาที → เจ้าของร้านสแกนแล้วกด Start → connect() จดแชทไว้
"""

from __future__ import annotations

import hmac
import logging
import re
import sqlite3
from datetime import datetime

from ..db import transaction
from ..errors import ApiError
from ..timeutil import BKK, bkk_day_bounds, to_api, to_db
from .events import log_event
from .settings_store import get_settings
from .telegram import TelegramBot, sign

log = logging.getLogger("chillsip")

LINK_S = 600  # อายุของ QR เชื่อม: ใครสแกนก็เห็นยอดขาย รูปที่หลุดไปภายหลังจึงต้องใช้ไม่ได้
LINK_RE = re.compile(r"owner-([0-9]{1,12})-([0-9a-f]{16})")


# ---------- เชื่อม / เลิกรับ ----------

def link_code(secret_key: str, now: datetime) -> str:
    """รหัสใน QR เชื่อม: owner-<หมดอายุ>-<ลายเซ็น>"""
    expires = int(now.timestamp()) + LINK_S
    return f"owner-{expires}-{sign(secret_key, f'owner:{expires}')}"


def _link_ok(secret_key: str, now: datetime, code: str) -> bool:
    match = LINK_RE.fullmatch(code)
    return (match is not None
            and hmac.compare_digest(match.group(2), sign(secret_key, f"owner:{match.group(1)}"))
            and now.timestamp() <= int(match.group(1)))


def connect(conn: sqlite3.Connection, now: datetime, secret_key: str, code: str, chat: dict) -> str:
    """มีคนสแกน QR เชื่อมแล้วกด Start → จดแชทไว้ คืนข้อความที่จะตอบ"""
    if not _link_ok(secret_key, now, code):
        return "QR นี้หมดอายุแล้ว กด \"เชื่อม Telegram\" ในหน้าตั้งค่าร้านใหม่อีกครั้ง"
    name = " ".join(filter(None, (chat.get("first_name"), chat.get("last_name")))) or chat.get("title") or "Telegram"
    with transaction(conn):
        conn.execute(
            "INSERT INTO telegram_owners (chat_id, name, added_at) VALUES (?, ?, ?)"
            " ON CONFLICT (chat_id) DO UPDATE SET name = excluded.name, added_at = excluded.added_at",
            (chat["id"], name, to_db(now)),
        )
        log_event(conn, "telegram_owner_added", None, name, at=now)
    return f"✅ เชื่อมกับร้าน {get_settings(conn)['shop_name']} แล้ว น้ำออกจากตู้เมื่อไหร่จะแจ้งที่นี่"


def list_owners(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT id, name, added_at FROM telegram_owners ORDER BY id")
    return [{"id": r["id"], "name": r["name"], "added_at": to_api(r["added_at"])} for r in rows]


def remove_owner(conn: sqlite3.Connection, now: datetime, owner_id: int, by: str) -> None:
    with transaction(conn):
        row = conn.execute("SELECT name FROM telegram_owners WHERE id = ?", (owner_id,)).fetchone()
        if row is None:
            raise ApiError(404, "owner not found")
        conn.execute("DELETE FROM telegram_owners WHERE id = ?", (owner_id,))
        log_event(conn, "telegram_owner_removed", None, f"{row['name']} by={by}", at=now)


# ---------- แจ้งเมื่อน้ำออกจากตู้ ----------

def notify_items_out(conn: sqlite3.Connection, now: datetime, bot: TelegramBot | None, order: dict,
                     out: list[dict], door_ok: bool) -> None:
    """out = รายการที่ตัดสต็อกไป (จาก orders) ห้าม raise: แจ้งเตือนพลาดต้องไม่ทำให้การขายพัง"""
    try:
        owners = conn.execute("SELECT chat_id, name FROM telegram_owners ORDER BY id").fetchall()
        if bot is None or not bot.enabled or not owners:
            return
        text = items_out_text(order, out, _out_today(conn, now), get_settings(conn)["low_stock_threshold"], door_ok)
        for owner in owners:
            bot.send(owner["chat_id"], text, order["id"], f"shop {owner['name']}")
    except Exception:
        log.exception("could not notify the owners about order %s", order["id"])


def _out_today(conn: sqlite3.Connection, now: datetime) -> list[sqlite3.Row]:
    """น้ำที่ออกจากตู้วันนี้ตามเวลาไทย มากไปน้อย (นับตอนประตูปลดล็อก: จ่ายทันเวลา หรือให้น้ำบิลจ่ายช้า)"""
    today = now.astimezone(BKK).date().isoformat()
    day = bkk_day_bounds(today, today)
    return conn.execute(
        "SELECT d.name, SUM(i.quantity) AS bottles"
        " FROM orders o JOIN order_items i ON i.order_id = o.id JOIN drinks d ON d.id = i.drink_id"
        " WHERE (o.status = 'paid' AND o.paid_at >= ? AND o.paid_at < ?)"
        " OR (o.resolution_action = 'gave_drinks' AND o.resolved_at >= ? AND o.resolved_at < ?)"
        " GROUP BY d.id ORDER BY bottles DESC, d.sort_order",
        (*day, *day),
    ).fetchall()


def items_out_text(order: dict, out: list[dict], today: list, low_stock: int, door_ok: bool) -> str:
    if not door_ok:
        lines = [f"⚠️ ประตูไม่เปิด ลูกค้ายังหยิบน้ำไม่ได้ (บิล #{order['id']})", "ลองกด \"ปลดล็อกประตู\" ในหลังบ้าน"]
    elif order["status"] == "paid_late":
        lines = [f"📦 ให้น้ำลูกค้าที่จ่ายช้าแล้ว (บิล #{order['id']})"]
    else:
        lines = [f"📦 น้ำออกจากตู้ (บิล #{order['id']})"]
    lines += [f"• {i['name']} × {i['quantity']} ({_left_text(i['left'], low_stock)})" for i in out]
    lines += [f"รวม {order['total']} บาท", ""]
    lines.append(f"วันนี้ออกไปแล้ว {sum(t['bottles'] for t in today)} ขวด: "
                 + ", ".join(f"{t['name']} {t['bottles']}" for t in today))
    return "\n".join(lines)


def _left_text(left: int, low_stock: int) -> str:
    if left < 0:
        return f"⚠️ ในตู้มีไม่พอ ขาด {-left} ขวด"
    if left == 0:
        return "⚠️ หมดแล้ว"
    return f"เหลือ {left} ขวด" + (" ⚠️ ใกล้หมด" if left <= low_stock else "")
