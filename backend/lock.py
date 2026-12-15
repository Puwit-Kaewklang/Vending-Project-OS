"""ตัวคุมกลอนประตู: relay (ปลดล็อก/ล็อก) + reed switch (ประตูเปิด/ปิด)

ปลดล็อกแล้วล็อกกลับเมื่อ
  - เซนเซอร์บอกว่าประตูถูกเปิดแล้วปิดลง หรือ
  - ครบ relock_seconds (ลูกค้าไม่เปิดประตู / เซนเซอร์เสีย)

callback ของ gpiozero และ timer ทำงานคนละ thread กับ request จึงต้องใช้ threading.Lock
"""

from __future__ import annotations

import logging
import threading
from typing import Callable, Optional

log = logging.getLogger("chillsip.lock")

EventCallback = Callable[[str, Optional[int], str], None]


class DoorLock:
    def __init__(self, relock_seconds: float = 60):
        self.relock_seconds = relock_seconds
        self.on_event: EventCallback | None = None
        self._mutex = threading.RLock()
        self._unlocked = False
        self._opened = False  # ประตูถูกเปิดตั้งแต่ปลดล็อกครั้งล่าสุดหรือยัง
        self._order_id: int | None = None
        self._timer: threading.Timer | None = None
        # เพิ่มทุกครั้งที่ปลดล็อก: timer / เซนเซอร์ของรอบก่อนที่ทำงานช้าไปจะล็อกรอบใหม่ไม่ได้
        self._generation = 0

    # ---------- ฮาร์ดแวร์ (คลาสลูกเขียนทับ) ----------
    def _set_relay(self, energised: bool) -> None:
        raise NotImplementedError

    # ---------- สถานะ ----------
    @property
    def is_unlocked(self) -> bool:
        return self._unlocked

    def unlock(self, reason: str, order_id: int | None = None) -> None:
        with self._mutex:
            self._generation += 1
            self._order_id = order_id
            self._opened = False
            self._set_relay(True)
            self._unlocked = True
            self._restart_timer()
        self._emit("unlock", reason)

    def lock(self, reason: str = "") -> None:
        with self._mutex:
            self._cancel_timer()
            if not self._unlocked:
                return
            self._set_relay(False)
            self._unlocked = False
            order_id = self._order_id
        self._emit("lock", reason, order_id)

    def _relock(self, generation: int, reason: str) -> None:
        """ล็อกเฉพาะเมื่อยังเป็นรอบปลดล็อกเดิม (กัน timer ของบิลก่อนล็อกประตูของบิลใหม่)"""
        with self._mutex:
            if generation != self._generation:
                return
            self.lock(reason)

    def close(self) -> None:
        """ปิดตอนหยุด server: ล็อกประตูและหยุด timer"""
        with self._mutex:
            self._cancel_timer()
            if self._unlocked:
                self._set_relay(False)
                self._unlocked = False

    # ---------- เหตุการณ์จากเซนเซอร์ ----------
    def _door_opened(self) -> None:
        with self._mutex:
            self._opened = True
        self._emit("door_open")

    def _door_closed(self) -> None:
        self._emit("door_closed")
        with self._mutex:
            if self._unlocked and self._opened:
                self._relock(self._generation, "door_closed")

    # ---------- ภายใน ----------
    def _restart_timer(self) -> None:
        self._cancel_timer()
        self._timer = threading.Timer(self.relock_seconds, self._relock, args=(self._generation, "timeout"))
        self._timer.daemon = True
        self._timer.start()

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _emit(self, kind: str, detail: str = "", order_id: int | None = None) -> None:
        if order_id is None:
            order_id = self._order_id
        log.info("door %s order=%s %s", kind, order_id, detail)
        if self.on_event is not None:
            try:
                self.on_event(kind, order_id, detail)
            except Exception:  # บันทึก event พลาดต้องไม่ทำให้ประตูค้าง
                log.exception("failed to record door event %s", kind)


class MockDoor(DoorLock):
    """ไม่มีฮาร์ดแวร์ (โน้ตบุ๊ก / test): แค่เขียน log"""

    def _set_relay(self, energised: bool) -> None:
        log.info("[mock] relay %s", "ON (unlocked)" if energised else "OFF (locked)")

    def simulate_open(self) -> None:
        self._door_opened()

    def simulate_close(self) -> None:
        self._door_closed()


class GpioDoor(DoorLock):
    """Raspberry Pi จริง: relay ที่ relay_pin, reed switch ที่ door_pin (ต่อลง GND, ใช้ pull-up)

    relay_active_low=False: ปลดล็อก = ขา HIGH, ล็อก = LOW
    relay_active_low=True:  ปลดล็อก = ขา LOW,  ล็อก = HIGH (บอร์ด relay แบบ low-level trigger)
    """

    def __init__(self, relay_pin: int, door_pin: int, relock_seconds: float = 60,
                 relay_active_low: bool = False):
        super().__init__(relock_seconds)
        from gpiozero import Button, OutputDevice  # มีเฉพาะบน Pi

        # initial_value=False = เริ่มที่สถานะล็อก (active-low จึงตั้งขาเป็น HIGH ทันที)
        self._relay = OutputDevice(relay_pin, active_high=not relay_active_low, initial_value=False)
        # แม่เหล็กอยู่ใกล้ (ประตูปิด) = วงจรต่อ = pressed
        self._sensor = Button(door_pin, pull_up=True, bounce_time=0.05)
        self._sensor.when_released = self._door_opened
        self._sensor.when_pressed = self._door_closed

    def _set_relay(self, energised: bool) -> None:
        if energised:
            self._relay.on()
        else:
            self._relay.off()

    def close(self) -> None:
        super().close()
        self._sensor.close()
        self._relay.close()


def make_lock(config: dict) -> DoorLock:
    kind = config["LOCK"]
    if kind == "mock":
        return MockDoor(relock_seconds=config["RELOCK_SECONDS"])
    if kind == "gpio":
        return GpioDoor(config["RELAY_PIN"], config["DOOR_PIN"], relock_seconds=config["RELOCK_SECONDS"],
                        relay_active_low=config.get("RELAY_ACTIVE_LOW", False))
    raise ValueError(f"unknown CHILLSIP_LOCK: {kind!r} (use 'mock' or 'gpio')")
