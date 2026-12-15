"""แจ้งเจ้าของร้านทาง Telegram ว่าน้ำอะไรออกจากตู้ไปแล้วบ้าง"""

import re
import threading

import pytest
from fake_telegram import START_URL, http_error, start_message

from backend.api import admin
from backend.core import owners
from backend.core.telegram import receipt_code

TAY, NOP = 501, 502


def link_code(client):
    """รหัสใน QR ที่หน้าตั้งค่าร้านแสดง"""
    url = client.post("/api/admin/telegram/link").get_json()["url"]
    assert url.startswith(START_URL)
    return url[len(START_URL):]


@pytest.fixture
def press_start(live, api, monkeypatch):
    """มีคนสแกน QR แล้วกด Start → คืนข้อความที่บอทตอบ"""
    monkeypatch.setattr(live, "send", live._deliver)  # ไม่แยก thread จะได้ตรวจผลได้เลย

    def press(code, chat_id=TAY, **chat):
        api.calls.clear()
        api.updates = [[start_message(f"/start {code}", chat_id, **chat)]]
        live._step()
        (to, text), = api.sent
        assert to == chat_id
        api.calls.clear()
        return text

    return press


@pytest.fixture
def connect(client, press_start):
    """เชื่อม Telegram ของเจ้าของร้านหนึ่งคน"""
    return lambda chat_id=TAY, name="Tay": press_start(link_code(client), chat_id, first_name=name)


def create(client, *items):
    body = {"items": [{"drink_id": d, "quantity": q} for d, q in items]}
    return client.post("/api/orders", json=body).get_json()["id"]


def confirm(client, oid):
    res = client.post(f"/api/admin/orders/{oid}/confirm-payment")
    assert res.status_code == 200
    return res.get_json()["status"]


def sell(client, *items):
    oid = create(client, *items)
    assert confirm(client, oid) == "paid"
    return oid


def owner_list(client):
    return client.get("/api/admin/telegram").get_json()["owners"]


# ---------- เชื่อมเจ้าของร้านด้วย QR ----------

def test_scan_and_start_connects_the_owner(client, connect, conn):
    assert client.get("/api/admin/telegram").get_json() == {"bot": "ChillSipTestBot", "owners": []}
    assert connect(TAY, "Tay").startswith("✅")
    assert owner_list(client) == [{"id": 1, "name": "Tay", "added_at": "2026-12-15T10:00:00+07:00"}]
    row = conn.execute("SELECT detail FROM events WHERE kind = 'telegram_owner_added'").fetchone()
    assert row["detail"] == "Tay"


@pytest.mark.parametrize("chat,name", [
    ({"first_name": "Nop", "last_name": "K."}, "Nop K."), ({"title": "ร้าน ChillSip"}, "ร้าน ChillSip"), ({}, "Telegram"),
])
def test_owner_is_listed_by_telegram_name(client, press_start, chat, name):
    press_start(link_code(client), **chat)
    assert [o["name"] for o in owner_list(client)] == [name]


def test_connecting_again_updates_instead_of_duplicating(client, connect, clock):
    connect(TAY, "Tay")
    clock.advance(60)
    connect(TAY, "Tay 2")
    assert owner_list(client) == [{"id": 1, "name": "Tay 2", "added_at": "2026-12-15T10:01:00+07:00"}]


def test_link_has_a_qr_of_the_same_url(client, live, monkeypatch):
    drawn = []
    real_qr_png = admin.qr_png
    monkeypatch.setattr(admin, "qr_png", lambda text: (drawn.append(text), real_qr_png(text))[1])
    body = client.post("/api/admin/telegram/link").get_json()
    assert drawn == [body["url"]]
    assert body["qr"].startswith("data:image/png;base64,iVBOR")
    assert body["expires_in"] == 600
    assert re.fullmatch(r"[A-Za-z0-9_-]{1,64}", body["url"][len(START_URL):])  # ข้อกำหนดของ t.me/<บอท>?start=


def test_owner_code_stops_working_after_ten_minutes(client, press_start, clock):
    code = link_code(client)
    clock.advance(601)
    assert "หมดอายุ" in press_start(code)
    assert owner_list(client) == []
    clock.advance(-1)
    assert press_start(code).startswith("✅")


