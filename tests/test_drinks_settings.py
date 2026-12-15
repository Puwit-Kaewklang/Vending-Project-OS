import pytest

from backend.core import drinks, settings_store
from backend.errors import ApiError

PNG = "data:image/png;base64,iVBORw0KGgo="


# ---------- น้ำ ----------

def test_create_drink_defaults(conn):
    d = drinks.create_drink(conn, {"name": "  โซดา ", "size_ml": 325, "price": 12, "stock": 4})
    assert d["name"] == "โซดา"
    assert d["is_active"] is True
    assert d["image_url"] == ""
    assert d["sort_order"] == 9


def test_create_drink_requires_all_fields(conn):
    with pytest.raises(ApiError) as e:
        drinks.create_drink(conn, {"name": "โซดา", "price": 12, "stock": 4})
    assert e.value.status == 400


def test_update_drink_partial(conn):
    d = drinks.update_drink(conn, 1, {"stock": 9})
    assert d["stock"] == 9 and d["price"] == 10
    d = drinks.update_drink(conn, 1, {"is_active": False})
    assert d["is_active"] is False


@pytest.mark.parametrize("patch", [
    {"price": 0}, {"price": 1000}, {"stock": -1}, {"stock": 1000}, {"size_ml": 0},
    {"size_ml": 10000}, {"name": "x" * 41}, {"name": "   "}, {"price": True},
    {"price": "10"}, {"is_active": "yes"}, {"color": "red"}, {},
])
def test_update_drink_rejects_bad_values(conn, patch):
    with pytest.raises(ApiError) as e:
        drinks.update_drink(conn, 1, patch)
    assert e.value.status == 400


def test_update_missing_drink_404(conn):
    with pytest.raises(ApiError) as e:
        drinks.update_drink(conn, 999, {"stock": 1})
    assert e.value.status == 404


def test_reorder_sets_sort_order(conn):
    drinks.reorder(conn, [3, 1, 2, 4, 5, 6, 7, 8])
    assert [d["id"] for d in drinks.list_drinks(conn)][:3] == [3, 1, 2]
    assert drinks.get_drink(conn, 3)["sort_order"] == 1


@pytest.mark.parametrize("ids", [[3, 1, 2], [1, 1, 2, 3, 4, 5, 6, 7], "x", [1, 2, 3, 4, 5, 6, 7, 8, 9]])
def test_reorder_requires_all_ids(conn, ids):
    with pytest.raises(ApiError) as e:
        drinks.reorder(conn, ids)
    assert e.value.status == 400


# ---------- ค่าตั้งร้าน ----------

VALID = {
    "shop_name": "ร้านป้า",
    "payment_timeout_min": 3,
    "max_items": 6,
    "low_stock_threshold": 2,
    "contact_text": "โทรหาเจ้าของร้าน",
    "line_id": "@shop.1",
}


def test_save_settings_roundtrip(conn):
    saved = settings_store.save_settings(conn, dict(VALID))
    assert saved == {**VALID, "line_qr": None}
    assert settings_store.get_settings(conn) == saved


def test_line_qr_absent_keeps_null_clears(conn):
    settings_store.save_settings(conn, {**VALID, "line_qr": PNG})
    assert settings_store.save_settings(conn, dict(VALID))["line_qr"] == PNG
    assert settings_store.save_settings(conn, {**VALID, "line_qr": None})["line_qr"] is None


def test_promptpay_masked_is_ignored(conn):
    saved = settings_store.save_settings(conn, {**VALID, "promptpay_masked": "0999999999"})
    assert "promptpay_masked" not in saved


@pytest.mark.parametrize("patch", [
    {"shop_name": ""}, {"shop_name": "x" * 31}, {"payment_timeout_min": 0},
    {"payment_timeout_min": 16}, {"max_items": 21}, {"low_stock_threshold": 0},
    {"contact_text": "x" * 81}, {"line_id": "@a"}, {"line_id": "bad id!"},
    {"line_qr": "http://evil/x.png"}, {"line_qr": "data:image/png;base64," + "A" * 200_001},
    {"max_items": True}, {"unknown": 1},
])
def test_settings_rejects_bad_values(conn, patch):
    with pytest.raises(ApiError) as e:
        settings_store.save_settings(conn, {**VALID, **patch})
    assert e.value.status == 400


