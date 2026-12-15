"""รัน server หรือจัดการบัญชีหลังบ้าน

    python -m backend                       เปิด server
    python -m backend create-admin <ชื่อ>    สร้างบัญชี / เปลี่ยนรหัสผ่าน
"""

from __future__ import annotations

import argparse
import getpass
import logging
import sys

from . import db
from .core import auth
from .config import load_config


def serve_app() -> None:
    from waitress import serve

    from . import create_app

    app = create_app()
    host, port = app.config["HOST"], app.config["PORT"]
    logging.getLogger("chillsip").info("ChillSip listening on http://%s:%s (lock=%s, telegram=%s)",
                                       host, port, app.config["LOCK"],
                                       "on" if app.extensions["telegram"].enabled else "off")
    app.extensions["telegram"].start()
    try:
        serve(app, host=host, port=port, threads=4)
    finally:
        app.extensions["telegram"].close()
        app.extensions["lock"].close()


def create_admin(username: str) -> int:
    # ไม่สร้าง app (ไม่แตะ GPIO) ใช้แค่ฐานข้อมูล
    cfg = load_config()
    conn = db.connect(cfg["DB_PATH"])
    try:
        db.init_db(conn, cfg["SEED_PATH"])
        password = getpass.getpass("รหัสผ่านใหม่: ")
        if password != getpass.getpass("พิมพ์อีกครั้ง: "):
            print("รหัสผ่านไม่ตรงกัน", file=sys.stderr)
            return 1
        auth.set_password(conn, username, password)
    except ValueError as err:
        print(err, file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(f"บันทึกบัญชี {username} แล้ว (session เก่าของบัญชีนี้ใช้ไม่ได้แล้ว)")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend")
    sub = parser.add_subparsers(dest="command")
    p = sub.add_parser("create-admin", help="สร้างบัญชีหลังบ้าน หรือเปลี่ยนรหัสผ่าน")
    p.add_argument("username")
    args = parser.parse_args(argv)
    if args.command == "create-admin":
        return create_admin(args.username)
    serve_app()
    return 0


if __name__ == "__main__":
    sys.exit(main())
