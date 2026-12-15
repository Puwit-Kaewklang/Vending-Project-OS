def test_index_served(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b"<html" in res.data


def test_admin_served(client):
    res = client.get("/admin/")
    assert res.status_code == 200
    assert b"<html" in res.data


def test_static_file_served(client):
    res = client.get("/admin/admin.css")
    assert res.status_code == 200


def test_seeded_drinks(conn):
    rows = conn.execute("SELECT id, stock FROM drinks ORDER BY id").fetchall()
    assert len(rows) == 8
    assert rows[6]["stock"] == 0
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0


def test_default_settings_seeded(conn):
    keys = {r["key"] for r in conn.execute("SELECT key FROM settings")}
    assert {"shop_name", "payment_timeout_min", "max_items", "low_stock_threshold",
            "contact_text", "line_id", "line_qr"} <= keys


def test_unknown_api_is_json_404(client):
    res = client.get("/api/nope")
    assert res.status_code == 404
    assert res.is_json
    assert "error" in res.get_json()


def test_bkk_day_bounds():
    from backend.timeutil import bkk_day_bounds

    start, end = bkk_day_bounds("2026-12-15", "2026-12-15")
    assert start == "2026-12-14T17:00:00+00:00"
    assert end == "2026-12-15T17:00:00+00:00"


def test_to_api_is_bangkok_time():
    from backend.timeutil import to_api

    assert to_api("2026-12-15T09:24:00+00:00") == "2026-12-15T16:24:00+07:00"


def test_gpio_mode_requires_promptpay_id(tmp_path, monkeypatch):
    import pytest
    from backend import create_app

    monkeypatch.delenv("CHILLSIP_PROMPTPAY_ID", raising=False)
    with pytest.raises(RuntimeError):
        create_app({"DB_PATH": str(tmp_path / "x.db"), "LOCK": "gpio", "PROMPTPAY_ID": ""})


def test_invalid_promptpay_id_rejected(tmp_path):
    import pytest
    from backend import create_app

    with pytest.raises(RuntimeError):
        create_app({"DB_PATH": str(tmp_path / "x.db"), "LOCK": "mock", "PROMPTPAY_ID": "12345"})
