"""Naalai Kaikari backend: Flask + SQLite.

Order for tomorrow today. The shop buys at the market, enters real prices, and
customers are billed after purchase.
"""
import math
import os
import secrets
import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import List, Optional

from flask import Flask, g, jsonify, request
from .schema import BaseModel, Field, ValidationError

from . import db as dbm
from .security import hash_pin, new_salt, verify_pin

IST = timezone(timedelta(hours=5, minutes=30))
ROAD_FACTOR = 1.3          # straight-line distance x 1.3 approximates road distance
PRICE_RISE_LIMIT = 1.15    # customer may remove an item priced >15% above the estimate
SESSION_DAYS = 90
REQUIRE_APPROVAL = os.environ.get("NK_REQUIRE_APPROVAL", "0") == "1"
ADMIN_KEY = os.environ.get("NK_ADMIN_KEY", "")
STATIC_DIR = os.path.join(dbm.BASE_DIR, "static")


class HTTPException(Exception):
    """Raised anywhere; becomes {"error": code} with the given HTTP status."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


app = Flask(__name__, static_folder=STATIC_DIR, static_url_path="")
app.json.sort_keys = False
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024


# --------------------------------------------------------------------------- plumbing
def get_db():
    if "db" not in g:
        g.db = dbm.connect()
    return g.db


@app.errorhandler(HTTPException)
def on_http_error(e):
    if "db" in g:
        g.db.rollback()
    return jsonify({"error": e.detail}), e.status_code


@app.errorhandler(404)
def on_404(_e):
    return jsonify({"error": "not_found"}), 404


@app.errorhandler(405)
def on_405(_e):
    return jsonify({"error": "not_allowed"}), 405


@app.errorhandler(413)
def on_413(_e):
    return jsonify({"error": "check_fields"}), 413


@app.teardown_request
def close_db(exc):
    conn = g.pop("db", None)
    if conn is not None:
        try:
            if exc is None:
                conn.commit()
            else:
                conn.rollback()
        finally:
            conn.close()


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; style-src 'self'; "
        "script-src 'self'; connect-src 'self'; frame-ancestors 'none'",
    )
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def body_of(model):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise HTTPException(400, "check_fields")
    try:
        return model.from_dict(data)
    except ValidationError:
        raise HTTPException(400, "check_fields")


def qfloat(name, lo, hi):
    v = request.args.get(name)
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except ValueError:
        raise HTTPException(400, "check_fields")
    if not (lo <= f <= hi):
        raise HTTPException(400, "check_fields")
    return f


def init_app() -> None:
    dbm.init_db()
    if os.environ.get("NK_SEED", "1") == "1":
        from . import seed
        seed.seed_if_empty()


init_app()


# --------------------------------------------------------------------------- helpers
def now_ist() -> datetime:
    return datetime.now(IST)


def today_ist() -> date:
    return now_ist().date()


def utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hhmm(s: str) -> dtime:
    h, m = s.split(":")
    return dtime(int(h), int(m))


def sub_required() -> bool:
    return os.environ.get("NK_SUB_REQUIRED", "1") == "1"


def sub_price() -> int:
    return int(os.environ.get("NK_SUB_PRICE", "99"))


def sub_days() -> int:
    return int(os.environ.get("NK_SUB_DAYS", "30"))


def demo_pay() -> bool:
    return os.environ.get("NK_DEMO_PAY", "0") == "1"


def sub_active(shop) -> bool:
    if not sub_required():
        return True
    return bool(shop["paid_until"]) and shop["paid_until"] >= today_ist().isoformat()


def shop_live(shop) -> bool:
    """A shop is shown to customers only when approved AND its subscription is paid."""
    return bool(shop["approved"]) and sub_active(shop)


def notify(db, user_id, kind, order_id=None, text=""):
    db.execute("INSERT INTO notices(user_id, kind, order_id, text, created_at) VALUES (?,?,?,?,?)",
               (user_id, kind, order_id, text, utc_iso()))


def cutoff_dt_for(order_date: date, cutoff_time: str) -> datetime:
    """Orders for `order_date` close on the previous day at the shop's cutoff time."""
    return datetime.combine(order_date - timedelta(days=1), hhmm(cutoff_time), tzinfo=IST)


def ordering_open(shop) -> bool:
    if not shop_live(shop) or not shop["is_open"]:
        return False
    return now_ist() <= cutoff_dt_for(today_ist() + timedelta(days=1), shop["cutoff_time"])


def billing_allowed(shop, d: date) -> bool:
    return d <= today_ist() or now_ist() > cutoff_dt_for(d, shop["cutoff_time"])


def haversine_km(lat1, lng1, lat2, lng2) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def road_km(lat1, lng1, lat2, lng2) -> float:
    return round(haversine_km(lat1, lng1, lat2, lng2) * ROAD_FACTOR, 2)


def calc_delivery_fee(shop, distance_km: float, items_total: float) -> float:
    free_above = shop["free_above"] or 0
    if free_above > 0 and items_total >= free_above:
        return 0.0
    km = math.ceil(distance_km)
    extra = max(0, km - shop["base_km"])
    return round(shop["base_fee"] + extra * shop["per_km_fee"], 2)


def valid_qty(unit: str, q: float) -> bool:
    if unit == "kg":  # 100 g is the smallest amount, then 50 g steps (0.1, 0.15, 0.2 ...)
        return q >= 0.1 - 1e-9 and abs(q * 20 - round(q * 20)) < 1e-6
    return abs(q - round(q)) < 1e-6


def public_user(u) -> dict:
    return {k: u[k] for k in ("id", "name", "phone", "role", "lang", "address", "lat", "lng")}


def parse_date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise HTTPException(400, "check_fields")


# --------------------------------------------------------------------------- auth
_fails: dict = {}


def _check_lock(phone: str) -> None:
    now = time.time()
    recent = [t for t in _fails.get(phone, []) if now - t < 900]
    _fails[phone] = recent
    if len(recent) >= 5:
        raise HTTPException(429, "locked")


def issue_session(db, user_id: int) -> dict:
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions(token, user_id, created_at) VALUES (?,?,?)",
               (token, user_id, utc_iso()))
    user = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return {"token": token, "user": public_user(user)}


def current_user():
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(401, "unauthorized")
    token = auth[7:].strip()
    db = get_db()
    row = db.execute(
        "SELECT u.*, s.created_at AS s_created FROM sessions s"
        " JOIN users u ON u.id = s.user_id WHERE s.token = ?", (token,)
    ).fetchone()
    if not row:
        raise HTTPException(401, "unauthorized")
    created = datetime.fromisoformat(row["s_created"])
    if datetime.now(timezone.utc) - created > timedelta(days=SESSION_DAYS):
        db.execute("DELETE FROM sessions WHERE token=?", (token,))
        db.commit()
        raise HTTPException(401, "unauthorized")
    return row


PHONE_RE = r"^[6-9][0-9]{9}$"
TIME_RE = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"


class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    phone: str = Field(pattern=PHONE_RE)
    pin: str = Field(pattern=r"^[0-9]{4}$")
    role: str = Field(pattern=r"^(customer|shopkeeper)$")
    lang: str = Field(default="en", pattern=r"^(en|ta|hi)$")


class LoginIn(BaseModel):
    phone: str = Field(pattern=PHONE_RE)
    pin: str = Field(pattern=r"^[0-9]{4}$")


class ProfileIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    lang: Optional[str] = Field(default=None, pattern=r"^(en|ta|hi)$")
    address: Optional[str] = Field(default=None, max_length=250)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)


@app.get("/api/meta")
def meta():
    n = now_ist()
    return {
        "now": n.isoformat(),
        "today": n.date().isoformat(),
        "tomorrow": (n.date() + timedelta(days=1)).isoformat(),
        "demo_pay": demo_pay(),
    }


