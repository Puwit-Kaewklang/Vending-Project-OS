"""ChillSip backend: Flask + SQLite บน Raspberry Pi"""

from __future__ import annotations

import logging
from datetime import timedelta
from urllib.parse import quote

from flask import Flask, redirect, request, send_from_directory

from . import auth, db
from .config import load_config
from .errors import register_error_handlers
from .events import log_event
from .lock import make_lock
from .promptpay import build_payload
from .timeutil import utcnow


def create_app(config: dict | None = None) -> Flask:
    cfg = load_config()
    cfg.update(config or {})

    _check_promptpay(cfg)

    app = Flask(__name__, static_folder=None)
    app.config.update(cfg)
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024  # รูป QR LINE ใน settings ~30–50 KB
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

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    conn = db.connect(app.config["DB_PATH"])
    try:
        db.init_db(conn, app.config["SEED_PATH"])
    finally:
        conn.close()
    app.teardown_appcontext(db.close_db)

    app.extensions["lock"] = _make_door(app)

    from . import api_admin, api_kiosk

    app.register_blueprint(api_kiosk.bp)
    app.register_blueprint(api_admin.bp)
    register_error_handlers(app)
    _register_static(app)
    return app


DEMO_PROMPTPAY_ID = "0812345678"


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


def _make_door(app: Flask):
    door = make_lock(app.config)
    db_path = app.config["DB_PATH"]

    def record(kind, order_id, detail):
        # มาจาก thread ของ timer / gpiozero จึงเปิด connection ของตัวเอง
        conn = db.connect(db_path)
        try:
            log_event(conn, kind, order_id, detail)
        finally:
            conn.close()

    door.on_event = record
    return door


def _register_static(app: Flask) -> None:
    frontend = app.config["FRONTEND_DIR"]

    @app.get("/")
    def index():
        return send_from_directory(frontend, "index.html")

    def login_redirect():
        target = request.full_path.rstrip("?")
        return redirect(f"/admin/login.html?next={quote(target, safe='')}")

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
        # หน้าหลังบ้านต้องล็อกอิน (css / js / ฟอนต์ไม่ต้อง)
        if (path.startswith("admin/") and path.endswith(".html")
                and path != "admin/login.html" and auth.current_admin() is None):
            return login_redirect()
        return send_from_directory(frontend, path)
