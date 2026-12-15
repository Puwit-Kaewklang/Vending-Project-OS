import pytest

SECRET = {"X-Payment-Secret": "s3cret"}


def create(client, *lines):
    return client.post("/api/orders", json={"items": [{"drink_id": d, "quantity": q} for d, q in lines]})


# ---------- หน้าตู้ ----------

def test_get_settings(client):
    res = client.get("/api/settings")
    assert res.status_code == 200
    assert res.get_json()["shop_name"] == "ChillSip"
    assert "low_stock_threshold" not in res.get_json()


def test_get_drinks_active_only_sorted(client):
    client.put("/api/admin/drinks/2", json={"is_active": False})
    drinks = client.get("/api/drinks").get_json()
    assert [d["id"] for d in drinks] == [1, 3, 4, 5, 6, 7, 8]
    assert drinks[-2]["stock"] == 0  # หมดแล้วยังส่งมา


def test_create_order(client):
    res = create(client, (3, 2), (1, 1))
    assert res.status_code == 201
    body = res.get_json()
    assert body == {"id": 1001, "total": 44, "qr_url": "/api/orders/1001/qr.png",
                    "expires_at": "2026-12-15T10:05:00+07:00"}


@pytest.mark.parametrize("kwargs", [
    {"data": "not json", "content_type": "application/json"},
    {"json": {}}, {"json": {"items": "x"}}, {"json": []},
    {"json": {"items": [{"drink_id": 1, "quantity": "2"}]}},
    {"json": {"items": [{"drink_id": 1, "quantity": True}]}},
])
def test_create_order_rejects_bad_body(client, kwargs):
    res = client.post("/api/orders", **kwargs)
    assert res.status_code == 400
    assert res.is_json


def test_create_order_out_of_stock_409(client):
    assert create(client, (7, 1)).status_code == 409


def test_order_status(client, clock):
    oid = create(client, (1, 1)).get_json()["id"]
    assert client.get(f"/api/orders/{oid}").get_json() == {"id": oid, "status": "pending"}
    clock.advance(300)
    assert client.get(f"/api/orders/{oid}").get_json()["status"] == "expired"


def test_order_status_404(client):
    assert client.get("/api/orders/9999").status_code == 404


def test_qr_png(client):
    oid = create(client, (1, 1)).get_json()["id"]
    res = client.get(f"/api/orders/{oid}/qr.png")
    assert res.status_code == 200
    assert res.mimetype == "image/png"
    assert res.data.startswith(b"\x89PNG")
    assert "no-store" in res.headers["Cache-Control"]


def test_qr_png_only_while_pending(client):
    oid = create(client, (1, 1)).get_json()["id"]
    client.post(f"/api/orders/{oid}/cancel")
    assert client.get(f"/api/orders/{oid}/qr.png").status_code == 404


def test_cancel(client):
    oid = create(client, (1, 1)).get_json()["id"]
    assert client.post(f"/api/orders/{oid}/cancel").status_code == 204
    assert client.get(f"/api/orders/{oid}").get_json()["status"] == "cancelled"


# ---------- ช่องทางยืนยันเงินภายนอก ----------

def test_paid_endpoint_requires_secret(client, door):
    oid = create(client, (1, 1)).get_json()["id"]
    assert client.post(f"/api/orders/{oid}/paid").status_code == 403
    assert client.post(f"/api/orders/{oid}/paid", headers={"X-Payment-Secret": "nope"}).status_code == 403
    res = client.post(f"/api/orders/{oid}/paid", headers=SECRET)
    assert res.status_code == 200
    assert res.get_json() == {"id": oid, "status": "paid"}
    assert door.unlocks == [("paid", oid)]


def test_paid_endpoint_disabled_without_secret(app, client):
    app.config["PAYMENT_SECRET"] = ""
    oid = create(client, (1, 1)).get_json()["id"]
    assert client.post(f"/api/orders/{oid}/paid", headers={"X-Payment-Secret": ""}).status_code == 403


# ---------- หลังบ้าน: น้ำ ----------

def test_admin_drinks_include_inactive(client):
    client.put("/api/admin/drinks/2", json={"is_active": False})
    drinks = client.get("/api/admin/drinks").get_json()
    assert len(drinks) == 8