@app.post("/api/register")
def register():
    db = get_db()
    body = body_of(RegisterIn)
    if db.execute("SELECT 1 FROM users WHERE phone=?", (body.phone,)).fetchone():
        raise HTTPException(409, "phone_taken")
    salt = new_salt()
    cur = db.execute(
        "INSERT INTO users(name, phone, pin_hash, salt, role, lang, created_at) VALUES (?,?,?,?,?,?,?)",
        (body.name.strip(), body.phone, hash_pin(body.pin, salt), salt, body.role, body.lang, utc_iso()),
    )
    return issue_session(db, cur.lastrowid)


@app.post("/api/login")
def login():
    db = get_db()
    body = body_of(LoginIn)
    _check_lock(body.phone)
    user = db.execute("SELECT * FROM users WHERE phone=?", (body.phone,)).fetchone()
    if not user or not verify_pin(body.pin, user["salt"], user["pin_hash"]):
        _fails.setdefault(body.phone, []).append(time.time())
        db.commit()
        raise HTTPException(401, "bad_login")
    _fails.pop(body.phone, None)
    return issue_session(db, user["id"])


@app.get("/api/me")
def me():
    return public_user(current_user())


@app.patch("/api/me")
def update_me():
    db = get_db()
    user = current_user()
    body = body_of(ProfileIn)
    data = body.model_dump(exclude_none=True)
    if data:
        sets = ", ".join(f"{k}=?" for k in data)
        db.execute(f"UPDATE users SET {sets} WHERE id=?", (*data.values(), user["id"]))
    row = db.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
    return public_user(row)


# --------------------------------------------------------------------------- shops
SHOP_FIELDS = [
    "name", "owner_name", "phone", "address", "lat", "lng", "open_time", "close_time",
    "cutoff_time", "is_open", "offers_pickup", "offers_delivery", "base_fee", "base_km",
    "per_km_fee", "max_radius_km", "free_above", "min_order", "upi_id",
    "max_orders", "pickup_slots", "slot_cap", "buffer_pct", "answer_hours",
]
SHOP_PUBLIC_KEYS = [
    "id", "name", "owner_name", "phone", "address", "lat", "lng", "open_time", "close_time",
    "cutoff_time", "base_fee", "base_km", "per_km_fee", "max_radius_km", "free_above",
    "min_order", "upi_id", "pickup_slots",
]


class ShopIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    owner_name: str = Field(min_length=1, max_length=60)
    phone: str = Field(pattern=PHONE_RE)
    address: str = Field(min_length=1, max_length=200)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    open_time: str = Field(default="06:00", pattern=TIME_RE)
    close_time: str = Field(default="20:00", pattern=TIME_RE)
    cutoff_time: str = Field(default="21:00", pattern=TIME_RE)
    is_open: bool = True
    offers_pickup: bool = True
    offers_delivery: bool = True
    base_fee: float = Field(default=20, ge=0, le=500)
    base_km: int = Field(default=2, ge=0, le=20)
    per_km_fee: float = Field(default=6, ge=0, le=200)
    max_radius_km: float = Field(default=5, ge=0.5, le=30)
    free_above: float = Field(default=0, ge=0, le=10000)
    min_order: float = Field(default=100, ge=0, le=5000)
    upi_id: str = Field(default="", pattern=r"^$|^[A-Za-z0-9._\-]{2,}@[A-Za-z]{2,}$")
    max_orders: int = Field(default=0, ge=0, le=500)
    pickup_slots: str = Field(default="", pattern=r"^$|^\d{1,2}(,\d{1,2})*$", max_length=80)
    slot_cap: int = Field(default=0, ge=0, le=100)
    buffer_pct: int = Field(default=25, ge=0, le=100)
    answer_hours: int = Field(default=0, ge=0, le=24)


class ItemIn(BaseModel):
    name_en: str = Field(min_length=1, max_length=60)
    name_ta: str = Field(default="", max_length=60)
    name_hi: str = Field(default="", max_length=60)
    unit: str = Field(default="kg", pattern=r"^(kg|bunch|piece)$")
    est_price: float = Field(default=0, ge=0, le=5000)


class ItemPatch(BaseModel):
    name_en: Optional[str] = Field(default=None, min_length=1, max_length=60)
    name_ta: Optional[str] = Field(default=None, max_length=60)
    name_hi: Optional[str] = Field(default=None, max_length=60)
    est_price: Optional[float] = Field(default=None, ge=0, le=5000)
    in_stock: Optional[bool] = None


def orders_on(shop_id: int, d: date, slot: str = None) -> int:
    sql = "SELECT COUNT(*) FROM orders WHERE shop_id=? AND order_date=? AND status != 'cancelled'"
    args = [shop_id, d.isoformat()]
    if slot is not None:
        sql += " AND pickup_slot=?"
        args.append(slot)
    return get_db().execute(sql, args).fetchone()[0]


def spots_left(shop):
    """How many more orders the shop can take for tomorrow (None = no limit)."""
    if not shop["max_orders"]:
        return None
    return max(0, shop["max_orders"] - orders_on(shop["id"], today_ist() + timedelta(days=1)))


def slot_list(shop):
    return [x for x in shop["pickup_slots"].split(",") if x]


def shop_public(row, lat=None, lng=None) -> dict:
    out = {k: row[k] for k in SHOP_PUBLIC_KEYS}
    out["is_open"] = bool(row["is_open"])
    out["offers_pickup"] = bool(row["offers_pickup"])
    out["offers_delivery"] = bool(row["offers_delivery"])
    out["ordering_open"] = ordering_open(row)
    d = None
    if lat is not None and lng is not None:
        d = road_km(lat, lng, row["lat"], row["lng"])
    out["distance_km"] = d
    out["spots_left"] = spots_left(row)
    out["can_deliver"] = bool(row["offers_delivery"] and d is not None and d <= row["max_radius_km"])
    keys = row.keys()
    out["rating_avg"] = round(row["rating_avg"], 1) if "rating_avg" in keys and row["rating_avg"] else 0
    out["rating_count"] = row["rating_count"] if "rating_count" in keys else 0
    return out


def item_dict(r) -> dict:
    d = {k: r[k] for k in ("id", "name_en", "name_ta", "name_hi", "unit", "est_price")}
    d["in_stock"] = bool(r["in_stock"])
    return d


SHOP_LIST_SQL = (
    "SELECT s.*, COALESCE(r.avg, 0) AS rating_avg, COALESCE(r.cnt, 0) AS rating_count"
    " FROM shops s LEFT JOIN (SELECT shop_id, AVG(stars) AS avg, COUNT(*) AS cnt"
    " FROM ratings GROUP BY shop_id) r ON r.shop_id = s.id"
)


@app.get("/api/shops")
def list_shops():
    db = get_db()
    lat, lng = qfloat("lat", -90, 90), qfloat("lng", -180, 180)
    rows = db.execute(SHOP_LIST_SQL + " WHERE s.approved = 1").fetchall()
    shops = [shop_public(r, lat, lng) for r in rows if sub_active(r)]
    shops.sort(key=lambda s: (s["distance_km"] is None, s["distance_km"] or 0, s["name"].lower()))
    return jsonify(shops)


@app.get("/api/shops/<int:shop_id>")
def shop_detail(shop_id: int):
    db = get_db()
    lat, lng = qfloat("lat", -90, 90), qfloat("lng", -180, 180)
    row = db.execute(SHOP_LIST_SQL + " WHERE s.id = ? AND s.approved = 1", (shop_id,)).fetchone()
    if not row or not sub_active(row):
        raise HTTPException(404, "not_found")
    items = db.execute("SELECT * FROM items WHERE shop_id=? AND removed=0 ORDER BY id", (shop_id,)).fetchall()
    tomorrow = today_ist() + timedelta(days=1)
    slots = []
    for h_ in slot_list(row):
        left = None
        if row["slot_cap"]:
            left = max(0, row["slot_cap"] - orders_on(shop_id, tomorrow, h_))
        slots.append({"h": h_, "left": left})
    return {"shop": shop_public(row, lat, lng), "items": [item_dict(i) for i in items], "slots": slots}


