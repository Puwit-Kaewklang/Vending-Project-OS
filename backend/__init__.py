"""ChillSip backend: Flask + SQLite บน Raspberry Pi"""

from __future__ import annotations

import logging
import os
import posixpath
import threading
from datetime import timedelta
from urllib.parse import quote

from flask import Flask, abort, redirect, request, send_from_directory

from . import db
from .core import auth, images, orders, owners, settings_store
from .config import load_config
from .errors import ApiError, register_error_handlers
from .core.events import log_event
from .hardware.lock import make_lock
from .core.promptpay import build_payload
from .core.telegram import TelegramBot, bill_text, read_receipt_code
from .timeutil import utcnow


def create_app(config: dict | None = None) -> Flask:
    cfg = load_config()
    cfg.update(config or {})
    if not cfg.get("IMAGES_DIR"):
        cfg["IMAGES_DIR"] = os.path.join(os.path.dirname(os.path.abspath(cfg["DB_PATH"])), "images")

    _check_promptpay(cfg)

    app = Flask(__name__, static_folder=None)
    app.config.update(cfg)
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # รูปน้ำ ≤ 1 MB เป็น base64 ~1.4 MB
    app.config["JSON_AS_ASCII"] = False
    app.json.ensure_ascii = False
    app.config.setdefault("CLOCK", utcnow)

    # session หลังบ้าน: cookie ลงลายเซ็น อายุ 7 วัน
    app.secret_key = auth.load_secret_key(app.config)
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=7)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_NAME"] = "chillsip_admin"
    app.extensions["login_throttle"] = auth.LoginThrottle()
    app.extensions["login_gate"] = threading.BoundedSemaphore(1)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    conn = db.connect(app.config["DB_PATH"])
    try:
        db.init_db(conn, app.config["SEED_PATH"])
    finally:
        conn.close()
    app.teardown_appcontext(db.close_db)

    app.extensions["lock"] = _make_door(app)
    app.extensions["telegram"] = _make_telegram(app)

    from .api import admin as api_admin, kiosk as api_kiosk

    app.register_blueprint(api_kiosk.bp)
    app.register_blueprint(api_admin.bp)
    register_error_handlers(app)
    _register_static(app)
    return app


ADMIN_PUBLIC_FILES = ("admin/login.html",)
ADMIN_PUBLIC_SUFFIXES = (".css", ".js")


def _needs_login(path: str) -> bool:
    """ทุกอย่างใต้ admin/ ต้องล็อกอิน ยกเว้นหน้า login, css และ js

    ปรับ path ให้เป็นรูปเดียวก่อนเทียบ (ตัวพิมพ์เล็ก, ตัด ./ ../ และจุด/ช่องว่าง/ทับท้าย)
    เพราะ Windows เปิดไฟล์ได้แม้ชื่อต่างตัวพิมพ์หรือมีจุดต่อท้าย
    """
    norm = posixpath.normpath("/" + path).lstrip("/").lower().rstrip(". /")
    if norm != "admin" and not norm.startswith("admin/"):
        return False
    if norm in ADMIN_PUBLIC_FILES and path == norm:
        return False
    return not (norm.endswith(ADMIN_PUBLIC_SUFFIXES) and path == norm)


DEMO_PROMPTPAY_ID = "0930644418"


def _check_promptpay(cfg: dict) -> None:
    """กันลูกค้าโอนเข้าเลขตัวอย่างบนตู้จริง"""
    if not cfg.get("PROMPTPAY_ID"):
        if cfg["LOCK"] != "mock":
            raise RuntimeError("CHILLSIP_PROMPTPAY_ID is not set (put it in /etc/chillsip.env)")
        cfg["PROMPTPAY_ID"] = DEMO_PROMPTPAY_ID
    try:
        build_payload(cfg["PROMPTPAY_ID"], 1)
    except ValueError as err:
        raise RuntimeError(f"invalid CHILLSIP_PROMPTPAY_ID: {err}") from err


def _event_recorder(app: Flask):
    """ลง event log จาก thread อื่น (timer / gpiozero / Telegram) จึงเปิด connection ของตัวเอง"""
    db_path = app.config["DB_PATH"]

    def record(kind, order_id, detail):
        conn = db.connect(db_path)
        try:
            log_event(conn, kind, order_id, detail)
        finally:
            conn.close()

    return record


def _make_door(app: Flask):
    door = make_lock(app.config)
    door.on_event = _event_recorder(app)
    return door


def _make_telegram(app: Flask) -> TelegramBot:
    """สร้างบอทอย่างเดียว ยังไม่ต่อ Telegram (python -m backend เป็นคนเรียก start())"""

    def on_start(code, chat):
        # เรียกจาก thread ของบอท จึงเปิด connection ของตัวเอง
        conn = db.connect(app.config["DB_PATH"])
        try:
            now = app.config["CLOCK"]()
            if code.startswith("owner-"):
                return owners.connect(conn, now, app.secret_key, code, chat), None
            order_id = read_receipt_code(app.secret_key, code)
            if order_id is None:
                return None
            order = orders.get_order(conn, now, order_id)
            shop = settings_store.get_settings(conn)["shop_name"]
        except ApiError:  # บิลถูกลบไปแล้ว (เริ่มฐานข้อมูลใหม่)
            return None
        finally:
            conn.close()
        return (bill_text(order, f"🧾 ใบเสร็จจาก {shop}"), order_id) if order["status"] == "paid" else None

    bot = TelegramBot(app.config["TELEGRAM_TOKEN"], on_start)
    bot.on_event = _event_recorder(app)
    return bot


def _register_static(app: Flask) -> None:
    frontend = app.config["FRONTEND_DIR"]

    @app.get("/")
    def index():
        return send_from_directory(frontend, "index.html")

    def login_redirect():
        target = request.full_path.rstrip("?")
        return redirect(f"/admin/login.html?next={quote(target, safe='')}")

    @app.get("/images/<name>")
    def drink_image(name):
        # รูปน้ำ (หน้าตู้ใช้ ไม่ต้องล็อกอิน) — รับเฉพาะชื่อไฟล์ที่ระบบสร้าง
        if not images.NAME_RE.match(name):
            abort(404)
        return send_from_directory(app.config["IMAGES_DIR"], name, max_age=86400)

    @app.get("/admin/")
    def admin_index():
        if auth.current_admin() is None:
            return login_redirect()
        return send_from_directory(frontend, "admin/index.html")

    @app.get("/<path:path>")
    def static_file(path):
        if path.startswith("api/"):
            from werkzeug.exceptions import NotFound
            raise NotFound()
        if _needs_login(path) and auth.current_admin() is None:
            return login_redirect()
        return send_from_directory(frontend, path)
