"""ChillSip backend: Flask + SQLite บน Raspberry Pi"""

from __future__ import annotations

import logging

from flask import Flask, send_from_directory

from . import db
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

    @app.get("/admin/")
    def admin_index():
        return send_from_directory(frontend, "admin/index.html")

    @app.get("/<path:path>")
    def static_file(path):
        if path.startswith("api/"):
            from werkzeug.exceptions import NotFound
            raise NotFound()
        return send_from_directory(frontend, path)