def owner_shop():
    user = current_user()
    if user["role"] != "shopkeeper":
        raise HTTPException(403, "not_allowed")
    shop = get_db().execute("SELECT * FROM shops WHERE owner_id=?", (user["id"],)).fetchone()
    if not shop:
        raise HTTPException(404, "no_shop")
    return shop


def shop_owner_dict(row) -> dict:
    d = {k: row[k] for k in ["id", "approved", *SHOP_FIELDS]}
    for k in ("is_open", "offers_pickup", "offers_delivery", "approved"):
        d[k] = bool(d[k])
    d["sub_active"] = sub_active(row)
    d["paid_until"] = row["paid_until"]
    return d


def shop_values(body: ShopIn) -> dict:
    data = body.model_dump()
    data["name"] = data["name"].strip()
    data["owner_name"] = data["owner_name"].strip()
    data["address"] = data["address"].strip()
    for k in ("is_open", "offers_pickup", "offers_delivery"):
        data[k] = 1 if data[k] else 0
    hours = sorted({int(x) for x in data["pickup_slots"].split(",") if x != ""})
    if any(x > 23 for x in hours):
        raise HTTPException(400, "check_fields")
    data["pickup_slots"] = ",".join(f"{x:02d}" for x in hours)
    if not data["offers_pickup"] and not data["offers_delivery"]:
        raise HTTPException(400, "check_fields")
    return data


@app.post("/api/my-shop")
def create_shop():
    db = get_db()
    user = current_user()
    if user["role"] != "shopkeeper":
        raise HTTPException(403, "not_allowed")
    body = body_of(ShopIn)
    if db.execute("SELECT 1 FROM shops WHERE owner_id=?", (user["id"],)).fetchone():
        raise HTTPException(409, "has_shop")
    data = shop_values(body)
    cols = ", ".join(SHOP_FIELDS)
    marks = ", ".join("?" for _ in SHOP_FIELDS)
    cur = db.execute(
        f"INSERT INTO shops(owner_id, approved, created_at, {cols}) VALUES (?, ?, ?, {marks})",
        (user["id"], 0 if REQUIRE_APPROVAL else 1, utc_iso(), *[data[k] for k in SHOP_FIELDS]),
    )
    row = db.execute("SELECT * FROM shops WHERE id=?", (cur.lastrowid,)).fetchone()
    return shop_owner_dict(row)


@app.get("/api/my-shop")
def get_my_shop():
    return shop_owner_dict(owner_shop())


@app.put("/api/my-shop")
def update_my_shop():
    db = get_db()
    shop = owner_shop()
    data = shop_values(body_of(ShopIn))
    sets = ", ".join(f"{k}=?" for k in SHOP_FIELDS)
    db.execute(f"UPDATE shops SET {sets} WHERE id=?", (*[data[k] for k in SHOP_FIELDS], shop["id"]))
    row = db.execute("SELECT * FROM shops WHERE id=?", (shop["id"],)).fetchone()
    return shop_owner_dict(row)


@app.get("/api/my-shop/items")
def my_items():
    db = get_db()
    shop = owner_shop()
    rows = db.execute("SELECT * FROM items WHERE shop_id=? AND removed=0 ORDER BY id", (shop["id"],)).fetchall()
    return jsonify([item_dict(r) for r in rows])


@app.post("/api/my-shop/items")
def add_item():
    db = get_db()
    shop = owner_shop()
    body = body_of(ItemIn)
    count = db.execute("SELECT COUNT(*) FROM items WHERE shop_id=? AND removed=0", (shop["id"],)).fetchone()[0]
    if count >= 200:
        raise HTTPException(400, "check_fields")
    cur = db.execute(
        "INSERT INTO items(shop_id, name_en, name_ta, name_hi, unit, est_price) VALUES (?,?,?,?,?,?)",
        (shop["id"], body.name_en.strip(), body.name_ta.strip(), body.name_hi.strip(), body.unit, body.est_price),
    )
    row = db.execute("SELECT * FROM items WHERE id=?", (cur.lastrowid,)).fetchone()
    return item_dict(row)


@app.patch("/api/my-shop/items/<int:item_id>")
def patch_item(item_id: int):
    db = get_db()
    shop = owner_shop()
    body = body_of(ItemPatch)
    row = db.execute("SELECT * FROM items WHERE id=? AND shop_id=?", (item_id, shop["id"])).fetchone()
    if not row:
        raise HTTPException(404, "not_found")
    data = body.model_dump(exclude_none=True)
    if "in_stock" in data:
        data["in_stock"] = 1 if data["in_stock"] else 0
    if data:
        sets = ", ".join(f"{k}=?" for k in data)
        db.execute(f"UPDATE items SET {sets} WHERE id=?", (*data.values(), item_id))
    row = db.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    return item_dict(row)


@app.delete("/api/my-shop/items/<int:item_id>")
def delete_item(item_id: int):
    db = get_db()
    shop = owner_shop()
    row = db.execute("SELECT id FROM items WHERE id=? AND shop_id=? AND removed=0", (item_id, shop["id"])).fetchone()
    if not row:
        raise HTTPException(404, "not_found")
    # Hidden, not erased, so old orders and bills still show the vegetable's name.
    db.execute("UPDATE items SET removed=1, in_stock=0 WHERE id=?", (item_id,))
    return {"ok": True}


# --------------------------------------------------------------------------- orders
ORDER_SQL = (
    "SELECT o.*, s.name AS shop_name, s.phone AS shop_phone, s.upi_id AS shop_upi,"
    " s.cutoff_time AS shop_cutoff, s.owner_id AS shop_owner_id,"
    " u.name AS customer_name, u.phone AS customer_phone"
    " FROM orders o JOIN shops s ON s.id = o.shop_id JOIN users u ON u.id = o.customer_id"
)


class OrderLine(BaseModel):
    item_id: int
    qty: float = Field(gt=0, le=50)


class OrderIn(BaseModel):
    shop_id: int
    items: List[OrderLine] = Field(min_length=1, max_length=60)
    fulfillment: str = Field(pattern=r"^(pickup|delivery)$")
    address: str = Field(default="", max_length=250)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)
    note: str = Field(default="", max_length=200)
    pickup_slot: str = Field(default="", max_length=2)


def is_flagged(oi) -> bool:
    return bool(
        not oi["unavailable"] and not oi["rejected"]
        and oi["est_price"] and oi["est_price"] > 0
        and oi["price_per_unit"] is not None
        and oi["price_per_unit"] > oi["est_price"] * PRICE_RISE_LIMIT
    )


def compute_items_total(db, order_id: int) -> float:
    total = 0.0
    for oi in db.execute("SELECT * FROM order_items WHERE order_id=?", (order_id,)).fetchall():
        if oi["unavailable"] or oi["rejected"]:
            continue
        total += (oi["qty_final"] or 0) * (oi["price_per_unit"] or 0)
    return round(total, 2)


def refresh_fee_and_status(db, order_id: int) -> float:
    """After billing, adjusting, or removing items: recompute fee; cancel if nothing is left."""
    o = db.execute(
        "SELECT o.*, s.base_fee, s.base_km, s.per_km_fee, s.free_above"
        " FROM orders o JOIN shops s ON s.id=o.shop_id WHERE o.id=?", (order_id,)
    ).fetchone()
    items_total = compute_items_total(db, order_id)
    fee = 0.0
    if o["fulfillment"] == "delivery" and items_total > 0:
        fee = calc_delivery_fee(o, o["distance_km"], items_total)
    db.execute("UPDATE orders SET delivery_fee=? WHERE id=?", (fee, order_id))
    if items_total <= 0:
        db.execute("UPDATE orders SET status='cancelled', delivery_fee=0 WHERE id=?", (order_id,))
    return items_total


