import pytest

from backend.core import auth


def test_set_and_check_password(conn):
    auth.set_password(conn, "owner", "password123")
    user = auth.check_password(conn, "owner", "password123")
    assert user["username"] == "owner"
    assert len(user["pw_tag"]) == 16


def test_wrong_password_none(conn):
    auth.set_password(conn, "owner", "password123")
    assert auth.check_password(conn, "owner", "nope-nope") is None
    assert auth.check_password(conn, "ghost", "password123") is None


def test_username_case_insensitive(conn):
    auth.set_password(conn, "Owner", "password123")
    assert auth.check_password(conn, "owner", "password123") is not None


def test_password_not_stored_plain(conn):
    auth.set_password(conn, "owner", "password123")
    stored = conn.execute("SELECT password_hash FROM admins").fetchone()[0]
    assert "password123" not in stored


def test_short_password_rejected(conn):
    with pytest.raises(ValueError):
        auth.set_password(conn, "owner", "short")


@pytest.mark.parametrize("name", ["ab", "has space", "x" * 33, "ไทย"])
def test_bad_username_rejected(conn, name):
    with pytest.raises(ValueError):
        auth.set_password(conn, name, "password123")


def test_reset_password_changes_tag(conn):
    auth.set_password(conn, "owner", "password123")
    before = auth.check_password(conn, "owner", "password123")["pw_tag"]
    auth.set_password(conn, "owner", "another-pass")
    assert auth.check_password(conn, "owner", "password123") is None
    after = auth.check_password(conn, "owner", "another-pass")
    assert after["pw_tag"] != before
    assert conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0] == 1


def test_secret_key_persisted(tmp_path, monkeypatch):
    monkeypatch.delenv("CHILLSIP_SECRET_KEY", raising=False)
    cfg = {"DB_PATH": str(tmp_path / "s.db")}
    first = auth.load_secret_key(cfg)
    assert len(first) >= 32
    assert auth.load_secret_key(cfg) == first
    monkeypatch.setenv("CHILLSIP_SECRET_KEY", "from-env")
    assert auth.load_secret_key(cfg) == "from-env"
