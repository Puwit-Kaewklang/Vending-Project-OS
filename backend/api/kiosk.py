"""API ที่หน้าตู้ (index.html) ใช้ + ช่องทางยืนยันเงินจากระบบภายนอก"""

from __future__ import annotations

import hmac

from flask import Blueprint, Response, current_app, jsonify, request

from ..core import drinks, orders, settings_store
from ..db import get_db
from ..errors import ApiError
from ..core.promptpay import build_payload, qr_png

bp = Blueprint("kiosk", __name__, url_prefix="/api")


def now():
    return current_app.config["CLOCK"]()


def json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


@bp.get("/settings")
def get_settings():
    return jsonify(settings_store.public_settings(get_db()))


@bp.get("/drinks")
def list_drinks():
    return jsonify(drinks.list_drinks(get_db(), active_only=True))


@bp.post("/orders")
def create_order():
    order = orders.create_order(get_db(), now(), json_body().get("items"))
    order["qr_url"] = f"/api/orders/{order['id']}/qr.png"
    return jsonify(order), 201


@bp.get("/orders/<int:order_id>")
def order_status(order_id):
    o = orders.get_order(get_db(), now(), order_id)
    return jsonify(id=o["id"], status=o["status"])


@bp.get("/orders/<int:order_id>/qr.png")
def order_qr(order_id):
    o = orders.get_order(get_db(), now(), order_id)
    if o["status"] != "pending":
        raise ApiError(404, "order is not waiting for payment")
    png = qr_png(build_payload(current_app.config["PROMPTPAY_ID"], o["total"]))
    return Response(png, mimetype="image/png", headers={"Cache-Control": "no-store"})


@bp.post("/orders/<int:order_id>/cancel")
def cancel_order(order_id):
    orders.cancel_order(get_db(), now(), order_id)
    return "", 204


@bp.post("/orders/<int:order_id>/paid")
def order_paid(order_id):
    """สำหรับระบบตรวจเงินอัตโนมัติในอนาคต ต้องส่ง header X-Payment-Secret
    (ตั้ง CHILLSIP_PAYMENT_SECRET ใน config; ว่าง = ปิดช่องทางนี้)"""
    secret = current_app.config.get("PAYMENT_SECRET") or ""
    given = request.headers.get("X-Payment-Secret", "")
    if not secret or not hmac.compare_digest(secret.encode(), given.encode()):
        raise ApiError(403, "invalid payment secret")
    o = orders.confirm_payment(get_db(), now(), order_id, current_app.extensions["lock"], "api")
    return jsonify(id=o["id"], status=o["status"])