def serialize_order(db, o, for_owner: bool = False) -> dict:
    billed = o["billed_at"] is not None
    rows = db.execute(
        "SELECT oi.*, i.name_en, i.name_ta, i.name_hi, i.unit FROM order_items oi"
        " JOIN items i ON i.id = oi.item_id WHERE oi.order_id=? ORDER BY oi.id", (o["id"],)
    ).fetchall()
    items, items_total = [], 0.0
    for r in rows:
        gone = bool(r["unavailable"] or r["rejected"])
        if billed:
            line = 0.0 if gone else (r["qty_final"] or 0) * (r["price_per_unit"] or 0)
        else:
            line = r["qty_ordered"] * r["est_price"]
        items_total += line
        items.append({
            "id": r["id"], "item_id": r["item_id"],
            "name_en": r["name_en"], "name_ta": r["name_ta"], "name_hi": r["name_hi"],
            "unit": r["unit"], "qty_ordered": r["qty_ordered"], "qty_final": r["qty_final"],
            "price_per_unit": r["price_per_unit"], "est_price": r["est_price"],
            "unavailable": bool(r["unavailable"]), "rejected": bool(r["rejected"]),
            "price_flagged": is_flagged(r) if billed else False,
            "line_total": round(line, 2),
        })
    items_total = round(items_total, 2)
    can_cancel = (
        o["status"] == "placed"
        and now_ist() <= cutoff_dt_for(date.fromisoformat(o["order_date"]), o["shop_cutoff"])
    )
    rated = db.execute("SELECT 1 FROM ratings WHERE order_id=?", (o["id"],)).fetchone() is not None
    out = {
        "id": o["id"], "shop_id": o["shop_id"], "shop_name": o["shop_name"],
        "shop_phone": o["shop_phone"], "shop_upi": o["shop_upi"],
        "order_date": o["order_date"], "status": o["status"], "fulfillment": o["fulfillment"],
        "cutoff_time": o["shop_cutoff"], "address": o["address"], "distance_km": o["distance_km"], "note": o["note"],
        "payment_mode": o["payment_mode"], "paid": bool(o["paid"]), "pay_ref": o["pay_ref"],
        "pickup_slot": o["pickup_slot"], "ready": bool(o["ready"]),
        "billed": billed, "created_at": o["created_at"],
        "delivery_fee": o["delivery_fee"], "items_total": items_total,
        "total": round(items_total + o["delivery_fee"], 2),
        "items": items, "can_cancel": can_cancel, "rated": rated,
    }
    if for_owner:
        out["customer_name"] = o["customer_name"]
        out["customer_phone"] = o["customer_phone"]
        out["lat"], out["lng"] = o["lat"], o["lng"]
    return out


def fetch_order(db, order_id: int):
    return db.execute(ORDER_SQL + " WHERE o.id=?", (order_id,)).fetchone()


def customer_order(db, user, order_id: int):
    o = fetch_order(db, order_id)
    if not o or o["customer_id"] != user["id"]:
        raise HTTPException(404, "not_found")
    return o


def shop_order(db, shop, order_id: int):
    o = fetch_order(db, order_id)
    if not o or o["shop_id"] != shop["id"]:
        raise HTTPException(404, "not_found")
    return o


@app.post("/api/orders")
def create_order():
    db = get_db()
    user = current_user()
    if user["role"] != "customer":
        raise HTTPException(403, "not_allowed")
    body = body_of(OrderIn)
    shop = db.execute("SELECT * FROM shops WHERE id=? AND approved=1", (body.shop_id,)).fetchone()
    if not shop or not sub_active(shop):
        raise HTTPException(404, "not_found")
    if not shop["is_open"]:
        raise HTTPException(400, "shop_closed")
    tomorrow = today_ist() + timedelta(days=1)
    if now_ist() > cutoff_dt_for(tomorrow, shop["cutoff_time"]):
        raise HTTPException(400, "cutoff_passed")

    qty_by: dict = {}
    for line in body.items:
        qty_by[line.item_id] = qty_by.get(line.item_id, 0) + line.qty
    marks = ",".join("?" for _ in qty_by)
    rows = db.execute(
        f"SELECT * FROM items WHERE shop_id=? AND in_stock=1 AND removed=0 AND id IN ({marks})",
        (shop["id"], *qty_by.keys()),
    ).fetchall()
    if len(rows) != len(qty_by):
        raise HTTPException(400, "bad_item")
    est_total = 0.0
    for r in rows:
        q = qty_by[r["id"]]
        if q > 50 or not valid_qty(r["unit"], q):
            raise HTTPException(400, "bad_qty")
        est_total += r["est_price"] * q
    est_total = round(est_total, 2)
    if est_total < shop["min_order"]:
        raise HTTPException(400, "min_order")

    if shop["max_orders"] and orders_on(shop["id"], tomorrow) >= shop["max_orders"]:
        raise HTTPException(400, "shop_full")
    slot = ""
    if body.fulfillment == "pickup" and slot_list(shop):
        slot = body.pickup_slot.strip().zfill(2) if body.pickup_slot.strip().isdigit() else ""
        if slot not in slot_list(shop):
            raise HTTPException(400, "bad_slot")
        if shop["slot_cap"] and orders_on(shop["id"], tomorrow, slot) >= shop["slot_cap"]:
            raise HTTPException(400, "slot_full")

    distance, fee, address, lat, lng = 0.0, 0.0, "", None, None
    if body.fulfillment == "delivery":
        if not shop["offers_delivery"]:
            raise HTTPException(400, "no_delivery")
        if body.lat is None or body.lng is None:
            raise HTTPException(400, "no_location")
        if not body.address.strip():
            raise HTTPException(400, "no_address")
        distance = road_km(body.lat, body.lng, shop["lat"], shop["lng"])
        if distance > shop["max_radius_km"]:
            raise HTTPException(400, "out_of_range")
        fee = calc_delivery_fee(shop, distance, est_total)
        address, lat, lng = body.address.strip(), body.lat, body.lng
    elif not shop["offers_pickup"]:
        raise HTTPException(400, "no_pickup")

    cur = db.execute(
        "INSERT INTO orders(shop_id, customer_id, order_date, fulfillment, address, lat, lng,"
        " distance_km, delivery_fee, note, pickup_slot, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (shop["id"], user["id"], tomorrow.isoformat(), body.fulfillment, address, lat, lng,
         distance, fee, body.note.strip(), slot, utc_iso()),
    )
    order_id = cur.lastrowid
    for r in rows:
        db.execute(
            "INSERT INTO order_items(order_id, item_id, qty_ordered, est_price) VALUES (?,?,?,?)",
            (order_id, r["id"], qty_by[r["id"]], r["est_price"]),
        )
    db.execute(
        f"UPDATE requests SET applied=1 WHERE customer_id=? AND shop_id=? AND customer_answer='yes' AND applied=0"
        f" AND item_id IN ({marks})",
        (user["id"], shop["id"], *qty_by.keys()),
    )
    notify(db, shop["owner_id"], "new_order", order_id, user["name"])
    return {"id": order_id, "order_date": tomorrow.isoformat(), "delivery_fee": fee,
            "estimated_total": est_total + fee}


@app.get("/api/orders")
def my_orders():
    db = get_db()
    user = current_user()
    rows = db.execute(ORDER_SQL + " WHERE o.customer_id=? ORDER BY o.id DESC LIMIT 50", (user["id"],)).fetchall()
    return jsonify([serialize_order(db, r) for r in rows])


@app.get("/api/orders/<int:order_id>")
def order_detail(order_id: int):
    db = get_db()
    user = current_user()
    o = fetch_order(db, order_id)
    if not o:
        raise HTTPException(404, "not_found")
    if o["customer_id"] == user["id"]:
        return serialize_order(db, o)
    if o["shop_owner_id"] == user["id"]:
        return serialize_order(db, o, for_owner=True)
    raise HTTPException(404, "not_found")


