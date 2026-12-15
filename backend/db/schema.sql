-- ChillSip database schema (SQLite)
-- เวลาทุกช่องเก็บเป็น UTC ISO 8601 เช่น 2026-12-15T09:24:00+00:00

CREATE TABLE IF NOT EXISTS drinks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    size_ml     INTEGER NOT NULL CHECK (size_ml > 0),
    price       INTEGER NOT NULL CHECK (price > 0),
    image_url   TEXT    NOT NULL DEFAULT '',
    stock       INTEGER NOT NULL DEFAULT 0 CHECK (stock >= 0),
    is_active   INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    sort_order  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS orders (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    total              INTEGER NOT NULL CHECK (total > 0),
    status             TEXT    NOT NULL
                       CHECK (status IN ('pending', 'paid', 'cancelled', 'expired', 'paid_late')),
    created_at         TEXT    NOT NULL,
    expires_at         TEXT    NOT NULL,
    paid_at            TEXT,
    resolution_action  TEXT    CHECK (resolution_action IN ('refund', 'gave_drinks')),
    resolution_note    TEXT,
    resolved_at        TEXT
);

CREATE INDEX IF NOT EXISTS idx_orders_created ON orders (created_at);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders (status);

-- name / unit_price = ชื่อและราคา ณ ตอนขาย (แก้ราคาน้ำภายหลังแล้วบิลเก่าไม่เปลี่ยน)
CREATE TABLE IF NOT EXISTS order_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id    INTEGER NOT NULL REFERENCES orders (id),
    drink_id    INTEGER NOT NULL REFERENCES drinks (id),
    name        TEXT    NOT NULL,
    unit_price  INTEGER NOT NULL CHECK (unit_price > 0),
    quantity    INTEGER NOT NULL CHECK (quantity > 0)
);

-- ค่าตั้งร้าน เก็บค่าเป็น JSON
CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

-- ประวัติเหตุการณ์สำหรับเจ้าของร้าน: จ่ายแล้ว → ปลดล็อก → ประตูเปิด → ประตูปิด → ล็อก
CREATE TABLE IF NOT EXISTS events (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        TEXT    NOT NULL,
    kind      TEXT    NOT NULL,
    order_id  INTEGER,
    detail    TEXT    NOT NULL DEFAULT ''
);

-- เจ้าของร้านที่รับแจ้งเตือนทาง Telegram (เชื่อมด้วย QR ในหน้าตั้งค่าร้าน)
CREATE TABLE IF NOT EXISTS telegram_owners (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id   INTEGER NOT NULL UNIQUE,
    name      TEXT    NOT NULL,
    added_at  TEXT    NOT NULL
);

-- บัญชีหลังบ้าน สร้างด้วย: python -m backend create-admin <ชื่อ>
CREATE TABLE IF NOT EXISTS admins (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    username       TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash  TEXT    NOT NULL,
    created_at     TEXT    NOT NULL
);
