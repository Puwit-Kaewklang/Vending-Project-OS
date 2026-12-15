import io
import json
import re
import threading
import time
import urllib.error

import pytest

from backend import config
from backend.api import kiosk
from backend.core import telegram
from backend.core.telegram import HELP_TEXT, TelegramBot, bill_text, read_receipt_code, receipt_code

TOKEN = "123456:TEST-token"
SECRET = {"X-Payment-Secret": "s3cret"}
CUSTOMER, SHOP = 555, "999"
ORDER = {
    "id": 1001, "status": "paid", "total": 44, "paid_at": "2026-12-15T10:01:00+07:00",
    "items": [
        {"drink_id": 3, "name": "โคล่า", "price": 17, "quantity": 2},
        {"drink_id": 1, "name": "น้ำดื่ม", "price": 10, "quantity": 1},
    ],
}


class FakeApi:
    """แทน Telegram: จดคำสั่งที่ส่งไป, ตอบ getUpdates ตามคิว, พังตามที่สั่ง"""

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


def start_message(text, chat_id=CUSTOMER, update_id=1):
    return {"update_id": update_id, "message": {"chat": {"id": chat_id}, "text": text}}


def http_error(code, description):
    body = io.BytesIO(json.dumps({"ok": False, "description": description}).encode())
    return urllib.error.HTTPError(f"https://api.telegram.org/bot{TOKEN}/sendMessage", code, "error", {}, body)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(telegram, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(telegram, "RECONNECT_WAITS", (0,))


@pytest.fixture
def api():
    return FakeApi()


@pytest.fixture
def bot(api, monkeypatch):
    b = TelegramBot(TOKEN, SHOP, find_receipt=lambda code: (1001, "ใบเสร็จ") if code == "good" else None)
    monkeypatch.setattr(b, "_call", api)
    b.events = []
    b.on_event = lambda kind, order_id, detail: b.events.append((kind, order_id, detail))
    return b


# ---------- ข้อความ ----------

def test_bill_text_has_heading_bill_items_total_and_thai_time():
    assert bill_text(ORDER, "🧾 ใบเสร็จจาก ChillSip").split("\n") == [
        "🧾 ใบเสร็จจาก ChillSip",
        "บิล #1001",
        "• โคล่า × 2 = 34 บาท",
        "• น้ำดื่ม × 1 = 10 บาท",
        "รวม 44 บาท",
        "ชำระเมื่อ 15/12/2026 10:01 น.",
    ]


# ---------- รหัสบิลใน QR ----------

def test_receipt_code_round_trip_and_fits_telegram_start_parameter():
    code = receipt_code("key", 1001)
    assert read_receipt_code("key", code) == 1001
    assert re.fullmatch(r"[A-Za-z0-9_-]{1,64}", code)  # ข้อกำหนดของ t.me/<บอท>?start=


@pytest.mark.parametrize("make", [
    lambda: receipt_code("key", 1001).replace("1001", "1002"),  # เปลี่ยนเลขบิลเป็นของคนอื่น
    lambda: receipt_code("other key", 1001),
    lambda: "1001", lambda: "1001-", lambda: "", lambda: "-", lambda: "abc-def",
    lambda: "๑๐๐๑-abc", lambda: "²-x", lambda: "9" * 64,
])
def test_forged_receipt_code_is_rejected(make):
    assert read_receipt_code("key", make()) is None


# ---------- เรียก API ของ Telegram ----------

def test_call_posts_json_and_returns_result(monkeypatch):
    seen = []

    def fake_urlopen(req, timeout):
        seen.append((req.full_url, json.loads(req.data), timeout))
        return io.BytesIO(b'{"ok": true, "result": {"message_id": 1}}')

    monkeypatch.setattr(telegram.urllib.request, "urlopen", fake_urlopen)
    result = TelegramBot(TOKEN)._call("sendMessage", {"chat_id": 1, "text": "สวัสดี"}, timeout=7)
    assert result == {"message_id": 1}
    assert seen == [(f"https://api.telegram.org/bot{TOKEN}/sendMessage", {"chat_id": 1, "text": "สวัสดี"}, 7)]


@pytest.mark.parametrize("error,attempts", [
    (lambda: urllib.error.URLError("no internet"), 3),
    (lambda: http_error(429, "slow down"), 3), (lambda: http_error(500, "oops"), 3),
    (lambda: http_error(400, "chat not found"), 1), (lambda: http_error(401, "Unauthorized"), 1),
    (lambda: http_error(403, "bot was blocked by the user"), 1),
])
def test_failed_send_retries_only_when_it_can_help(bot, api, error, attempts):
    api.fail["sendMessage"] = [error() for _ in range(3)]
    bot._deliver(CUSTOMER, "x", 1001, "customer")
    assert len(api.calls) == attempts
    (kind, order_id, detail), = bot.events
    assert (kind, order_id) == ("telegram_failed", 1001)
    assert any(s in detail for s in ("no internet", "slow down", "oops", "chat not found", "Unauthorized", "blocked"))


def test_send_recovers_on_retry(bot, api):
    api.fail["sendMessage"] = [urllib.error.URLError("blip")]
    bot._deliver(CUSTOMER, "x", 1001, "customer")
    assert bot.events == [("telegram_sent", 1001, "customer")]


def test_token_never_reaches_log_or_events(bot, api, caplog):
    leak = f"bad url /bot{TOKEN}/sendMessage"
    api.fail = {"sendMessage": [ValueError(leak)] * 3, "getMe": [ValueError(leak)]}
    with caplog.at_level("DEBUG"):
        bot._deliver(CUSTOMER, "x", 1001, "customer")
        bot._step()
    assert bot.events[0][0] == "telegram_failed"
    assert TOKEN not in str(bot.events) and TOKEN not in caplog.text


# ---------- รอลูกค้ากด Start ----------

def test_link_only_while_bot_is_reachable(bot, api):
    assert bot.link("good") is None  # ยังไม่ได้ต่อ
    bot._step()
    assert bot.link("good") == "https://t.me/ChillSipTestBot?start=good"
    api.fail["getUpdates"] = [urllib.error.URLError("no internet")]
    bot._step()
    assert bot.link("good") is None  # เน็ตหลุด: หน้าตู้ต้องไม่แสดง QR ที่ใช้ไม่ได้
    bot._step()
    assert bot.link("good") is not None  # กลับมาเอง


def test_start_with_bill_code_sends_receipt_to_that_customer(bot, api):
    api.updates = [[start_message("/start good")]]
    bot._step()
    assert api.sent == [(CUSTOMER, "ใบเสร็จ")]
    assert bot.events == [("telegram_sent", 1001, "customer")]
    assert str(CUSTOMER) not in str(bot.events)  # ไม่เก็บว่าลูกค้าเป็นใคร


@pytest.mark.parametrize("text", ["/start", "/start bad-code", "/start@ChillSipTestBot"])
def test_start_without_valid_bill_sends_help(bot, api, text):
    api.updates = [[start_message(text)]]
    bot._step()
    assert api.sent == [(CUSTOMER, HELP_TEXT)]
    assert bot.events == []


@pytest.mark.parametrize("update", [
    start_message("สวัสดี"), start_message("/startle good"),
    {"update_id": 1, "message": {"chat": {"id": CUSTOMER}, "sticker": {}}}, {"update_id": 1},
])
def test_other_messages_are_ignored(bot, api, update):
    api.updates = [[update]]
    bot._step()
    assert api.sent == []


def test_each_update_is_handled_once(bot, api):
    api.updates = [[start_message("/start good", update_id=41), start_message("/start good", 556, update_id=42)]]
    bot._step()
    bot._step()
    assert [chat for chat, _ in api.sent] == [CUSTOMER, 556]
    offsets = [p["offset"] for m, p in api.calls if m == "getUpdates"]
    assert offsets == [0, 43]


def test_one_broken_update_does_not_block_the_next(bot, api):
    def find(code):
        if code == "boom":
            raise RuntimeError("database locked")
        return 1001, "ใบเสร็จ"

    bot._find_receipt = find
    api.updates = [[start_message("/start boom"), start_message("/start good", 556, update_id=2)]]
    bot._step()
    assert api.sent == [(556, "ใบเสร็จ")]
    assert bot.online


def test_offline_is_logged_once_per_cause(bot, api, caplog):
    api.fail["getMe"] = [urllib.error.URLError("no internet") for _ in range(3)]
    for _ in range(3):
        bot._step()
    assert caplog.text.count("no internet") == 1


def test_thread_runs_until_closed(bot, api):
    api.fail["getMe"] = [urllib.error.URLError("no internet")]
    api.updates = [[start_message("/start good")]]
    bot.start()
    end = time.time() + 5
    while not api.sent and time.time() < end:
        time.sleep(0.01)
    bot.close()
    bot._thread.join(5)
    assert api.sent == [(CUSTOMER, "ใบเสร็จ")]
    assert not bot._thread.is_alive()


def test_without_token_nothing_starts():
    b = TelegramBot("", SHOP)
    b.start()
    assert not b.enabled and b._thread is None and b.link("x") is None


# ---------- แจ้งเจ้าของร้าน (ไม่บังคับ) ----------

def test_shop_is_notified_only_with_chat_id(bot, monkeypatch):
    sent = []
    done = threading.Event()
    monkeypatch.setattr(bot, "_deliver", lambda *a: (sent.append(a), done.set()))
    bot.order_paid(ORDER)
    assert done.wait(5)
    chat_id, text, order_id, to = sent[0]
    assert (chat_id, order_id, to) == (SHOP, 1001, "shop")
    assert "#1001" in text

    no_chat = TelegramBot(TOKEN, "")
    monkeypatch.setattr(no_chat, "_deliver", lambda *a: pytest.fail("must not send"))
    no_chat.order_paid(ORDER)


def test_order_paid_never_raises(bot):
    bot.order_paid({})  # ข้อมูลบิลไม่ครบ: แจ้งเตือนพลาดต้องไม่ทำให้การขายพัง


# ---------- ต่อเข้ากับการขาย ----------

@pytest.fixture
def live(app, api, monkeypatch):
    """บอทของ app ที่ต่อกับ Telegram ปลอมแล้ว (ไม่มี chat id ของร้าน)"""
    b = app.extensions["telegram"]
    b._token = TOKEN
    monkeypatch.setattr(b, "_call", api)
    b._step()
    api.calls.clear()
    return b


def create(client):
    return client.post("/api/orders", json={"items": [{"drink_id": 3, "quantity": 2}]}).get_json()["id"]


def pay(client):
    oid = create(client)
    assert client.post(f"/api/orders/{oid}/paid", headers=SECRET).status_code == 200
    return oid


def test_tests_never_contact_telegram(app):
    assert not app.extensions["telegram"].enabled
    assert app.extensions["telegram"]._thread is None


def test_paid_bill_comes_with_receipt_and_qr(client, live):
    oid = create(client)
    assert client.get(f"/api/orders/{oid}").get_json() == {"id": oid, "status": "pending"}
    client.post(f"/api/orders/{oid}/paid", headers=SECRET)
    url = f"/api/orders/{oid}/receipt-qr.png"
    assert client.get(f"/api/orders/{oid}").get_json() == {"id": oid, "status": "paid", "receipt": {
        "items": [{"drink_id": 3, "name": "โคล่า", "price": 17, "quantity": 2}], "total": 34, "qr_url": url}}
    res = client.get(url)
    assert res.status_code == 200 and res.mimetype == "image/png"
    assert res.data.startswith(b"\x89PNG")
    assert "no-store" in res.headers["Cache-Control"]


def test_receipt_keeps_the_price_the_customer_paid(client, live):
    oid = create(client)
    assert client.put("/api/admin/drinks/3", json={"price": 99}).status_code == 200
    client.post(f"/api/orders/{oid}/paid", headers=SECRET)
    receipt = client.get(f"/api/orders/{oid}").get_json()["receipt"]
    assert (receipt["items"][0]["price"], receipt["total"]) == (17, 34)


def test_no_receipt_qr_when_bot_is_off(client):
    oid = pay(client)
    assert client.get(f"/api/orders/{oid}").get_json() == {"id": oid, "status": "paid"}
    assert client.get(f"/api/orders/{oid}/receipt-qr.png").status_code == 404


def test_no_receipt_qr_for_unpaid_or_late_bills(client, live, clock):
    pending, cancelled, late = create(client), create(client), create(client)
    client.post(f"/api/orders/{cancelled}/cancel")
    clock.advance(301)
    assert client.post(f"/api/orders/{late}/paid", headers=SECRET).get_json()["status"] == "paid_late"
    for oid in (pending, cancelled, late):
        assert "receipt" not in client.get(f"/api/orders/{oid}").get_json()
        assert client.get(f"/api/orders/{oid}/receipt-qr.png").status_code == 404


def test_receipt_qr_expires_so_old_sales_cannot_be_listed(client, live, clock):
    # API หน้าตู้ไม่ต้องล็อกอิน: ไล่เลขบิลเก่าเพื่อดูยอดขายไม่ได้
    oid = pay(client)
    clock.advance(300)
    assert client.get(f"/api/orders/{oid}/receipt-qr.png").status_code == 200
    clock.advance(1)
    assert client.get(f"/api/orders/{oid}/receipt-qr.png").status_code == 404
    assert "receipt" not in client.get(f"/api/orders/{oid}").get_json()


def test_scan_then_start_delivers_the_receipt(client, live, api, conn, monkeypatch):
    links = []
    real_qr_png = kiosk.qr_png
    monkeypatch.setattr(kiosk, "qr_png", lambda text: (links.append(text), real_qr_png(text))[1])
    oid = pay(client)
    client.get(f"/api/orders/{oid}/receipt-qr.png")
    prefix = "https://t.me/ChillSipTestBot?start="
    assert links[0].startswith(prefix)

    api.updates = [[start_message("/start " + links[0][len(prefix):])]]  # สิ่งที่ Telegram ส่งมาเมื่อลูกค้ากด Start
    live._step()
    (chat_id, text), = api.sent
    assert chat_id == CUSTOMER
    assert text.startswith("🧾 ใบเสร็จจาก ChillSip\n" + f"บิล #{oid}\n")
    assert "โคล่า × 2 = 34 บาท" in text and "รวม 34 บาท" in text
    row = conn.execute("SELECT order_id, detail FROM events WHERE kind = 'telegram_sent'").fetchone()
    assert tuple(row) == (oid, "customer")


def test_code_of_unpaid_or_missing_bill_gets_help(app, client, live, api):
    unpaid = receipt_code(app.secret_key, create(client))
    missing = receipt_code(app.secret_key, 4242)
    api.updates = [[start_message(f"/start {unpaid}"), start_message(f"/start {missing}", update_id=2)]]
    live._step()
    assert [text for _, text in api.sent] == [HELP_TEXT, HELP_TEXT]


def test_shop_notified_once_per_paid_bill(app, client, clock, monkeypatch):
    shop = []
    monkeypatch.setattr(app.extensions["telegram"], "order_paid", lambda o: shop.append((o["id"], o["status"])))
    a = create(client)
    client.post(f"/api/admin/orders/{a}/confirm-payment")
    client.post(f"/api/admin/orders/{a}/confirm-payment")  # ซ้ำ → 409
    b = pay(client)
    cancelled, late = create(client), create(client)
    client.post(f"/api/orders/{cancelled}/cancel")
    client.post(f"/api/admin/orders/{cancelled}/confirm-payment")
    clock.advance(301)
    client.post(f"/api/admin/orders/{late}/confirm-payment")
    assert shop == [(a, "paid"), (b, "paid")]


def test_slow_telegram_does_not_delay_sale_or_door(app, client, door, monkeypatch):
    started, release = threading.Event(), threading.Event()
    b = app.extensions["telegram"]
    b._token, b._shop_chat_id = TOKEN, SHOP
    monkeypatch.setattr(b, "_call", lambda *a, **k: (started.set(), release.wait(10)))
    oid = create(client)
    res = client.post(f"/api/admin/orders/{oid}/confirm-payment")  # ต้องตอบทั้งที่ Telegram ยังไม่ตอบ
    assert res.status_code == 200 and res.get_json()["status"] == "paid"
    assert door.unlocks == [("paid", oid)]
    assert started.wait(5) and not release.is_set()
    release.set()


# ---------- ที่มาของ token: env หรือไฟล์ telegram.secret ----------

@pytest.fixture
def secret_file(tmp_path, monkeypatch):
    """แทน telegram.secret จริงของเครื่องที่รัน test"""
    monkeypatch.delenv("CHILLSIP_TELEGRAM_TOKEN", raising=False)
    monkeypatch.delenv("CHILLSIP_TELEGRAM_CHAT_ID", raising=False)
    path = tmp_path / "telegram.secret"
    monkeypatch.setattr(config, "TELEGRAM_FILE", path)
    return path


def telegram_config():
    cfg = config.load_config()
    return cfg["TELEGRAM_TOKEN"], cfg["TELEGRAM_CHAT_ID"]


def test_config_reads_and_trims_env(secret_file, monkeypatch):
    monkeypatch.setenv("CHILLSIP_TELEGRAM_TOKEN", f" {TOKEN}\n")
    monkeypatch.setenv("CHILLSIP_TELEGRAM_CHAT_ID", "-100123 ")
    assert telegram_config() == (TOKEN, "-100123")


def test_config_reads_secret_file_as_notepad_saves_it(secret_file):
    # Notepad ใส่ BOM หน้าไฟล์และจบบรรทัดด้วย CRLF
    text = f"CHILLSIP_TELEGRAM_TOKEN= {TOKEN} \r\n# คำอธิบาย\r\n\r\nCHILLSIP_TELEGRAM_CHAT_ID=-100123\r\n"
    secret_file.write_bytes(text.encode("utf-8-sig"))
    assert telegram_config() == (TOKEN, "-100123")


def test_commented_or_empty_lines_in_secret_file_leave_the_bot_off(secret_file):
    secret_file.write_text(f"# CHILLSIP_TELEGRAM_TOKEN={TOKEN}\nCHILLSIP_TELEGRAM_CHAT_ID=\n", encoding="utf-8")
    assert telegram_config() == ("", "")


@pytest.mark.parametrize("env", [TOKEN, ""])
def test_env_wins_over_secret_file(secret_file, monkeypatch, env):
    secret_file.write_text("CHILLSIP_TELEGRAM_TOKEN=from-file\n", encoding="utf-8")
    monkeypatch.setenv("CHILLSIP_TELEGRAM_TOKEN", env)  # ตั้งเป็นค่าว่าง = ปิดบอทเฉพาะรอบนี้
    assert telegram_config()[0] == env


def test_missing_secret_file_is_normal(secret_file, caplog):
    assert telegram_config() == ("", "")
    assert caplog.text == ""


def test_unreadable_secret_file_is_logged_and_shop_still_opens(secret_file, caplog):
    secret_file.mkdir()  # อ่านไม่ได้ เหมือนไฟล์ที่เป็นของผู้ใช้อื่นบน Pi
    assert telegram_config() == ("", "")
    assert "telegram.secret" in caplog.text


def test_secret_file_saved_in_another_encoding_does_not_stop_the_server(secret_file):
    secret_file.write_text(f"CHILLSIP_TELEGRAM_TOKEN={TOKEN}\n", encoding="utf-16")
    assert telegram_config() == ("", "")