@app.post("/api/orders/<int:order_id>/cancel")
def cancel_order(order_id: int):
    db = get_db()
    user = current_user()
    o = customer_order(db, user, order_id)
    if o["status"] != "placed":
        raise HTTPException(400, "bad_state")
    if now_ist() > cutoff_dt_for(date.fromisoformat(o["order_date"]), o["shop_cutoff"]):
        raise HTTPException(400, "cancel_closed")
    db.execute("UPDATE orders SET status='cancelled' WHERE id=?", (order_id,))
    return {"ok": True}


class PayIn(BaseModel):
    mode: str = Field(pattern=r"^(cod|upi)$")


@app.post("/api/orders/<int:order_id>/payment")
def set_payment(order_id: int):
    db = get_db()
    user = current_user()
    body = body_of(PayIn)
    o = customer_order(db, user, order_id)
    if o["status"] != "billed" or o["paid"]:
        raise HTTPException(400, "bad_state")
    if body.mode == "upi" and not o["shop_upi"]:
        raise HTTPException(400, "no_upi")
    db.execute("UPDATE orders SET payment_mode=? WHERE id=?", (body.mode, order_id))
    return {"ok": True}


class PayRefIn(BaseModel):
    ref: str = Field(pattern=r"^[0-9]{12}$")


@app.post("/api/orders/<int:order_id>/payref")
def set_pay_ref(order_id: int):
    """Customer paid the shop's UPI ID and types the 12-digit UPI reference; the shop confirms it."""
    db = get_db()
    user = current_user()
    body = body_of(PayRefIn)
    o = customer_order(db, user, order_id)
    if o["status"] != "billed" or o["paid"] or not o["shop_upi"]:
        raise HTTPException(400, "bad_state")
    if db.execute("SELECT 1 FROM orders WHERE shop_id=? AND pay_ref=? AND id!=?",
                  (o["shop_id"], body.ref, order_id)).fetchone():
        raise HTTPException(409, "ref_used")
    db.execute("UPDATE orders SET payment_mode='upi', pay_ref=? WHERE id=?", (body.ref, order_id))
    if demo_pay():
        db.execute("UPDATE orders SET paid=1 WHERE id=?", (order_id,))
        notify(db, user["id"], "paid", order_id)
    else:
        notify(db, o["shop_owner_id"], "pay_ref", order_id, user["name"])
    return {"ok": True}


class RejectIn(BaseModel):
    order_item_ids: List[int] = Field(min_length=1, max_length=60)


@app.post("/api/orders/<int:order_id>/reject")
def reject_items(order_id: int):
    """Customer removes items whose final price is more than 15% above the estimate."""
    db = get_db()
    user = current_user()
    body = body_of(RejectIn)
    o = customer_order(db, user, order_id)
    if o["status"] != "billed" or o["paid"]:
        raise HTTPException(400, "bad_state")
    for oid in set(body.order_item_ids):
        oi = db.execute("SELECT * FROM order_items WHERE id=? AND order_id=?", (oid, order_id)).fetchone()
        if not oi or not is_flagged(oi):
            raise HTTPException(400, "not_allowed")
        db.execute("UPDATE order_items SET rejected=1 WHERE id=?", (oid,))
    refresh_fee_and_status(db, order_id)
    return {"ok": True}


class RateIn(BaseModel):
    stars: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=200)


@app.post("/api/orders/<int:order_id>/rate")
def rate_order(order_id: int):
    db = get_db()
    user = current_user()
    body = body_of(RateIn)
    o = customer_order(db, user, order_id)
    if o["status"] != "completed":
        raise HTTPException(400, "bad_state")
    if db.execute("SELECT 1 FROM ratings WHERE order_id=?", (order_id,)).fetchone():
        raise HTTPException(409, "already_rated")
    db.execute(
        "INSERT INTO ratings(order_id, shop_id, customer_id, stars, comment, created_at) VALUES (?,?,?,?,?,?)",
        (order_id, o["shop_id"], user["id"], body.stars, body.comment.strip(), utc_iso()),
    )
    return {"ok": True}


# --------------------------------------------------------------------------- shopkeeper: buying list, billing
LEARN_DAYS, LEARN_MIN_DAYS = 28, 3


def learned_extra(db, shop_id: int, before: date) -> dict:
    """item_id -> (percent, days_used): how much more than the pre-orders this shop really sold.

    From the shopkeeper's own notes (bought, left over): walk-in sales = bought - leftover - pre-orders.
    Needs at least LEARN_MIN_DAYS days of notes for that vegetable, otherwise the shop default is used."""
    since = (before - timedelta(days=LEARN_DAYS)).isoformat()
    stock = db.execute(
        "SELECT item_id, day, bought, leftover FROM stock_log"
        " WHERE shop_id=? AND day>=? AND day<? AND bought IS NOT NULL AND leftover IS NOT NULL",
        (shop_id, since, before.isoformat()),
    ).fetchall()
    pre = {}
    for r in db.execute(
        "SELECT oi.item_id, o.order_date AS day, SUM(COALESCE(oi.qty_final, oi.qty_ordered)) AS q"
        " FROM order_items oi JOIN orders o ON o.id=oi.order_id"
        " WHERE o.shop_id=? AND o.order_date>=? AND o.order_date<? AND o.status != 'cancelled'"
        " AND oi.unavailable=0 AND oi.rejected=0 GROUP BY oi.item_id, o.order_date",
        (shop_id, since, before.isoformat()),
    ).fetchall():
        pre[(r["item_id"], r["day"])] = r["q"]
    ratios = {}
    for r in stock:
        p = pre.get((r["item_id"], r["day"]), 0)
        if p > 0:
            ratios.setdefault(r["item_id"], []).append(min(1.5, max(0.0, (r["bought"] - r["leftover"] - p) / p)))
    out = {}
    for item_id, rs in ratios.items():
        if len(rs) >= LEARN_MIN_DAYS:
            out[item_id] = (min(100, int(round(sum(rs) / len(rs) * 100 / 5.0)) * 5), len(rs))
    return out


@app.get("/api/my-shop/summary")
def summary():
    db = get_db()
    shop = owner_shop()
    d = parse_date(request.args.get("date", ""))
    counts = {"placed": 0, "billed": 0, "completed": 0, "cancelled": 0}
    for r in db.execute(
        "SELECT status, COUNT(*) AS n FROM orders WHERE shop_id=? AND order_date=? GROUP BY status",
        (shop["id"], d.isoformat()),
    ).fetchall():
        counts[r["status"]] = r["n"]
    rows = db.execute(
        "SELECT oi.item_id, i.name_en, i.name_ta, i.name_hi, i.unit, i.est_price,"
        " SUM(oi.qty_ordered) AS qty, COUNT(DISTINCT oi.order_id) AS orders,"
        " MAX(oi.price_per_unit) AS price, MAX(oi.unavailable) AS unavailable"
        " FROM order_items oi JOIN orders o ON o.id = oi.order_id JOIN items i ON i.id = oi.item_id"
        " WHERE o.shop_id=? AND o.order_date=? AND o.status != 'cancelled'"
        " GROUP BY oi.item_id ORDER BY i.name_en",
        (shop["id"], d.isoformat()),
    ).fetchall()
    learned = learned_extra(db, shop["id"], d)
    items = [{
        "item_id": r["item_id"], "name_en": r["name_en"], "name_ta": r["name_ta"],
        "name_hi": r["name_hi"], "unit": r["unit"], "qty": round(r["qty"], 2),
        "orders": r["orders"],
        "suggest_pct": learned[r["item_id"]][0] if r["item_id"] in learned else shop["buffer_pct"],
        "learned_days": learned[r["item_id"]][1] if r["item_id"] in learned else 0,
        "price": r["price"] if r["price"] is not None else r["est_price"],
        "unavailable": bool(r["unavailable"]),
    } for r in rows]
    cutoff_at = cutoff_dt_for(d, shop["cutoff_time"])
    return {
        "date": d.isoformat(), "counts": counts, "items": items,
        "cutoff_time": shop["cutoff_time"], "buffer_pct": shop["buffer_pct"],
        "ordering_closed": billing_allowed(shop, d),
        "can_bill": billing_allowed(shop, d) and counts["placed"] > 0,
        "cutoff_passed": billing_allowed(shop, d),
        "cutoff_at": cutoff_at.isoformat(),
    }


