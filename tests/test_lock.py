import time

import pytest

from backend.hardware.lock import MockDoor, make_lock


@pytest.fixture
def door():
    events = []
    d = MockDoor(relock_seconds=0.2)
    d.on_event = lambda kind, order_id, detail: events.append(kind)
    d.events = events
    yield d
    d.close()


def test_starts_locked(door):
    assert not door.is_unlocked


def test_unlock_then_auto_relock(door):
    door.unlock("paid", 1001)
    assert door.is_unlocked
    time.sleep(0.4)
    assert not door.is_unlocked
    assert door.events == ["unlock", "lock"]


def test_open_close_relocks_immediately(door):
    door.relock_seconds = 5
    door.unlock("paid", 1001)
    door.simulate_open()
    assert door.is_unlocked
    door.simulate_close()
    assert not door.is_unlocked


def test_events_reported(door):
    door.unlock("paid", 1001)
    door.simulate_open()
    door.simulate_close()
    assert door.events == ["unlock", "door_open", "door_closed", "lock"]


def test_close_without_open_does_not_relock(door):
    # ประตูปิดอยู่แล้วตอนปลดล็อก: รอให้ลูกค้าเปิดก่อน หรือครบเวลา
    door.relock_seconds = 5
    door.unlock("paid", 1001)
    door.simulate_close()
    assert door.is_unlocked


def test_make_lock_mock():
    lock = make_lock({"LOCK": "mock", "RELOCK_SECONDS": 60, "RELAY_PIN": 17, "DOOR_PIN": 27})
    assert isinstance(lock, MockDoor)
    lock.close()


def test_make_lock_unknown_raises():
    with pytest.raises(ValueError):
        make_lock({"LOCK": "nope", "RELOCK_SECONDS": 60, "RELAY_PIN": 17, "DOOR_PIN": 27})


def test_app_door_writes_events(app, conn):
    door = app.extensions["lock"]
    door.unlock("paid", 1001)
    door.lock("test")
    kinds = [r["kind"] for r in conn.execute("SELECT kind FROM events ORDER BY id")]
    assert kinds == ["unlock", "lock"]


def test_stale_timer_does_not_relock_new_unlock():
    # timer ของบิล A ทำงานช้าไป หลังบิล B ปลดล็อกแล้ว: ต้องไม่ล็อกประตูของ B
    d = MockDoor(relock_seconds=5)
    d.unlock("paid", 1)
    stale = d._generation
    d.unlock("paid", 2)
    d._relock(stale, "timeout")
    assert d.is_unlocked
    d.close()


def test_stale_door_close_does_not_relock_new_unlock():
    d = MockDoor(relock_seconds=5)
    d.unlock("paid", 1)
    d.simulate_open()
    stale = d._generation
    d.unlock("paid", 2)
    d._relock(stale, "door_closed")
    assert d.is_unlocked
    d.close()


# ---------- GpioDoor กับ gpiozero ปลอม (เครื่องที่ไม่ใช่ Pi ไม่มี gpiozero) ----------
class FakeOutputDevice:
    def __init__(self, pin, active_high=True, initial_value=False):
        self.pin = pin
        self.active_high = active_high
        self.value = initial_value

    def on(self):
        self.value = True

    def off(self):
        self.value = False

    @property
    def pin_high(self):
        """ระดับไฟจริงที่ขา: active-low กลับด้านค่าที่สั่ง"""
        return self.value if self.active_high else not self.value

    def close(self):
        pass


class FakeButton:
    def __init__(self, pin, pull_up=True, bounce_time=None):
        self.when_pressed = None
        self.when_released = None

    def close(self):
        pass


@pytest.fixture
def fake_gpiozero(monkeypatch):
    import sys
    import types

    mod = types.ModuleType("gpiozero")
    mod.OutputDevice = FakeOutputDevice
    mod.Button = FakeButton
    monkeypatch.setitem(sys.modules, "gpiozero", mod)


def _gpio_config(**extra):
    cfg = {"LOCK": "gpio", "RELOCK_SECONDS": 60, "RELAY_PIN": 17, "DOOR_PIN": 27,
           "RELAY_ACTIVE_LOW": False}
    cfg.update(extra)
    return cfg


def test_gpio_active_high_pin_high_only_while_unlocked(fake_gpiozero):
    lock = make_lock(_gpio_config())
    assert lock._relay.pin_high is False
    lock.unlock("manual")
    assert lock._relay.pin_high is True
    lock.lock("test")
    assert lock._relay.pin_high is False
    lock.close()


def test_gpio_active_low_pin_high_while_locked(fake_gpiozero):
    # ล็อกอยู่ = ขาเป็น HIGH (ไฟติด), ปลดล็อก = LOW (ไฟดับ)
    lock = make_lock(_gpio_config(RELAY_ACTIVE_LOW=True))
    assert lock._relay.pin_high is True
    lock.unlock("manual")
    assert lock._relay.pin_high is False
    lock.lock("test")
    assert lock._relay.pin_high is True
    lock.close()


def test_config_relay_active_low(monkeypatch):
    from backend.config import load_config

    monkeypatch.delenv("CHILLSIP_RELAY_ACTIVE_LOW", raising=False)
    assert load_config()["RELAY_ACTIVE_LOW"] is False
    monkeypatch.setenv("CHILLSIP_RELAY_ACTIVE_LOW", "1")
    assert load_config()["RELAY_ACTIVE_LOW"] is True
    monkeypatch.setenv("CHILLSIP_RELAY_ACTIVE_LOW", "0")
    assert load_config()["RELAY_ACTIVE_LOW"] is False