def test_forged_owner_codes_are_refused(app, client, press_start, clock):
    _, expires, sig = link_code(client).split("-")
    far = str(int(expires) + 86400)
    receipt_sig = receipt_code(app.secret_key, int(far)).split("-")[1]
    for code in (f"owner-{far}-{sig}",  # ยืดอายุ QR เอง
                 f"owner-{far}-{receipt_sig}",  # เอาลายเซ็นของใบเสร็จมาใช้
                 owners.link_code("other key", clock()), "owner-", f"owner-{expires}", f"owner-๑-{sig}"):
        assert "หมดอายุ" in press_start(code)
    assert owner_list(client) == []


def test_page_knows_when_the_bot_is_not_ready(client):
    assert client.get("/api/admin/telegram").get_json() == {"bot": None, "owners": []}
    assert client.post("/api/admin/telegram/link").status_code == 503


@pytest.mark.parametrize("method,path", [
    ("get", "/api/admin/telegram"), ("post", "/api/admin/telegram/link"), ("delete", "/api/admin/telegram/owners/1"),
])
def test_owner_api_requires_login(anon, method, path):
    assert getattr(anon, method)(path).status_code == 401


# ---------- น้ำออกจากตู้ → แจ้ง ----------

def test_each_sale_tells_every_owner_what_went_out_and_what_is_left(client, connect, api, conn):
    connect(TAY, "Tay")
    connect(NOP, "Nop")
    conn.execute("UPDATE drinks SET stock = 12 WHERE id IN (1, 3)")
    oid = sell(client, (3, 2), (1, 1))
    text = "\n".join([
        f"📦 น้ำออกจากตู้ (บิล #{oid})",
        "• โคล่า × 2 (เหลือ 10 ขวด)",
        "• น้ำดื่ม × 1 (เหลือ 11 ขวด)",
        "รวม 44 บาท",
        "",
        "วันนี้ออกไปแล้ว 3 ขวด: โคล่า 2, น้ำดื่ม 1",
    ])
    assert api.sent == [(TAY, text), (NOP, text)]


@pytest.mark.parametrize("stock,left", [
    (6, "เหลือ 4 ขวด"), (5, "เหลือ 3 ขวด ⚠️ ใกล้หมด"), (2, "⚠️ หมดแล้ว"),  # เกณฑ์ใกล้หมดเริ่มต้น = 3
])
def test_low_or_empty_stock_is_flagged(client, connect, api, conn, stock, left):
    connect()
    conn.execute("UPDATE drinks SET stock = ? WHERE id = 1", (stock,))
    sell(client, (1, 2))
    assert f"• น้ำดื่ม × 2 ({left})\n" in api.sent[0][1]


def test_two_bills_for_the_last_bottles_warn_about_the_missing_ones(client, connect, api, conn):
    # สต็อกตัดตอนจ่าย สองบิลจึงสั่งน้ำขวดสุดท้ายพร้อมกันได้
    connect()
    conn.execute("UPDATE drinks SET stock = 3 WHERE id = 1")
    first, second = create(client, (1, 2)), create(client, (1, 2))
    confirm(client, first)
    confirm(client, second)
    assert "• น้ำดื่ม × 2 (⚠️ ในตู้มีไม่พอ ขาด 1 ขวด)\n" in api.sent[1][1]


def test_drinks_given_for_a_late_bill_are_reported_too(client, connect, api, clock):
    connect()
    oid = create(client, (3, 2))
    clock.advance(301)
    assert confirm(client, oid) == "paid_late"
    assert api.sent == []  # ประตูยังไม่เปิด น้ำยังอยู่ในตู้
    client.post(f"/api/admin/orders/{oid}/resolve", json={"action": "gave_drinks"})
    (_, text), = api.sent
    assert text.startswith(f"📦 ให้น้ำลูกค้าที่จ่ายช้าแล้ว (บิล #{oid})\n• โคล่า × 2 ")
    assert text.endswith("วันนี้ออกไปแล้ว 2 ขวด: โคล่า 2")


