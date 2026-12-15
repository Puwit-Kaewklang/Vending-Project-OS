"""บอท Telegram: ส่งใบเสร็จให้ลูกค้าที่สแกน QR ในบิล และแจ้งเจ้าของร้านเมื่อบิลจ่ายแล้ว (ถ้าตั้ง chat id)

Telegram ไม่ให้บอททักคนก่อน ลูกค้าจึงต้องเป็นฝ่ายเริ่ม:
    QR ในบิล = https://t.me/<บอท>?start=<รหัสบิล> → ลูกค้ากด Start → บอทได้ "/start <รหัสบิล>" → ส่งใบเสร็จกลับ

รับข้อความแบบ long polling (ถาม Telegram ค้างไว้) เพราะ Pi อยู่หลัง NAT รับ webhook ไม่ได้
ทำใน thread แยกทั้งหมด: เน็ตช้าหรือ Telegram ล่มต้องไม่ทำให้หน้าตู้หรือประตูรอ
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Callable, Optional, Tuple

log = logging.getLogger("chillsip.telegram")

API_URL = "https://api.telegram.org/bot{token}/{method}"
TIMEOUT_S = 10
POLL_S = 25  # Telegram ตอบทันทีที่มีคนกด Start หรือเมื่อครบเวลานี้
RETRY_WAITS = (2, 10)  # ส่งไม่ผ่านรอกี่วินาทีก่อนลองใหม่ (รวมครั้งแรก = ไม่เกิน 3 ครั้ง)
RECONNECT_WAITS = (5, 10, 30, 60)  # เน็ตหลุดรอกี่วินาทีก่อนต่อใหม่ (ครั้งต่อ ๆ ไปใช้ตัวสุดท้าย)

START_RE = re.compile(r"^/start(?:@\w+)?(?:\s+(\S+))?\s*$")
HELP_TEXT = "ถ้าต้องการใบเสร็จ ให้สแกน QR ในบิลที่หน้าตู้หลังชำระเงิน"

EventCallback = Callable[[str, Optional[int], str], None]
FindReceipt = Callable[[str], Optional[Tuple[int, str]]]  # รหัสบิล → (เลขบิล, ข้อความใบเสร็จ)


def bill_text(order: dict, heading: str) -> str:
    """ข้อความของบิลที่ชำระแล้ว (order จาก orders.get_order เวลาเป็น +07:00 อยู่แล้ว)"""
    paid_at = datetime.fromisoformat(order["paid_at"])
    lines = [heading, f"บิล #{order['id']}"]
    lines += [f"• {i['name']} × {i['quantity']} = {i['price'] * i['quantity']} บาท" for i in order["items"]]
    lines += [f"รวม {order['total']} บาท", f"ชำระเมื่อ {paid_at:%d/%m/%Y %H:%M} น."]
    return "\n".join(lines)


# ---------- รหัสบิลใน QR: <เลขบิล>-<ลายเซ็น> เดาเลขบิลคนอื่นแล้วขอใบเสร็จไม่ได้ ----------

def receipt_code(secret_key: str, order_id: int) -> str:
    sig = hmac.new(secret_key.encode(), f"receipt:{order_id}".encode(), hashlib.sha256).hexdigest()[:16]
    return f"{order_id}-{sig}"


def read_receipt_code(secret_key: str, code: str) -> int | None:
    """เลขบิล หรือ None ถ้ารหัสปลอม"""
    match = re.match(r"^([0-9]{1,18})-", code)
    if match and hmac.compare_digest(receipt_code(secret_key, int(match.group(1))).encode(), code.encode()):
        return int(match.group(1))
    return None


def _can_retry(err: Exception) -> bool:
    """4xx = token / แชทผิด หรือถูกบล็อก ส่งซ้ำก็ไม่ผ่าน ยกเว้น 429 (ส่งถี่เกินไป)"""
    return not isinstance(err, urllib.error.HTTPError) or err.code == 429 or err.code >= 500


class TelegramBot:
    def __init__(self, token: str, shop_chat_id: str = "", find_receipt: FindReceipt | None = None):
        self._token = token
        self._shop_chat_id = shop_chat_id
        self._find_receipt = find_receipt
        self.on_event: EventCallback | None = None
        self.username: str | None = None
        self.online = False
        self._offset = 0
        self._failures = 0
        self._last_error: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def enabled(self) -> bool:
        return bool(self._token)

    def link(self, code: str) -> str | None:
        """ลิงก์ใน QR ของบิล; None = บอทไม่พร้อม (ไม่ได้ตั้ง token / เน็ตล่ม) หน้าตู้จะไม่แสดง QR"""
        return f"https://t.me/{self.username}?start={code}" if self.online else None

    def order_paid(self, order: dict) -> None:
        """แจ้งเจ้าของร้าน (ถ้าตั้ง chat id) ห้าม raise: แจ้งเตือนพลาดต้องไม่ทำให้การขายพัง"""
        if not (self._token and self._shop_chat_id):
            return
        try:
            args = (self._shop_chat_id, bill_text(order, "✅ ชำระเงินแล้ว"), order["id"], "shop")
            threading.Thread(target=self._deliver, args=args, daemon=True).start()
        except Exception:
            log.exception("could not start telegram notification")

    # ---------- thread ที่รอลูกค้ากด Start ----------
    def start(self) -> None:
        if self.enabled:
            self._thread = threading.Thread(target=self._run, name="telegram", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._step()

    def _step(self) -> None:
        try:
            self._poll()
        except Exception as err:
            self.online = False
            detail = self._describe(err)
            if detail != self._last_error:  # log เฉพาะตอนสาเหตุเปลี่ยน เน็ตล่มนาน log จะได้ไม่ท่วม
                log.warning("telegram offline: %s", detail)
            self._last_error = detail
            self._stop.wait(RECONNECT_WAITS[min(self._failures, len(RECONNECT_WAITS) - 1)])
            self._failures += 1
        else:
            if self._last_error is not None:
                log.info("telegram is back online")
            self._last_error, self._failures = None, 0

    def _poll(self) -> None:
        if not self.online:
            first_time = self.username is None
            self.username = self._call("getMe")["username"]
            self.online = True
            if first_time:
                log.info("telegram connected as @%s", self.username)
        params = {"offset": self._offset, "timeout": POLL_S, "allowed_updates": ["message"]}
        for update in self._call("getUpdates", params, timeout=POLL_S + TIMEOUT_S):
            self._offset = update["update_id"] + 1  # รับแล้ว รอบหน้า Telegram จะไม่ส่งซ้ำ
            try:
                self._handle(update)
            except Exception:
                log.exception("could not handle telegram update")

    def _handle(self, update: dict) -> None:
        message = update.get("message") or {}
        started = START_RE.match(message.get("text") or "")
        if not started:
            return
        chat_id, code = message["chat"]["id"], started.group(1)
        receipt = self._find_receipt(code) if code and self._find_receipt else None
        if receipt is None:
            # เจ้าของร้านใช้เลขนี้ตั้ง CHILLSIP_TELEGRAM_CHAT_ID ได้
            log.info("telegram /start without a bill, chat id %s", chat_id)
            self._deliver(chat_id, HELP_TEXT)
        else:
            order_id, text = receipt
            self._deliver(chat_id, text, order_id, "customer")

    # ---------- ส่งข้อความ ----------
    def _deliver(self, chat_id, text: str, order_id: int | None = None, to: str = "") -> None:
        """ส่งหนึ่งข้อความ ลงผลใน event log ถ้าเป็นของบิล (ไม่เก็บ chat id ของลูกค้า)"""
        for wait in (*RETRY_WAITS, None):
            try:
                self._call("sendMessage", {"chat_id": chat_id, "text": text})
            except Exception as err:
                if wait is not None and _can_retry(err):
                    time.sleep(wait)
                    continue
                self._emit("telegram_failed", order_id, f"{to}: {self._describe(err)}")
                return
            self._emit("telegram_sent", order_id, to)
            return

    def _call(self, method: str, params: dict | None = None, timeout: float = TIMEOUT_S):
        req = urllib.request.Request(
            API_URL.format(token=self._token, method=method),
            data=json.dumps(params or {}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read())["result"]

    def _describe(self, err: Exception) -> str:
        """สาเหตุที่พลาด สำหรับ log (ตัด token ออก เพราะ token อยู่ใน URL)"""
        detail = str(err)
        if isinstance(err, urllib.error.HTTPError):
            try:
                detail = f"{err.code} {json.loads(err.read())['description']}"
            except Exception:  # Telegram ไม่ได้ตอบเป็น JSON (เช่น โดน Wi-Fi ดักหน้าเว็บ)
                pass
        return detail.replace(self._token, "<token>")

    def _emit(self, kind: str, order_id: int | None, detail: str) -> None:
        if order_id is None or self.on_event is None:
            return
        try:
            self.on_event(kind, order_id, detail)
        except Exception:
            log.exception("failed to record %s", kind)
