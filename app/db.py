"""SQLite database setup for Naalai Kaikari."""
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def db_path() -> str:
    return os.environ.get("NK_DB", os.path.join(BASE_DIR, "data", "naalai.db"))


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    phone       TEXT NOT NULL UNIQUE,
    pin_hash    TEXT NOT NULL,
    salt        TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('customer', 'shopkeeper')),
    lang        TEXT NOT NULL DEFAULT 'en',
    address     TEXT NOT NULL DEFAULT '',
    lat         REAL,
    lng         REAL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token       TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shops (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id         INTEGER NOT NULL UNIQUE REFERENCES users(id),
    name             TEXT NOT NULL,
    owner_name       TEXT NOT NULL,
    phone            TEXT NOT NULL,
    address          TEXT NOT NULL,
    lat              REAL NOT NULL,
    lng              REAL NOT NULL,
    open_time        TEXT NOT NULL DEFAULT '06:00',
    close_time       TEXT NOT NULL DEFAULT '20:00',
    cutoff_time      TEXT NOT NULL DEFAULT '21:00',
    is_open          INTEGER NOT NULL DEFAULT 1,
    approved         INTEGER NOT NULL DEFAULT 1,
    offers_pickup    INTEGER NOT NULL DEFAULT 1,
    offers_delivery  INTEGER NOT NULL DEFAULT 1,
    base_fee         REAL NOT NULL DEFAULT 20,
    base_km          INTEGER NOT NULL DEFAULT 2,
    per_km_fee       REAL NOT NULL DEFAULT 6,
    max_radius_km    REAL NOT NULL DEFAULT 5,
    free_above       REAL NOT NULL DEFAULT 0,
    min_order        REAL NOT NULL DEFAULT 100,
    upi_id           TEXT NOT NULL DEFAULT '',
    max_orders       INTEGER NOT NULL DEFAULT 0,
    pickup_slots     TEXT NOT NULL DEFAULT '',
    slot_cap         INTEGER NOT NULL DEFAULT 0,
    buffer_pct       INTEGER NOT NULL DEFAULT 25,
    answer_hours     INTEGER NOT NULL DEFAULT 0,
    paid_until       TEXT NOT NULL DEFAULT '',
    created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id    INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    name_en    TEXT NOT NULL,
    name_ta    TEXT NOT NULL DEFAULT '',
    name_hi    TEXT NOT NULL DEFAULT '',
    unit       TEXT NOT NULL DEFAULT 'kg' CHECK (unit IN ('kg', 'bunch', 'piece')),
    est_price  REAL NOT NULL DEFAULT 0,
    in_stock   INTEGER NOT NULL DEFAULT 1,
    removed    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS orders (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id       INTEGER NOT NULL REFERENCES shops(id),
    customer_id   INTEGER NOT NULL REFERENCES users(id),
    order_date    TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'placed'
                  CHECK (status IN ('placed', 'billed', 'completed', 'cancelled')),
    fulfillment   TEXT NOT NULL CHECK (fulfillment IN ('pickup', 'delivery')),
    address       TEXT NOT NULL DEFAULT '',
    lat           REAL,
    lng           REAL,
    distance_km   REAL NOT NULL DEFAULT 0,
    delivery_fee  REAL NOT NULL DEFAULT 0,
    note          TEXT NOT NULL DEFAULT '',
    pickup_slot   TEXT NOT NULL DEFAULT '',
    ready         INTEGER NOT NULL DEFAULT 0,
    payment_mode  TEXT NOT NULL DEFAULT '',
    pay_ref       TEXT NOT NULL DEFAULT '',
    paid          INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    billed_at     TEXT,
    completed_at  TEXT
);

CREATE TABLE IF NOT EXISTS order_items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id       INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    item_id        INTEGER NOT NULL REFERENCES items(id),
    qty_ordered    REAL NOT NULL,
    qty_final      REAL,
    price_per_unit REAL,
    est_price      REAL NOT NULL DEFAULT 0,
    unavailable    INTEGER NOT NULL DEFAULT 0,
    rejected       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS stock_log (
    shop_id   INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    item_id   INTEGER NOT NULL REFERENCES items(id),
    day       TEXT NOT NULL,
    bought    REAL,
    leftover  REAL,
    PRIMARY KEY (shop_id, item_id, day)
);

CREATE TABLE IF NOT EXISTS ratings (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id     INTEGER NOT NULL UNIQUE REFERENCES orders(id),
    shop_id      INTEGER NOT NULL REFERENCES shops(id),
    customer_id  INTEGER NOT NULL REFERENCES users(id),
    stars        INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
    comment      TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS requests (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id      INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    customer_id  INTEGER NOT NULL REFERENCES users(id),
    name         TEXT NOT NULL,
    qty          REAL NOT NULL DEFAULT 1,
    unit         TEXT NOT NULL DEFAULT 'kg' CHECK (unit IN ('kg', 'bunch', 'piece')),
    status       TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'declined')),
    price        REAL,
    item_id      INTEGER REFERENCES items(id),
    customer_answer TEXT NOT NULL DEFAULT '',
    applied      INTEGER NOT NULL DEFAULT 0,
    seen         INTEGER NOT NULL DEFAULT 0,
    answer_by    TEXT,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_requests_shop ON requests(shop_id, status);

CREATE INDEX IF NOT EXISTS idx_orders_shop_date ON orders(shop_id, order_date);
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id);
CREATE TABLE IF NOT EXISTS subscriptions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id    INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    ref        TEXT NOT NULL UNIQUE,
    amount     REAL NOT NULL,
    status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS notices (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    order_id   INTEGER,
    text       TEXT NOT NULL DEFAULT '',
    seen       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notices_user ON notices(user_id, seen);

CREATE INDEX IF NOT EXISTS idx_order_items_order ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_items_shop ON items(shop_id);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    path = db_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        # Upgrade an older database: add any column the new version needs.
        for table, col, ddl in [
            ("items", "removed", "INTEGER NOT NULL DEFAULT 0"),
            ("shops", "max_orders", "INTEGER NOT NULL DEFAULT 0"),
            ("shops", "pickup_slots", "TEXT NOT NULL DEFAULT ''"),
            ("shops", "slot_cap", "INTEGER NOT NULL DEFAULT 0"),
            ("shops", "buffer_pct", "INTEGER NOT NULL DEFAULT 25"),
            ("shops", "answer_hours", "INTEGER NOT NULL DEFAULT 0"),
            ("requests", "customer_answer", "TEXT NOT NULL DEFAULT ''"),
            ("requests", "applied", "INTEGER NOT NULL DEFAULT 0"),
            ("requests", "seen", "INTEGER NOT NULL DEFAULT 0"),
            ("requests", "answer_by", "TEXT"),
            ("orders", "pickup_slot", "TEXT NOT NULL DEFAULT ''"),
            ("orders", "ready", "INTEGER NOT NULL DEFAULT 0"),
            ("orders", "pay_ref", "TEXT NOT NULL DEFAULT ''"),
            ("shops", "paid_until", "TEXT NOT NULL DEFAULT ''"),
        ]:
            have = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
            if col not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
                if col == "paid_until":   # shops that already exist get 30 free days
                    from datetime import date, timedelta
                    conn.execute("UPDATE shops SET paid_until=?", ((date.today() + timedelta(days=30)).isoformat(),))
        conn.commit()
    finally:
        conn.close()