def test_nothing_is_sent_when_no_drink_leaves(client, connect, api, clock):
    connect()
    cancelled, refunded = create(client, (3, 1)), create(client, (3, 1))
    client.post(f"/api/orders/{cancelled}/cancel")
    clock.advance(301)
    confirm(client, refunded)
    client.post(f"/api/admin/orders/{refunded}/resolve", json={"action": "refund"})
    assert api.sent == []


def test_today_counts_only_what_left_the_fridge_today(client, connect, api, clock):
    connect()
    given_today, refunded = create(client, (3, 1)), create(client, (3, 1))
    sell(client, (3, 5))
    clock.advance(301)
    confirm(client, given_today)
    confirm(client, refunded)
    clock.advance(24 * 3600)  # วันใหม่: บิลจ่ายช้าของเมื่อวานเพิ่งให้น้ำวันนี้
    client.post(f"/api/admin/orders/{given_today}/resolve", json={"action": "gave_drinks"})
    client.post(f"/api/admin/orders/{refunded}/resolve", json={"action": "refund"})
    create(client, (3, 1))  # ยังไม่จ่าย
    api.calls.clear()
    sell(client, (1, 2))
    assert api.sent[0][1].endswith("\n\nวันนี้ออกไปแล้ว 3 ขวด: น้ำดื่ม 2, โคล่า 1")


def test_door_that_did_not_open_is_reported_as_a_problem(client, connect, api, door):
    def broken(reason, order_id=None):
        raise RuntimeError("GPIO busy")

    connect()
    door.unlock = broken
    oid = sell(client, (3, 1))
    (_, text), = api.sent
    assert text.startswith(f"⚠️ ประตูไม่เปิด ลูกค้ายังหยิบน้ำไม่ได้ (บิล #{oid})\n")
    assert "ปลดล็อกประตู" in text and "น้ำออกจากตู้" not in text


def test_removed_owner_is_not_told_anymore(client, connect, api, conn):
    connect(TAY, "Tay")
    connect(NOP, "Nop")
    tay = owner_list(client)[0]["id"]
    assert client.delete(f"/api/admin/telegram/owners/{tay}").status_code == 204
    assert client.delete(f"/api/admin/telegram/owners/{tay}").status_code == 404
    sell(client, (3, 1))
    assert [to for to, _ in api.sent] == [NOP]
    row = conn.execute("SELECT detail FROM events WHERE kind = 'telegram_owner_removed'").fetchone()
    assert row["detail"] == "Tay by=owner"


# ---------- แจ้งเตือนพลาดต้องไม่กระทบการขาย ----------

def test_event_log_says_which_owner_could_not_be_reached(client, connect, api, conn):
    connect(TAY, "Tay")
    connect(NOP, "Nop")
    api.fail["sendMessage"] = [http_error(403, "bot was blocked by the user")]
    oid = sell(client, (3, 1))
    rows = conn.execute("SELECT kind, detail FROM events WHERE order_id = ? AND kind LIKE 'telegram_%'", (oid,))
    assert [tuple(r) for r in rows] == [
        ("telegram_failed", "shop Tay: 403 bot was blocked by the user"), ("telegram_sent", "shop Nop")]


def test_broken_notification_never_breaks_the_sale(client, connect, api, door, monkeypatch, caplog):
    connect()
    monkeypatch.setattr(owners, "items_out_text", lambda *a: 1 / 0)
    oid = sell(client, (3, 1))
    assert door.unlocks == [("paid", oid)] and api.sent == []
    assert "ZeroDivisionError" in caplog.text


def test_slow_telegram_does_not_delay_sale_or_door(client, connect, live, door, monkeypatch):
    connect()
    monkeypatch.undo()  # กลับไปส่งแบบแยก thread เหมือนใช้งานจริง
    started, release = threading.Event(), threading.Event()
    monkeypatch.setattr(live, "_call", lambda *a, **k: (started.set(), release.wait(10)))
    oid = sell(client, (3, 1))  # ต้องตอบทั้งที่ Telegram ยังไม่ตอบ
    assert door.unlocks == [("paid", oid)]
    assert started.wait(5) and not release.is_set()
    release.set()


def test_shop_without_a_bot_sends_nothing(app, client, connect, api):
    connect()
    app.extensions["telegram"]._token = ""  # เอา token ออกหลังเคยเชื่อมไว้แล้ว
    sell(client, (3, 1))
    assert api.sent == []
