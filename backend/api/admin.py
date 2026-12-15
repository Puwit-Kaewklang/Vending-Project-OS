"""API หลังบ้าน (admin/) — ต้องล็อกอินทุก endpoint ยกเว้น /login"""

from __future__ import annotations

import base64
import logging

from flask import Blueprint, current_app, jsonify, request, session

from ..core import auth, drinks, orders, owners, settings_store
from .kiosk import json_body, now
from ..db import get_db
from ..errors import ApiError
from ..core.events import log_event
from ..core.promptpay import qr_png

log = logging.getLogger("chillsip")

bp = Blueprint("admin", __name__, url_prefix="/api/admin")


def door():
    return current_app.extensions["lock"]


def telegram():
    return current_app.extensions["telegram"]


def images_dir() -> str:
    return current_app.config["IMAGES_DIR"]


# ---------- เข้าสู่ระบบ ----------

PUBLIC_ENDPOINTS = {"admin.login"}


@bp.before_request
def require_login():
    if request.endpoint in PUBLIC_ENDPOINTS:
        return None
    if auth.current_admin() is None:
        raise ApiError(401, "login required")
    return None


@bp.post("/login")
def login():
    throttle = current_app.extensions["login_throttle"]
    ip = request.remote_addr or "?"
    t = now()
    if throttle.blocked(ip, t):
        raise ApiError(429, "too many failed attempts, wait 5 minutes")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    # ตรวจรหัสทีละคำขอ: scrypt ใช้ RAM/CPU มากบน Pi 3 ถ้ายิงพร้อมกันหลายอันจะแย่ง thread ของหน้าตู้
    gate = current_app.extensions["login_gate"]
    if not gate.acquire(blocking=False):
        raise ApiError(429, "another login is in progress, try again")
    try:
        throttle.fail(ip, t)  # นับก่อนตรวจ สำเร็จแล้วค่อยล้าง
        user = auth.check_password(get_db(), data.get("username"), data.get("password"))
    finally:
        gate.release()
    if user is None:
        raise ApiError(401, "wrong username or password")
    throttle.reset(ip)
    auth.start_session(user)
    return jsonify(username=user["username"])


@bp.post("/logout")
def logout():
    session.clear()
    return "", 204


@bp.get("/me")
def me():
    return jsonify(username=auth.current_admin()["username"])


# ---------- น้ำ (A3) ----------

@bp.get("/drinks")
def list_drinks():
    return jsonify(drinks.list_drinks(get_db()))


@bp.post("/drinks")
def create_drink():
    return jsonify(drinks.create_drink(get_db(), json_body(), images_dir())), 201


# ต้องลงทะเบียนก่อน /drinks/<int:id> (ถึง int converter จะไม่จับ "order" อยู่แล้วก็ตาม)
@bp.put("/drinks/order")
def reorder_drinks():
    drinks.reorder(get_db(), json_body().get("ids"))
    return "", 204


@bp.put("/drinks/stock")
def adjust_stock():
    """ปรับสต็อกหลายรายการครั้งเดียว (ปุ่ม "ยืนยันจำนวน") — ส่งส่วนต่าง ไม่ใช่ตัวเลขสุดท้าย"""
    user = auth.current_admin()["username"]
    return jsonify(drinks.adjust_stock(get_db(), json_body().get("changes"), by=user))


@bp.put("/drinks/<int:drink_id>")
def update_drink(drink_id):
    return jsonify(drinks.update_drink(get_db(), drink_id, json_body(), images_dir()))


# ---------- บิล (A4) ----------

@bp.get("/orders")
def list_orders():
    args = request.args
    result = orders.list_orders(
        get_db(), now(),
        from_date=args.get("from"), to_date=args.get("to"),
        status=args.get("status"), unresolved=args.get("unresolved") == "1",
    )
    return jsonify(result)


@bp.post("/orders/<int:order_id>/resolve")
def resolve_order(order_id):
    body = json_body()
    return jsonify(orders.resolve_order(get_db(), now(), order_id, body.get("action"), body.get("note"),
                                        door(), telegram()))


@bp.post("/orders/<int:order_id>/confirm-payment")
def confirm_payment(order_id):
    """เจ้าของร้านเห็นเงินเข้าแอปธนาคารแล้วกดยืนยัน"""
    return jsonify(orders.confirm_payment(get_db(), now(), order_id, door(), "admin", telegram()))


# ---------- ค่าตั้งร้าน (A6) ----------

@bp.get("/settings")
def get_settings():
    return jsonify(settings_store.admin_settings(get_db(), current_app.config["PROMPTPAY_ID"]))


@bp.put("/settings")
def save_settings():
    conn = get_db()
    settings_store.save_settings(conn, json_body())
    return jsonify(settings_store.admin_settings(conn, current_app.config["PROMPTPAY_ID"]))


# ---------- แจ้งเตือนเจ้าของร้านทาง Telegram (A6) ----------

@bp.get("/telegram")
def telegram_status():
    """bot = None: ยังไม่ได้ตั้ง token หรือ server ต่อ Telegram ไม่ได้"""
    bot = telegram()
    return jsonify(bot=bot.username if bot.online else None, owners=owners.list_owners(get_db()))


@bp.post("/telegram/link")
def telegram_link():
    """ลิงก์ให้เจ้าของร้านเปิดหรือสแกนแล้วกด Start เพื่อรับแจ้งเตือน"""
    url = telegram().link(owners.link_code(current_app.secret_key, now()))
    if url is None:
        raise ApiError(503, "telegram bot is not connected")
    qr = "data:image/png;base64," + base64.b64encode(qr_png(url)).decode()
    return jsonify(url=url, qr=qr, expires_in=owners.LINK_S)


@bp.delete("/telegram/owners/<int:owner_id>")
def remove_telegram_owner(owner_id):
    owners.remove_owner(get_db(), now(), owner_id, by=auth.current_admin()["username"])
    return "", 204


# ---------- ประตู ----------

@bp.post("/door/unlock")
def unlock_door():
    """เจ้าของร้านปลดล็อกเอง (เติมน้ำ / ประตูไม่เปิดให้ลูกค้าที่จ่ายแล้ว)
    ล็อกกลับเองเมื่อประตูเปิดแล้วปิด หรือครบ CHILLSIP_RELOCK_SECONDS"""
    conn, user = get_db(), auth.current_admin()["username"]
    try:
        door().unlock("manual", None)
    except Exception as err:
        log.exception("manual unlock failed")
        log_event(conn, "unlock_failed", None, f"manual by={user}: {err}", at=now())
        raise ApiError(503, "could not unlock the door")
    log_event(conn, "manual_unlock", None, f"by={user}", at=now())
    return jsonify(unlocked=True)
