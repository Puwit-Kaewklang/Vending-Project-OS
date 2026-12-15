"""Telegram ปลอมสำหรับ test: จดสิ่งที่บอทส่งไป ไม่มีอะไรออกเน็ต"""

import io
import json
import urllib.error

TOKEN = "123456:TEST-token"
CUSTOMER = 555
START_URL = "https://t.me/ChillSipTestBot?start="


class FakeApi:
    """แทน TelegramBot._call: จดคำสั่งที่ส่งไป, ตอบ getUpdates ตามคิว, พังตามที่สั่ง"""

    def __init__(self):
        self.calls, self.updates, self.fail = [], [], {}

    def __call__(self, method, params=None, timeout=None):
        self.calls.append((method, params))
        if self.fail.get(method):
            raise self.fail[method].pop(0)
        if method == "getMe":
            return {"username": "ChillSipTestBot"}
        if method == "getUpdates":
            return self.updates.pop(0) if self.updates else []
        return {}

    @property
    def sent(self):
        return [(p["chat_id"], p["text"]) for m, p in self.calls if m == "sendMessage"]


def start_message(text, chat_id=CUSTOMER, update_id=1, **chat):
    return {"update_id": update_id, "message": {"chat": {"id": chat_id, **chat}, "text": text}}


def http_error(code, description):
    body = io.BytesIO(json.dumps({"ok": False, "description": description}).encode())
    return urllib.error.HTTPError(f"https://api.telegram.org/bot{TOKEN}/sendMessage", code, "error", {}, body)
