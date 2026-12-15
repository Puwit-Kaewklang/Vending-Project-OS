def events(conn):
    return [(r["kind"], r["detail"]) for r in conn.execute("SELECT kind, detail FROM events ORDER BY id")]


def test_unlock_requires_login(anon, app):
    assert anon.post("/api/admin/door/unlock").status_code == 401
    assert not app.extensions["lock"].is_unlocked


def test_unlock_opens_door_and_logs_user(client, door, conn):
    res = client.post("/api/admin/door/unlock")
    assert res.status_code == 200
    assert res.get_json() == {"unlocked": True}
    assert door.unlocks == [("manual", None)]
    assert door.is_unlocked
    assert ("manual_unlock", "by=owner") in events(conn)


def test_unlock_failure_returns_503(client, door, conn):
    def broken(reason, order_id=None):
        raise RuntimeError("GPIO busy")

    door.unlock = broken
    res = client.post("/api/admin/door/unlock")
    assert res.status_code == 503
    assert res.is_json
    assert "unlock_failed" in [k for k, _ in events(conn)]
