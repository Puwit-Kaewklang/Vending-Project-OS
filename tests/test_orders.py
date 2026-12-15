from datetime import datetime, timezone

import pytest

from backend.core import orders
from backend.errors import ApiError


def stock(conn, drink_id):
    return conn.execute("SELECT stock FROM drinks WHERE id = ?", (drink_id,)).fetchone()[0]


def make(conn, clock, *lines):
    return orders.create_order(conn, clock(), [{"drink_id": d, "quantity": q} for d, q in lines])


# ---------- สร้างบิล ----------

def test_create_order_prices_from_db(conn, clock):
    o = make(conn, clock, (3, 2), (1, 1))  # โคล่า 17×2 + น้ำดื่ม 10
    assert o["total"] == 44
    assert o["expires_at"] == "2026-12-15T10:05:00+07:00"
    full = orders.get_order(conn, clock(), o["id"])
    assert full["status"] == "pending"
    assert full["id"] == 1001


def test_create_order_rejects_over_max_items(conn, clock):
    with pytest.raises(ApiError) as e:
        make(conn, clock, (1, 6), (3, 5))
    assert e.value.status == 409


def test_create_order_rejects_insufficient_stock(conn, clock):
    with pytest.raises(ApiError) as e:
        make(conn, clock, (7, 1))  # เกลือแร่ stock 0
    assert e.value.status == 409


def test_create_order_rejects_inactive_drink(conn, clock):
    conn.execute("UPDATE drinks SET is_active = 0 WHERE id = 1")
    with pytest.raises(ApiError) as e:
        make(conn, clock, (1, 1))
    assert e.value.status == 409


def test_create_order_rejects_unknown_drink(conn, clock):
    with pytest.raises(ApiError) as e:
        make(conn, clock, (999, 1))
    assert e.value.status == 409


@pytest.mark.parametrize("items", [
    None, "x", [], [{"drink_id": 1}], [{"drink_id": 1, "quantity": "2"}],
    [{"drink_id": 1, "quantity": True}], [{"drink_id": 1, "quantity": 0}], ["x"],
])
def test_create_order_rejects_bad_items(conn, clock, items):
    with pytest.raises(ApiError) as e:
        orders.create_order(conn, clock(), items)
    assert e.value.status == 400


def test_create_merges_duplicate_lines(conn, clock):
    o = make(conn, clock, (1, 1), (1, 2))
    full = orders.get_order(conn, clock(), o["id"])
    assert full["items"] == [{"drink_id": 1, "name": "น้ำดื่ม", "price": 10, "quantity": 3}]


def test_merged_lines_count_toward_stock(conn, clock):
    with pytest.raises(ApiError):
        make(conn, clock, (8, 3), (8, 3))  # นมเปรี้ยว stock 5


def test_payment_timeout_follows_settings(conn, clock):
    conn.execute("UPDATE settings SET value = '2' WHERE key = 'payment_timeout_min'")
    o = make(conn, clock, (1, 1))
    assert o["expires_at"] == "2026-12-15T10:02:00+07:00"


# ---------- หมดเวลา / ยกเลิก ----------

def test_pending_becomes_expired_after_timeout(conn, clock):
    o = make(conn, clock, (1, 1))
    clock.advance(299)
    assert orders.get_order(conn, clock(), o["id"])["status"] == "pending"
    clock.advance(1)
    assert orders.get_order(conn, clock(), o["id"])["status"] == "expired"


def test_cancel_pending(conn, clock):
    o = make(conn, clock, (1, 1))
    orders.cancel_order(conn, clock(), o["id"])
    assert orders.get_order(conn, clock(), o["id"])["status"] == "cancelled"


def test_cancel_paid_is_noop(conn, clock, door):
    o = make(conn, clock, (1, 1))
    orders.confirm_payment(conn, clock(), o["id"], door, "admin")
    orders.cancel_order(conn, clock(), o["id"])
    assert orders.get_order(conn, clock(), o["id"])["status"] == "paid"


def test_missing_order_404(conn, clock):
    with pytest.raises(ApiError) as e:
        orders.get_order(conn, clock(), 4242)
    assert e.value.status == 404


# ---------- ยืนยันเงินเข้า ----------

def test_confirm_on_time_paid_stock_unlock(conn, clock, door):
    o = make(conn, clock, (3, 2))
    clock.advance(60)
    result = orders.confirm_payment(conn, clock(), o["id"], door, "admin")
    assert result["status"] == "paid"
    assert result["paid_at"] == "2026-12-15T10:01:00+07:00"
    assert stock(conn, 3) == 8
    assert door.unlocks == [("paid", o["id"])]


def test_confirm_twice_unlocks_once(conn, clock, door):
    o = make(conn, clock, (3, 1))
    orders.confirm_payment(conn, clock(), o["id"], door, "admin")
    with pytest.raises(ApiError) as e:
        orders.confirm_payment(conn, clock(), o["id"], door, "api")
    assert e.value.status == 409
    assert len(door.unlocks) == 1
    assert stock(conn, 3) == 9


def test_confirm_after_expiry_is_paid_late(conn, clock, door):
    o = make(conn, clock, (3, 2))
    clock.advance(301)  # ยังไม่มีใครอ่านบิล: pending ที่เลยเวลา
    result = orders.confirm_payment(conn, clock(), o["id"], door, "admin")
    assert result["status"] == "paid_late"
    assert result["paid_at"] is not None
    assert door.unlocks == []
    assert stock(conn, 3) == 10


def test_confirm_cancelled_is_409(conn, clock, door):
    o = make(conn, clock, (1, 1))
    orders.cancel_order(conn, clock(), o["id"])
    with pytest.raises(ApiError) as e:
        orders.confirm_payment(conn, clock(), o["id"], door, "admin")
    assert e.value.status == 409
    assert door.unlocks == []


