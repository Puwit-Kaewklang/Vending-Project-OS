"""เวลา: เก็บในฐานข้อมูลเป็น UTC ส่งออก API เป็นเวลาไทย (+07:00)

ใช้ offset คงที่แทน zoneinfo เพราะไทยไม่มี daylight saving และ Windows ไม่มี tzdata ติดมา
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

BKK = timezone(timedelta(hours=7))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_db(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def from_db(s: str) -> datetime:
    return datetime.fromisoformat(s)


def to_api(value) -> str | None:
    if value is None:
        return None
    dt = from_db(value) if isinstance(value, str) else value
    return dt.astimezone(BKK).replace(microsecond=0).isoformat()


def parse_day(s: str) -> date:
    """'YYYY-MM-DD' → date; ValueError ถ้ารูปแบบผิด"""
    if not isinstance(s, str) or len(s) != 10:
        raise ValueError(s)
    return date.fromisoformat(s)


def bkk_day_bounds(from_date: str, to_date: str) -> tuple[str, str]:
    """ช่วงวันที่ตามเวลาไทย (รวมวันสุดท้าย) → [start, end) เป็นสตริง UTC สำหรับเทียบใน SQL"""
    start = datetime.combine(parse_day(from_date), time(0), BKK)
    end = datetime.combine(parse_day(to_date) + timedelta(days=1), time(0), BKK)
    return to_db(start), to_db(end)
