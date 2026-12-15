from datetime import datetime, timedelta, timezone

import pytest
from fake_telegram import TOKEN, FakeApi

from backend import create_app


class FakeClock:
    """นาฬิกาปลอมสำหรับ test: เลื่อนเวลาได้ด้วย advance()"""

    def __init__(self, start=None):
        self.now = start or datetime(2026, 12, 15, 3, 0, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now = self.now + timedelta(seconds=seconds)


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def app(tmp_path, clock):
    app = create_app({
        "DB_PATH": str(tmp_path / "t.db"),
        "LOCK": "mock",
        "PAYMENT_SECRET": "s3cret",
        "PROMPTPAY_ID": "0812345678",
        "RELOCK_SECONDS": 60,
        # ว่างเสมอ: test ต้องไม่ส่ง Telegram จริง ถึงเครื่องที่รันจะตั้ง env ไว้
        "TELEGRAM_TOKEN": "",
    })
    app.config["CLOCK"] = clock
    app.config["TESTING"] = True
    yield app
    lock = app.extensions.get("lock")
    if lock is not None:
        lock.close()


@pytest.fixture
def anon(app):
    """ผู้ใช้ที่ยังไม่ล็อกอิน (มีบัญชี owner / password123 อยู่ในระบบแล้ว)"""
    from backend.core import auth
    from backend.db import get_db

    with app.app_context():
        auth.set_password(get_db(), "owner", "password123")
    return app.test_client()


@pytest.fixture
def client(app, anon):
    """ล็อกอินเป็น owner แล้ว"""
    res = anon.post("/api/admin/login", json={"username": "owner", "password": "password123"})
    assert res.status_code == 200
    return anon


@pytest.fixture
def conn(app):
    """การเชื่อมต่อฐานข้อมูลภายใน app context"""
    from backend.db import get_db

    with app.app_context():
        yield get_db()


@pytest.fixture
def door(app):
    """ประตูจำลองของ app ที่จดว่าถูกปลดล็อกกี่ครั้ง"""
    d = app.extensions["lock"]
    d.unlocks = []
    original = d.unlock

    def recording_unlock(reason, order_id=None):
        d.unlocks.append((reason, order_id))
        original(reason, order_id)

    d.unlock = recording_unlock
    return d


@pytest.fixture
def api():
    return FakeApi()


@pytest.fixture
def live(app, api, monkeypatch):
    """บอทของ app ที่ต่อกับ Telegram ปลอมแล้ว"""
    b = app.extensions["telegram"]
    b._token = TOKEN
    monkeypatch.setattr(b, "_call", api)
    b._step()
    api.calls.clear()
    return b