def test_empty_line_id_allowed(conn):
    assert settings_store.save_settings(conn, {**VALID, "line_id": ""})["line_id"] == ""


def test_public_settings_hides_admin_fields(conn):
    pub = settings_store.public_settings(conn)
    assert "low_stock_threshold" not in pub
    assert "promptpay_masked" not in pub
    assert set(pub) == {"shop_name", "max_items", "payment_timeout_min", "contact_text", "line_id", "line_qr"}


def test_admin_settings_masks_promptpay(conn):
    s = settings_store.admin_settings(conn, "0812345678")
    assert s["promptpay_masked"] == "xxx-xxx-5678"
    assert s["low_stock_threshold"] == 3


# ---------- ปรับสต็อกหลายรายการ (ส่วนต่าง) ----------

def stock(conn, i):
    return drinks.get_drink(conn, i)["stock"]


def test_adjust_stock_applies_deltas(conn):
    before1, before2 = stock(conn, 1), stock(conn, 2)
    out = drinks.adjust_stock(conn, [{"id": 1, "delta": 5}, {"id": 2, "delta": -1}], by="owner")
    assert [d["id"] for d in out] == [1, 2]
    assert stock(conn, 1) == before1 + 5 and stock(conn, 2) == before2 - 1


def test_adjust_stock_keeps_concurrent_sale(conn):
    drinks.update_drink(conn, 1, {"stock": 10})
    # เจ้าของร้านเห็น 10 กด + เป็น 15 ระหว่างนั้นขายไป 2
    conn.execute("UPDATE drinks SET stock = stock - 2 WHERE id = 1")
    out = drinks.adjust_stock(conn, [{"id": 1, "delta": 5}], by="owner")
    assert out[0]["stock"] == 13


def test_adjust_stock_clamps(conn):
    drinks.update_drink(conn, 1, {"stock": 2})
    drinks.update_drink(conn, 2, {"stock": 998})
    out = drinks.adjust_stock(conn, [{"id": 1, "delta": -5}, {"id": 2, "delta": 5}], by="owner")
    assert [d["stock"] for d in out] == [0, 999]


def test_adjust_stock_is_all_or_nothing(conn):
    before = stock(conn, 1)
    with pytest.raises(ApiError) as e:
        drinks.adjust_stock(conn, [{"id": 1, "delta": 5}, {"id": 999, "delta": 1}], by="owner")
    assert e.value.status == 404
    assert stock(conn, 1) == before


@pytest.mark.parametrize("changes", [
    None, [], "x", [{"id": 1}], [{"delta": 1}], [{"id": 1, "delta": "5"}], [{"id": 1, "delta": True}],
    [{"id": True, "delta": 1}], [{"id": 1, "delta": 1000}], [{"id": 1, "delta": -1000}],
    [{"id": 1, "delta": 1}, {"id": 1, "delta": 2}], [{"id": 1, "delta": 1, "x": 0}], [5],
    [{"id": i, "delta": 1} for i in range(1, 202)],
])
def test_adjust_stock_rejects_bad_input(conn, changes):
    with pytest.raises(ApiError) as e:
        drinks.adjust_stock(conn, changes, by="owner")
    assert e.value.status == 400


def test_adjust_stock_logs_event(conn):
    drinks.update_drink(conn, 1, {"stock": 10})
    drinks.adjust_stock(conn, [{"id": 1, "delta": 3}], by="owner")
    row = conn.execute("SELECT kind, detail FROM events ORDER BY id DESC LIMIT 1").fetchone()
    assert row["kind"] == "stock_adjusted"
    assert "10 → 13" in row["detail"] and "+3" in row["detail"] and "by=owner" in row["detail"]


def test_adjust_stock_zero_delta_skips_event(conn):
    n = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    drinks.adjust_stock(conn, [{"id": 1, "delta": 0}], by="owner")
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == n