class PriceEntry(BaseModel):
    item_id: int
    price: float = Field(ge=0, le=5000)
    unavailable: bool = False


class BillIn(BaseModel):
    date: str
    prices: List[PriceEntry] = Field(min_length=1, max_length=300)


@app.post("/api/my-shop/bill")
def send_bills():
    db = get_db()
    shop = owner_shop()
    body = body_of(BillIn)
    if not shop["approved"]:
        raise HTTPException(403, "shop_pending")
    d = parse_date(body.date)
    if not billing_allowed(shop, d):
        raise HTTPException(400, "bill_too_early")
    orders = db.execute(
        "SELECT * FROM orders WHERE shop_id=? AND order_date=? AND status='placed'",
        (shop["id"], d.isoformat()),
    ).fetchall()
    if not orders:
        raise HTTPException(400, "no_orders")
    price_map = {p.item_id: p for p in body.prices}

    # Check every item has a price before changing anything.
    all_items = {}
    for o in orders:
        all_items[o["id"]] = db.execute("SELECT * FROM order_items WHERE order_id=?", (o["id"],)).fetchall()
        for oi in all_items[o["id"]]:
            p = price_map.get(oi["item_id"])
            if p is None or (not p.unavailable and p.price <= 0):
                raise HTTPException(400, "price_missing")

    ts = utc_iso()
    for o in orders:
        for oi in all_items[o["id"]]:
            p = price_map[oi["item_id"]]
            db.execute(
                "UPDATE order_items SET unavailable=?, qty_final=?, price_per_unit=? WHERE id=?",
                (1 if p.unavailable else 0, 0 if p.unavailable else oi["qty_ordered"], p.price, oi["id"]),
            )
        db.execute("UPDATE orders SET status='billed', billed_at=? WHERE id=?", (ts, o["id"]))
        refresh_fee_and_status(db, o["id"])
        n_un = sum(1 for oi in all_items[o["id"]] if price_map[oi["item_id"]].unavailable)
        notify(db, o["customer_id"], "billed", o["id"], str(n_un))
    for p in body.prices:
        if not p.unavailable and p.price > 0:
            db.execute("UPDATE items SET est_price=? WHERE id=? AND shop_id=?", (p.price, p.item_id, shop["id"]))
    return {"billed": len(orders)}


@app.get("/api/my-shop/orders")
def shop_orders():
    db = get_db()
    shop = owner_shop()
    d = parse_date(request.args.get("date", ""))
    rows = db.execute(
        ORDER_SQL + " WHERE o.shop_id=? AND o.order_date=?"
        " ORDER BY CASE o.fulfillment WHEN 'delivery' THEN 0 ELSE 1 END, o.pickup_slot, o.distance_km, o.id",
        (shop["id"], d.isoformat()),
    ).fetchall()
    return jsonify([serialize_order(db, r, for_owner=True) for r in rows])


class AdjustLine(BaseModel):
    order_item_id: int
    qty_final: float = Field(ge=0, le=200)
    price_per_unit: Optional[float] = Field(default=None, ge=0, le=5000)


class AdjustIn(BaseModel):
    items: List[AdjustLine] = Field(min_length=1, max_length=60)


@app.post("/api/my-shop/orders/<int:order_id>/adjust")
def adjust_order(order_id: int):
    """Bill on the weight actually delivered."""
    db = get_db()
    shop = owner_shop()
    body = body_of(AdjustIn)
    o = shop_order(db, shop, order_id)
    if o["status"] != "billed" or o["paid"]:
        raise HTTPException(400, "bad_state")
    for line in body.items:
        oi = db.execute(
            "SELECT * FROM order_items WHERE id=? AND order_id=?", (line.order_item_id, order_id)
        ).fetchone()
        if not oi:
            raise HTTPException(404, "not_found")
        price = line.price_per_unit if line.price_per_unit is not None else oi["price_per_unit"]
        db.execute("UPDATE order_items SET qty_final=?, price_per_unit=? WHERE id=?",
                   (line.qty_final, price, oi["id"]))
    refresh_fee_and_status(db, order_id)
    return serialize_order(db, fetch_order(db, order_id), for_owner=True)


class MarkIn(BaseModel):
    paid: Optional[bool] = None
    completed: Optional[bool] = None


@app.post("/api/my-shop/orders/<int:order_id>/mark")
def mark_order(order_id: int):
    db = get_db()
    shop = owner_shop()
    body = body_of(MarkIn)
    o = shop_order(db, shop, order_id)
    if o["status"] not in ("billed", "completed"):
        raise HTTPException(400, "bad_state")
    if body.paid is not None:
        db.execute("UPDATE orders SET paid=? WHERE id=?", (1 if body.paid else 0, order_id))
        if body.paid and not o["paid"]:
            notify(db, o["customer_id"], "paid", order_id)
    if body.completed and o["status"] == "billed":
        db.execute("UPDATE orders SET status='completed', completed_at=? WHERE id=?", (utc_iso(), order_id))
    return serialize_order(db, fetch_order(db, order_id), for_owner=True)


class StockRow(BaseModel):
    item_id: int
    bought: Optional[float] = Field(default=None, ge=0, le=5000)
    leftover: Optional[float] = Field(default=None, ge=0, le=5000)


class StockIn(BaseModel):
    date: str
    rows: List[StockRow] = Field(min_length=1, max_length=200)


@app.get("/api/my-shop/stock")
def get_stock():
    db = get_db()
    shop = owner_shop()
    d = parse_date(request.args.get("date", ""))
    rows = db.execute("SELECT item_id, bought, leftover FROM stock_log WHERE shop_id=? AND day=?", (shop["id"], d.isoformat())).fetchall()
    return jsonify([{"item_id": r["item_id"], "bought": r["bought"], "leftover": r["leftover"]} for r in rows])


@app.post("/api/my-shop/stock")
def save_stock():
    """Optional end-of-day notes: what was bought and what is left. Used to learn the extra to buy."""
    db = get_db()
    shop = owner_shop()
    body = body_of(StockIn)
    d = parse_date(body.date)
    if d > today_ist():
        raise HTTPException(400, "check_fields")
    mine = {r["id"] for r in db.execute("SELECT id FROM items WHERE shop_id=?", (shop["id"],)).fetchall()}
    for row in body.rows:
        if row.item_id not in mine:
            raise HTTPException(404, "not_found")
    for row in body.rows:
        if row.bought is None and row.leftover is None:
            db.execute("DELETE FROM stock_log WHERE shop_id=? AND item_id=? AND day=?", (shop["id"], row.item_id, d.isoformat()))
            continue
        db.execute(
            "INSERT INTO stock_log(shop_id, item_id, day, bought, leftover) VALUES (?,?,?,?,?)"
            " ON CONFLICT(shop_id, item_id, day) DO UPDATE SET bought=excluded.bought, leftover=excluded.leftover",
            (shop["id"], row.item_id, d.isoformat(), row.bought, row.leftover),
        )
    return {"ok": True}


class ReadyIn(BaseModel):
    ready: bool


@app.post("/api/my-shop/orders/<int:order_id>/ready")
def mark_ready(order_id: int):
    db = get_db()
    shop = owner_shop()
    body = body_of(ReadyIn)
    o = shop_order(db, shop, order_id)
    if o["status"] != "billed":
        raise HTTPException(400, "bad_state")
    db.execute("UPDATE orders SET ready=? WHERE id=?", (1 if body.ready else 0, order_id))
    if body.ready and not o["ready"]:
        notify(db, o["customer_id"], "ready", order_id)
    return serialize_order(db, fetch_order(db, order_id), for_owner=True)


