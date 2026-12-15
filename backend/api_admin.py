"""API หลังบ้าน (admin/) — ยังไม่มีระบบเข้าสู่ระบบ ห้ามเปิดให้สาธารณะเข้าถึง"""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from . import drinks, orders, settings_store
from .api_kiosk import json_body, now
from .db import get_db

bp = Blueprint("admin", __name__, url_prefix="/api/admin")


def door():
    return current_app.extensions["lock"]


# ---------- น้ำ (A3) ----------

@bp.get("/drinks")
def list_drinks():
    return jsonify(drinks.list_drinks(get_db()))


@bp.post("/drinks")
def create_drink():
    return jsonify(drinks.create_drink(get_db(), json_body())), 201


# ต้องลงทะเบียนก่อน /drinks/<int:id> (ถึง int converter จะไม่จับ "order" อยู่แล้วก็ตาม)
@bp.put("/drinks/order")
def reorder_drinks():
    drinks.reorder(get_db(), json_body().get("ids"))
    return "", 204


@bp.put("/drinks/<int:drink_id>")
def update_drink(drink_id):
    return jsonify(drinks.update_drink(get_db(), drink_id, json_body()))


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
    return jsonify(orders.resolve_order(get_db(), now(), order_id, body.get("action"), body.get("note"), door()))


@bp.post("/orders/<int:order_id>/confirm-payment")
def confirm_payment(order_id):
    """เจ้าของร้านเห็นเงินเข้าแอปธนาคารแล้วกดยืนยัน"""
    return jsonify(orders.confirm_payment(get_db(), now(), order_id, door(), "admin"))


# ---------- ค่าตั้งร้าน (A6) ----------

@bp.get("/settings")
def get_settings():
    return jsonify(settings_store.admin_settings(get_db(), current_app.config["PROMPTPAY_ID"]))


@bp.put("/settings")
def save_settings():
    conn = get_db()
    settings_store.save_settings(conn, json_body())
    return jsonify(settings_store.admin_settings(conn, current_app.config["PROMPTPAY_ID"]))
