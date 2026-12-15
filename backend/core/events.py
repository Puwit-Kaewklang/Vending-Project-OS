"""Event log ใน SQLite: ลำดับเหตุการณ์ของบิลและประตู ให้เจ้าของร้านตรวจย้อนหลังได้"""

from __future__ import annotations

import logging
import sqlite3

from ..timeutil import to_db, utcnow

log = logging.getLogger("chillsip")


def log_event(conn: sqlite3.Connection, kind: str, order_id: int | None = None,
              detail: str = "", at=None) -> None:
    conn.execute(
        "INSERT INTO events (at, kind, order_id, detail) VALUES (?, ?, ?, ?)",
        (to_db(at or utcnow()), kind, order_id, detail),
    )
    log.info("event %s order=%s %s", kind, order_id, detail)