# --------------------------------------------------------------------------- vegetable requests
class RequestIn(BaseModel):
    shop_id: int
    name: str = Field(min_length=1, max_length=60)
    qty: float = Field(default=1, gt=0, le=50)
    unit: str = Field(default="kg", pattern=r"^(kg|bunch|piece)$")


class AcceptIn(BaseModel):
    price: float = Field(gt=0, le=5000)
    name_en: str = Field(default="", max_length=60)
    name_ta: str = Field(default="", max_length=60)
    name_hi: str = Field(default="", max_length=60)


def request_state(r) -> str:
    """waiting (shopkeeper has not answered) | rejected | quoted (price sent, customer must answer)
    | yes | no | expired"""
    if r["status"] == "pending":
        return "waiting"
    if r["status"] == "declined":
        return "rejected"
    if r["customer_answer"] in ("yes", "no"):
        return r["customer_answer"]
    if r["answer_by"] and now_ist() > datetime.fromisoformat(r["answer_by"]):
        return "expired"
    return "quoted"


def request_dict(r) -> dict:
    keys = r.keys()
    d = {k: r[k] for k in ("id", "shop_id", "name", "qty", "unit", "status", "price", "item_id", "created_at", "applied", "answer_by")}
    d["applied"] = bool(r["applied"])
    d["state"] = request_state(r)
    for k in ("shop_name", "customer_name"):
        if k in keys:
            d[k] = r[k]
    return d


@app.post("/api/requests")
def create_request():
    db = get_db()
    user = current_user()
    if user["role"] != "customer":
        raise HTTPException(403, "not_allowed")
    body = body_of(RequestIn)
    shop = db.execute("SELECT * FROM shops WHERE id=? AND approved=1", (body.shop_id,)).fetchone()
    if not shop or not sub_active(shop):
        raise HTTPException(404, "not_found")
    if now_ist() > cutoff_dt_for(today_ist() + timedelta(days=1), shop["cutoff_time"]):
        raise HTTPException(400, "cutoff_passed")
    pending = db.execute(
        "SELECT COUNT(*) FROM requests WHERE shop_id=? AND customer_id=? AND status='pending'",
        (shop["id"], user["id"]),
    ).fetchone()[0]
    if pending >= 5:
        raise HTTPException(400, "req_limit")
    if not valid_qty(body.unit, body.qty):
        raise HTTPException(400, "bad_qty")
    cur = db.execute(
        "INSERT INTO requests(shop_id, customer_id, name, qty, unit, created_at) VALUES (?,?,?,?,?,?)",
        (shop["id"], user["id"], body.name.strip(), body.qty, body.unit, utc_iso()),
    )
    return request_dict(db.execute("SELECT * FROM requests WHERE id=?", (cur.lastrowid,)).fetchone())


@app.get("/api/requests")
def my_requests():
    db = get_db()
    user = current_user()
    sid = request.args.get("shop_id", type=int)
    sql = "SELECT r.*, s.name AS shop_name FROM requests r JOIN shops s ON s.id=r.shop_id WHERE r.customer_id=?"
    args = [user["id"]]
    if sid:
        sql += " AND r.shop_id=?"
        args.append(sid)
    rows = db.execute(sql + " ORDER BY r.id DESC LIMIT 20", args).fetchall()
    return jsonify([request_dict(r) for r in rows])


@app.get("/api/requests/updates")
def request_updates():
    """Answers from shops the customer has not looked at yet: a price to say yes/no to, or a 'cannot get it'."""
    db = get_db()
    user = current_user()
    rows = db.execute(
        "SELECT r.*, s.name AS shop_name FROM requests r JOIN shops s ON s.id=r.shop_id"
        " WHERE r.customer_id=? AND r.seen=0 AND r.status IN ('accepted','declined') ORDER BY r.id",
        (user["id"],),
    ).fetchall()
    return jsonify([d for d in (request_dict(r) for r in rows) if d["state"] in ("quoted", "rejected")])


def own_customer_request(db, user, request_id: int):
    r = db.execute("SELECT * FROM requests WHERE id=? AND customer_id=?", (request_id, user["id"])).fetchone()
    if not r:
        raise HTTPException(404, "not_found")
    return r


@app.post("/api/requests/<int:request_id>/seen")
def request_seen(request_id: int):
    db = get_db()
    user = current_user()
    own_customer_request(db, user, request_id)
    db.execute("UPDATE requests SET seen=1 WHERE id=?", (request_id,))
    return {"ok": True}


class AnswerIn(BaseModel):
    answer: str = Field(pattern=r"^(yes|no)$")


@app.post("/api/requests/<int:request_id>/answer")
def answer_request(request_id: int):
    """The customer says yes or no to the price the shop quoted."""
    db = get_db()
    user = current_user()
    if user["role"] != "customer":
        raise HTTPException(403, "not_allowed")
    r = own_customer_request(db, user, request_id)
    body = body_of(AnswerIn)
    st = request_state(r)
    if st == "expired":
        raise HTTPException(400, "req_expired")
    if st != "quoted":
        raise HTTPException(400, "bad_state")
    if body.answer == "no":
        db.execute("UPDATE requests SET customer_answer='no', seen=1 WHERE id=?", (request_id,))
        return {"ok": True, "applied": False, "shop_id": r["shop_id"]}

    shop = db.execute("SELECT * FROM shops WHERE id=?", (r["shop_id"],)).fetchone()
    tomorrow = today_ist() + timedelta(days=1)
    if now_ist() > cutoff_dt_for(tomorrow, shop["cutoff_time"]):
        raise HTTPException(400, "req_expired")
    item = db.execute("SELECT * FROM items WHERE id=? AND shop_id=? AND in_stock=1 AND removed=0", (r["item_id"], shop["id"])).fetchone()
    if not item:
        raise HTTPException(400, "bad_item")
    order = db.execute(
        "SELECT id FROM orders WHERE customer_id=? AND shop_id=? AND order_date=? AND status='placed'",
        (user["id"], shop["id"], tomorrow.isoformat()),
    ).fetchone()
    applied = 0
    if order:  # already has an open order for tomorrow: add the vegetable to it
        line = db.execute("SELECT id, qty_ordered FROM order_items WHERE order_id=? AND item_id=?", (order["id"], item["id"])).fetchone()
        q = r["qty"] + (line["qty_ordered"] if line else 0)
        if q > 50 or not valid_qty(item["unit"], q):
            raise HTTPException(400, "bad_qty")
        if line:
            db.execute("UPDATE order_items SET qty_ordered=? WHERE id=?", (q, line["id"]))
        else:
            db.execute("INSERT INTO order_items(order_id, item_id, qty_ordered, est_price) VALUES (?,?,?,?)",
                       (order["id"], item["id"], r["qty"], item["est_price"]))
        applied = 1
    db.execute("UPDATE requests SET customer_answer='yes', applied=?, seen=1 WHERE id=?", (applied, request_id))
    return {"ok": True, "applied": bool(applied), "shop_id": shop["id"], "order_id": order["id"] if order else None}


@app.get("/api/my-shop/requests")
def shop_requests():
    db = get_db()
    shop = owner_shop()
    since = (datetime.now(timezone.utc) - timedelta(hours=36)).isoformat()
    rows = db.execute(
        "SELECT r.*, u.name AS customer_name FROM requests r JOIN users u ON u.id=r.customer_id"
        " WHERE r.shop_id=? AND r.status='pending' AND r.created_at>=? ORDER BY r.id", (shop["id"], since)
    ).fetchall()
    return jsonify([request_dict(r) for r in rows])


