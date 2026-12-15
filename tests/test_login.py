import pytest

from backend.core import auth
from backend.db import get_db


def login(c, username="owner", password="password123", ip="10.0.0.1"):
    return c.post("/api/admin/login", json={"username": username, "password": password},
                  environ_base={"REMOTE_ADDR": ip})


def test_admin_api_requires_login(anon):
    res = anon.get("/api/admin/drinks")
    assert res.status_code == 401
    assert res.is_json
    assert anon.post("/api/admin/orders/1001/confirm-payment").status_code == 401


def test_kiosk_api_public(anon):
    assert anon.get("/api/drinks").status_code == 200
    assert anon.get("/api/settings").status_code == 200
    assert anon.get("/").status_code == 200


def test_login_success_and_me(anon):
    res = login(anon)
    assert res.status_code == 200
    assert res.get_json() == {"username": "owner"}
    assert anon.get("/api/admin/me").get_json() == {"username": "owner"}
    assert anon.get("/api/admin/drinks").status_code == 200


def test_session_cookie_flags(anon):
    cookie = login(anon).headers["Set-Cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie


def test_login_wrong_password_401(anon):
    assert login(anon, password="wrong-pass").status_code == 401
    assert anon.get("/api/admin/me").status_code == 401


@pytest.mark.parametrize("body", [None, "x", {"username": 1, "password": 2}, {}])
def test_login_bad_body(anon, body):
    res = anon.post("/api/admin/login", json=body)
    assert res.status_code in (400, 401)


def test_login_throttled_after_5_failures(anon):
    for _ in range(5):
        assert login(anon, password="wrong-pass").status_code == 401
    assert login(anon).status_code == 429  # ถึงรหัสถูกก็ต้องรอ
    assert login(anon, ip="10.0.0.2").status_code == 200  # เครื่องอื่นไม่โดน


def test_throttle_expires(anon, clock):
    for _ in range(5):
        login(anon, password="wrong-pass")
    clock.advance(301)
    assert login(anon).status_code == 200


def test_success_resets_failures(anon):
    for _ in range(4):
        login(anon, password="wrong-pass")
    assert login(anon).status_code == 200
    for _ in range(4):
        assert login(anon, password="wrong-pass").status_code == 401


def test_logout(anon):
    login(anon)
    assert anon.post("/api/admin/logout").status_code == 204
    assert anon.get("/api/admin/drinks").status_code == 401


def test_password_change_invalidates_session(app, anon):
    login(anon)
    with app.app_context():
        auth.set_password(get_db(), "owner", "brand-new-pass")
    assert anon.get("/api/admin/me").status_code == 401


@pytest.mark.parametrize("path", ["/admin/", "/admin/orders.html", "/admin/settings.html", "/admin/index.html"])
def test_admin_page_redirects(anon, path):
    res = anon.get(path)
    assert res.status_code == 302
    assert res.headers["Location"].startswith("/admin/login.html?next=")


def test_admin_page_ok_when_logged_in(client):
    assert client.get("/admin/orders.html").status_code == 200


def test_login_page_public(anon):
    assert anon.get("/admin/login.html").status_code == 200


@pytest.mark.parametrize("path", ["/admin/admin.css", "/admin/common.js", "/admin/login.js"])
def test_admin_assets_public(anon, path):
    assert anon.get(path).status_code == 200


@pytest.mark.parametrize("path", [
    "/./admin/orders.html", "/ADMIN/orders.html", "/admin/orders.HTML", "/admin/orders.html/",
    "/admin/orders.html.", "/admin/orders.html%20", "/admin/../admin/settings.html",
])
def test_admin_page_gate_cannot_be_bypassed(anon, path):
    assert anon.get(path).status_code != 200


def test_unknown_user_still_runs_hash(conn, monkeypatch):
    calls = []
    real = auth.check_password_hash
    monkeypatch.setattr(auth, "check_password_hash", lambda h, p: calls.append(h) or real(h, p))
    assert auth.check_password(conn, "ghost", "password123") is None
    assert len(calls) == 1  # เวลาตอบเท่ากับชื่อที่มีอยู่จริง


def test_concurrent_login_busy_returns_429(app, anon):
    gate = app.extensions["login_gate"]
    assert gate.acquire(blocking=False)
    try:
        assert login(anon).status_code == 429
    finally:
        gate.release()
    assert login(anon).status_code == 200


def test_session_tag_is_not_part_of_hash(conn):
    auth.set_password(conn, "owner", "password123")
    stored = conn.execute("SELECT password_hash FROM admins").fetchone()[0]
    tag = auth.check_password(conn, "owner", "password123")["pw_tag"]
    assert tag not in stored