def test_admin_create_drink(client):
    res = client.post("/api/admin/drinks", json={"name": "โซดา", "size_ml": 325, "price": 12, "stock": 4})
    assert res.status_code == 201
    assert res.get_json()["id"] == 9


def test_admin_update_drink(client):
    res = client.put("/api/admin/drinks/1", json={"stock": 9})
    assert res.status_code == 200 and res.get_json()["stock"] == 9
    assert client.put("/api/admin/drinks/1", json={"price": 0}).status_code == 400


def test_admin_reorder(client):
    res = client.put("/api/admin/drinks/order", json={"ids": [8, 7, 6, 5, 4, 3, 2, 1]})
    assert res.status_code == 204
    assert client.get("/api/drinks").get_json()[0]["id"] == 8


# ---------- หลังบ้าน: บิล ----------

def test_admin_orders_by_date(client):
    create(client, (1, 1))
    res = client.get("/api/admin/orders?from=2026-12-15&to=2026-12-15")
    assert res.status_code == 200
    assert len(res.get_json()) == 1
    assert client.get("/api/admin/orders?from=2026-12-16&to=2026-12-16").get_json() == []


def test_admin_orders_bad_date_400(client):
    assert client.get("/api/admin/orders?from=15-12-2026&to=2026-12-15").status_code == 400


def test_admin_confirm_and_resolve_late(client, clock, door):
    oid = create(client, (3, 2)).get_json()["id"]
    clock.advance(301)
    res = client.post(f"/api/admin/orders/{oid}/confirm-payment")
    assert res.status_code == 200 and res.get_json()["status"] == "paid_late"
    late = client.get("/api/admin/orders?status=paid_late&unresolved=1").get_json()
    assert [o["id"] for o in late] == [oid]
    res = client.post(f"/api/admin/orders/{oid}/resolve", json={"action": "gave_drinks", "note": "หยิบเอง"})
    assert res.status_code == 200
    assert res.get_json()["resolution"]["action"] == "gave_drinks"
    assert door.unlocks == [("gave_drinks", oid)]
    assert client.get("/api/admin/orders?status=paid_late&unresolved=1").get_json() == []


def test_admin_resolve_bad_body_400(client):
    assert client.post("/api/admin/orders/1001/resolve", data="x", content_type="application/json").status_code == 400


# ---------- หลังบ้าน: ค่าตั้งร้าน ----------

def test_admin_settings_never_leaks_full_promptpay(client):
    res = client.get("/api/admin/settings")
    assert res.get_json()["promptpay_masked"] == "xxx-xxx-5678"
    assert b"0812345678" not in res.data


def test_admin_save_settings(client):
    body = client.get("/api/admin/settings").get_json()
    body.update(shop_name="ร้านใหม่", max_items=5)
    res = client.put("/api/admin/settings", json=body)
    assert res.status_code == 200
    assert res.get_json()["shop_name"] == "ร้านใหม่"
    assert res.get_json()["promptpay_masked"] == "xxx-xxx-5678"
    assert client.get("/api/settings").get_json()["max_items"] == 5
    assert client.put("/api/admin/settings", json={"max_items": 99}).status_code == 400


# ---------- ครบวงจร ----------

def test_full_flow(client, door, conn):
    oid = create(client, (3, 2)).get_json()["id"]
    assert client.get(f"/api/orders/{oid}").get_json()["status"] == "pending"
    assert client.post(f"/api/admin/orders/{oid}/confirm-payment").status_code == 200
    assert client.get(f"/api/orders/{oid}").get_json()["status"] == "paid"
    assert conn.execute("SELECT stock FROM drinks WHERE id = 3").fetchone()[0] == 8
    assert door.is_unlocked


def test_admin_adjust_stock(client):
    before = client.get("/api/admin/drinks").get_json()
    s = {d["id"]: d["stock"] for d in before}
    res = client.put("/api/admin/drinks/stock", json={"changes": [{"id": 1, "delta": 2}, {"id": 3, "delta": -1}]})
    assert res.status_code == 200
    out = {d["id"]: d["stock"] for d in res.get_json()}
    assert out == {1: s[1] + 2, 3: s[3] - 1}
    assert client.put("/api/admin/drinks/stock", json={"changes": []}).status_code == 400


def test_stock_api_requires_login(anon):
    res = anon.put("/api/admin/drinks/stock", json={"changes": [{"id": 1, "delta": 2}]})
    assert res.status_code == 401