def own_request(db, shop, request_id: int):
    r = db.execute("SELECT * FROM requests WHERE id=? AND shop_id=? AND status='pending'", (request_id, shop["id"])).fetchone()
    if not r:
        raise HTTPException(404, "not_found")
    return r


@app.post("/api/my-shop/requests/<int:request_id>/accept")
def accept_request(request_id: int):
    """Yes: the vegetable joins the shop's list at this price (for every customer) and the
    requesting customer is asked whether they want it at that price."""
    db = get_db()
    shop = owner_shop()
    r = own_request(db, shop, request_id)
    body = body_of(AcceptIn)
    cutoff = cutoff_dt_for(today_ist() + timedelta(days=1), shop["cutoff_time"])
    if now_ist() > cutoff:
        raise HTTPException(400, "cutoff_passed")
    deadline = cutoff
    if shop["answer_hours"]:
        deadline = min(cutoff, now_ist() + timedelta(hours=shop["answer_hours"]))
    name_en = (body.name_en or r["name"]).strip()
    item = db.execute(
        "SELECT id FROM items WHERE shop_id=? AND removed=0 AND lower(name_en)=lower(?)", (shop["id"], name_en)
    ).fetchone()
    if item:
        db.execute("UPDATE items SET in_stock=1, est_price=? WHERE id=?", (body.price, item["id"]))
        item_id = item["id"]
    else:
        count = db.execute("SELECT COUNT(*) FROM items WHERE shop_id=? AND removed=0", (shop["id"],)).fetchone()[0]
        if count >= 200:
            raise HTTPException(400, "check_fields")
        item_id = db.execute(
            "INSERT INTO items(shop_id, name_en, name_ta, name_hi, unit, est_price) VALUES (?,?,?,?,?,?)",
            (shop["id"], name_en, body.name_ta.strip(), body.name_hi.strip(), r["unit"], body.price),
        ).lastrowid
    db.execute(
        "UPDATE requests SET status='accepted', price=?, item_id=?, answer_by=?, seen=0 WHERE id=?",
        (body.price, item_id, deadline.isoformat(), request_id),
    )
    return {"ok": True, "item_id": item_id, "answer_by": deadline.isoformat()}


@app.post("/api/my-shop/requests/<int:request_id>/decline")
def decline_request(request_id: int):
    db = get_db()
    shop = owner_shop()
    own_request(db, shop, request_id)
    db.execute("UPDATE requests SET status='declined', seen=0 WHERE id=?", (request_id,))
    return {"ok": True}


# --------------------------------------------------------------------------- subscription
class SubIn(BaseModel):
    ref: str = Field(pattern=r"^[0-9]{12}$")


def sub_info(db, shop) -> dict:
    rows = db.execute("SELECT id, ref, amount, status, created_at FROM subscriptions"
                      " WHERE shop_id=? ORDER BY id DESC LIMIT 5", (shop["id"],)).fetchall()
    return {
        "required": sub_required(), "price": sub_price(), "days": sub_days(),
        "active": sub_active(shop), "paid_until": shop["paid_until"],
        "platform_upi": os.environ.get("NK_PLATFORM_UPI", ""),
        "pending": any(r["status"] == "pending" for r in rows),
        "history": [dict(r) for r in rows],
    }


@app.get("/api/my-shop/subscription")
def get_subscription():
    return sub_info(get_db(), owner_shop())


@app.post("/api/my-shop/subscription")
def pay_subscription():
    """Shopkeeper paid the platform's UPI ID and sends the 12-digit reference for the admin to approve."""
    db = get_db()
    shop = owner_shop()
    body = body_of(SubIn)
    if db.execute("SELECT 1 FROM subscriptions WHERE shop_id=? AND status='pending'", (shop["id"],)).fetchone():
        raise HTTPException(400, "sub_pending")
    if db.execute("SELECT 1 FROM subscriptions WHERE ref=?", (body.ref,)).fetchone():
        raise HTTPException(409, "ref_used")
    cur = db.execute("INSERT INTO subscriptions(shop_id, ref, amount, created_at) VALUES (?,?,?,?)",
                     (shop["id"], body.ref, sub_price(), utc_iso()))
    if demo_pay():
        decide_sub(cur.lastrowid, True)
        shop = db.execute("SELECT * FROM shops WHERE id=?", (shop["id"],)).fetchone()
    return sub_info(db, shop)


# --------------------------------------------------------------------------- notices
@app.get("/api/notices")
def list_notices():
    db = get_db()
    user = current_user()
    rows = db.execute(
        "SELECT n.id, n.kind, n.order_id, n.text, n.created_at, o.fulfillment, s.name AS shop_name"
        " FROM notices n LEFT JOIN orders o ON o.id=n.order_id LEFT JOIN shops s ON s.id=o.shop_id"
        " WHERE n.user_id=? AND n.seen=0 ORDER BY n.id DESC LIMIT 30", (user["id"],)).fetchall()
    return jsonify([dict(r) for r in rows])


@app.post("/api/notices/seen")
def notices_seen():
    db = get_db()
    user = current_user()
    db.execute("UPDATE notices SET seen=1 WHERE user_id=?", (user["id"],))
    return {"ok": True}


# --------------------------------------------------------------------------- admin (optional)
def admin_only():
    if not ADMIN_KEY:
        raise HTTPException(404, "not_found")
    key = request.headers.get("X-Admin-Key", "")
    if not key or not secrets.compare_digest(key, ADMIN_KEY):
        raise HTTPException(403, "not_allowed")


@app.get("/api/admin/shops/pending")
def pending_shops():
    admin_only()
    rows = get_db().execute("SELECT id, name, owner_name, phone, address FROM shops WHERE approved=0").fetchall()
    return jsonify([dict(r) for r in rows])


@app.post("/api/admin/shops/<int:shop_id>/approve")
def approve_shop(shop_id: int):
    admin_only()
    cur = get_db().execute("UPDATE shops SET approved=1 WHERE id=?", (shop_id,))
    if cur.rowcount == 0:
        raise HTTPException(404, "not_found")
    return {"ok": True}


@app.get("/api/admin/subscriptions")
def admin_subscriptions():
    admin_only()
    rows = get_db().execute(
        "SELECT sub.id, sub.ref, sub.amount, sub.created_at, s.name AS shop_name, s.phone, s.paid_until"
        " FROM subscriptions sub JOIN shops s ON s.id=sub.shop_id WHERE sub.status='pending' ORDER BY sub.id"
    ).fetchall()
    return jsonify([dict(r) for r in rows])


def decide_sub(sub_id: int, approve: bool):
    db = get_db()
    sub = db.execute("SELECT * FROM subscriptions WHERE id=? AND status='pending'", (sub_id,)).fetchone()
    if not sub:
        raise HTTPException(404, "not_found")
    shop = db.execute("SELECT * FROM shops WHERE id=?", (sub["shop_id"],)).fetchone()
    db.execute("UPDATE subscriptions SET status=?, decided_at=? WHERE id=?",
               ("approved" if approve else "rejected", utc_iso(), sub_id))
    if approve:
        start = max(today_ist(), date.fromisoformat(shop["paid_until"]) if shop["paid_until"] else today_ist())
        until = (start + timedelta(days=sub_days())).isoformat()
        db.execute("UPDATE shops SET paid_until=? WHERE id=?", (until, shop["id"]))
    notify(db, shop["owner_id"], "sub_ok" if approve else "sub_no")
    return {"ok": True}


@app.post("/api/admin/subscriptions/<int:sub_id>/approve")
def admin_sub_approve(sub_id: int):
    admin_only()
    return decide_sub(sub_id, True)


@app.post("/api/admin/subscriptions/<int:sub_id>/reject")
def admin_sub_reject(sub_id: int):
    admin_only()
    return decide_sub(sub_id, False)


@app.get("/api/healthz")
def healthz():
    return {"ok": True}


@app.get("/admin")
def admin_page():
    return app.send_static_file("admin.html")


@app.get("/")
def index():
    return app.send_static_file("index.html")
