import base64
import io
from pathlib import Path

import pytest
from PIL import Image


def jpeg_url(size=(40, 30), color=(200, 30, 30)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def images_dir(app):
    return Path(app.config["IMAGES_DIR"])


def files(app):
    d = images_dir(app)
    return sorted(p.name for p in d.iterdir()) if d.exists() else []


def test_update_with_image_saves_file_and_serves_it(app, client):
    res = client.put("/api/admin/drinks/1", json={"image": jpeg_url()})
    assert res.status_code == 200
    url = res.get_json()["image_url"]
    assert url.startswith("/images/drink-1-") and url.endswith(".jpg")
    assert files(app) == [url.rsplit("/", 1)[1]]
    img = client.get(url)
    assert img.status_code == 200 and img.data[:3] == b"\xff\xd8\xff"
    # หน้าตู้เห็นรูปด้วย
    kiosk = {d["id"]: d for d in client.get("/api/drinks").get_json()}
    assert kiosk[1]["image_url"] == url


def test_image_public_without_login(app, client, anon):
    url = client.put("/api/admin/drinks/1", json={"image": jpeg_url()}).get_json()["image_url"]
    client.post("/api/admin/logout")
    assert anon.get(url).status_code == 200


def test_create_drink_with_image(app, client):
    res = client.post("/api/admin/drinks", json={
        "name": "โซดา", "size_ml": 325, "price": 12, "stock": 4, "image": jpeg_url()})
    assert res.status_code == 201
    d = res.get_json()
    assert d["image_url"].startswith(f"/images/drink-{d['id']}-")
    assert len(files(app)) == 1


def test_replace_image_deletes_old_file(app, client):
    first = client.put("/api/admin/drinks/1", json={"image": jpeg_url()}).get_json()["image_url"]
    second = client.put("/api/admin/drinks/1", json={"image": jpeg_url(color=(0, 0, 255))}).get_json()["image_url"]
    assert first != second
    assert files(app) == [second.rsplit("/", 1)[1]]
    assert client.get(first).status_code == 404


def test_remove_image(app, client):
    client.put("/api/admin/drinks/1", json={"image": jpeg_url()})
    d = client.put("/api/admin/drinks/1", json={"image": None}).get_json()
    assert d["image_url"] == ""
    assert files(app) == []


def test_update_without_image_keeps_it(app, client):
    url = client.put("/api/admin/drinks/1", json={"image": jpeg_url()}).get_json()["image_url"]
    d = client.put("/api/admin/drinks/1", json={"price": 11}).get_json()
    assert d["image_url"] == url and files(app) == [url.rsplit("/", 1)[1]]


@pytest.mark.parametrize("image", [
    "data:image/jpeg;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\nxxxx").decode(),  # ไม่ใช่ JPEG
    "data:image/png;base64,iVBORw0KGgo=",
    "data:image/jpeg;base64,!!!not-base64!!!",
    "data:image/jpeg;base64,",
    "https://example.com/a.jpg",
    123, True, {},
])
def test_image_rejects_non_jpeg(app, client, image):
    assert client.put("/api/admin/drinks/1", json={"image": image}).status_code == 400
    assert files(app) == []


def test_image_rejects_too_big(app, client):
    big = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"\0" * (1024 * 1024)).decode()
    assert client.put("/api/admin/drinks/1", json={"image": big}).status_code in (400, 413)
    assert files(app) == []


def test_bad_update_writes_no_file(app, client):
    res = client.put("/api/admin/drinks/1", json={"price": 0, "image": jpeg_url()})
    assert res.status_code == 400
    assert files(app) == []
    assert client.put("/api/admin/drinks/999", json={"image": jpeg_url()}).status_code == 404
    assert files(app) == []


@pytest.mark.parametrize("path", ["/images/../t.db", "/images/..%2Ft.db", "/images/nope.jpg"])
def test_images_route_no_traversal(app, client, path):
    assert client.get(path).status_code == 404


def test_images_require_login_to_upload(anon):
    assert anon.put("/api/admin/drinks/1", json={"image": jpeg_url()}).status_code == 401