def test_confirm_when_stock_short_stays_paid(conn, clock, door):
    conn.execute("UPDATE drinks SET stock = 2 WHERE id = 1")
    a = make(conn, clock, (1, 2))
    b = make(conn, clock, (1, 2))  # สร้างได้เพราะยังไม่มีบิลไหนตัดสต็อก
    orders.confirm_payment(conn, clock(), a["id"], door, "admin")
    result = orders.confirm_payment(conn, clock(), b["id"], door, "admin")
    assert result["status"] == "paid"
    assert stock(conn, 1) == 0
    kinds = [r["kind"] for r in conn.execute("SELECT kind FROM events WHERE order_id = ?", (b["id"],))]
    assert "stock_short" in kinds


def test_confirm_logs_source(conn, clock, door):
    o = make(conn, clock, (1, 1))
    orders.confirm_payment(conn, clock(), o["id"], door, "api")
    row = conn.execute(
        "SELECT detail FROM events WHERE kind = 'payment_confirmed' AND order_id = ?", (o["id"],)
    ).fetchone()
    assert "api" in row["detail"]


def test_items_keep_price_at_sale(conn, clock):
    o = make(conn, clock, (3, 1))
    conn.execute("UPDATE drinks SET price = 25, name = 'โคล่าใหม่' WHERE id = 3")
    item = orders.get_order(conn, clock(), o["id"])["items"][0]
    assert item == {"drink_id": 3, "name": "โคล่า", "price": 17, "quantity": 1}


# ---------- จัดการบิลจ่ายช้า ----------

def late_order(conn, clock, door):
    o = make(conn, clock, (3, 2))
    clock.advance(400)
    orders.confirm_payment(conn, clock(), o["id"], door, "admin")
    return o["id"]


def test_resolve_refund(conn, clock, door):
    oid = late_order(conn, clock, door)
    r = orders.resolve_order(conn, clock(), oid, "refund", "โอนคืนแล้ว", door)
    assert r["resolution"]["action"] == "refund"
    assert r["resolution"]["note"] == "โอนคืนแล้ว"
    assert r["resolution"]["resolved_at"] is not None
    assert stock(conn, 3) == 10
    assert door.unlocks == []


def test_resolve_gave_drinks_unlocks_and_deducts(conn, clock, door):
    oid = late_order(conn, clock, door)
    orders.resolve_order(conn, clock(), oid, "gave_drinks", "", door)
    assert stock(conn, 3) == 8
    assert door.unlocks == [("gave_drinks", oid)]


def test_resolve_twice_is_409(conn, clock, door):
    oid = late_order(conn, clock, door)
    orders.resolve_order(conn, clock(), oid, "refund", "", door)
    with pytest.raises(ApiError) as e:
        orders.resolve_order(conn, clock(), oid, "gave_drinks", "", door)
    assert e.value.status == 409


def test_resolve_non_late_is_409(conn, clock, door):
    o = make(conn, clock, (1, 1))
    with pytest.raises(ApiError) as e:
        orders.resolve_order(conn, clock(), o["id"], "refund", "", door)
    assert e.value.status == 409


@pytest.mark.parametrize("action,note", [("burn", ""), ("refund", "x" * 101), ("refund", 5)])
def test_resolve_bad_input_400(conn, clock, door, action, note):
    oid = late_order(conn, clock, door)
    with pytest.raises(ApiError) as e:
        orders.resolve_order(conn, clock(), oid, action, note, door)
    assert e.value.status == 400


# ---------- รายการบิล ----------

def test_list_orders_bkk_day_bounds(conn, clock):
    clock.now = datetime(2026, 12, 14, 16, 59, tzinfo=timezone.utc)  # 14 ธ.ค. 23:59 เวลาไทย
    before = make(conn, clock, (1, 1))
    clock.now = datetime(2026, 12, 14, 17, 30, tzinfo=timezone.utc)  # 15 ธ.ค. 00:30 เวลาไทย
    inside = make(conn, clock, (1, 1))
    ids = [o["id"] for o in orders.list_orders(conn, clock(), "2026-12-15", "2026-12-15")]
    assert ids == [inside["id"]]
    ids = [o["id"] for o in orders.list_orders(conn, clock(), "2026-12-14", "2026-12-15")]
    assert sorted(ids) == [before["id"], inside["id"]]


def test_list_open_late(conn, clock, door):
    a = late_order(conn, clock, door)
    b = late_order(conn, clock, door)
    orders.resolve_order(conn, clock(), b, "refund", "", door)
    make(conn, clock, (1, 1))
    late = orders.list_orders(conn, clock(), status="paid_late", unresolved=True)
    assert [o["id"] for o in late] == [a]


def test_list_orders_shape(conn, clock):
    make(conn, clock, (3, 2))
    o = orders.list_orders(conn, clock(), "2026-12-15", "2026-12-15")[0]
    assert set(o) == {"id", "created_at", "expires_at", "paid_at", "status", "total", "items", "resolution"}
    assert o["created_at"].endswith("+07:00")


def test_unlock_failure_still_returns_paid_and_logs(conn, clock, door):
    def broken(reason, order_id=None):
        raise RuntimeError("GPIO busy")

    door.unlock = broken
    o = make(conn, clock, (1, 1))
    result = orders.confirm_payment(conn, clock(), o["id"], door, "admin")
    assert result["status"] == "paid"
    kinds = [r["kind"] for r in conn.execute("SELECT kind FROM events WHERE order_id = ?", (o["id"],))]
    assert "unlock_failed" in kinds
