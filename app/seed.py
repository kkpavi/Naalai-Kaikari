"""Demo data so the whole flow can be tried straight away.

Demo logins (PIN for all: 1234)
  Customer      9000000010
  Shopkeepers   9000000001, 9000000002, 9000000003

Seeding only runs when the database has no users. Set NK_SEED=0 in production.
"""
import sys
from datetime import datetime, timezone

from . import db as dbm
from .security import hash_pin, new_salt

# (name_en, name_ta, name_hi, unit, base_price)
CATALOG = [
    ("Potato", "உருளைக்கிழங்கு", "आलू", "kg", 35),
    ("Tomato", "தக்காளி", "टमाटर", "kg", 30),
    ("Onion", "வெங்காயம்", "प्याज", "kg", 40),
    ("Carrot", "கேரட்", "गाजर", "kg", 60),
    ("Brinjal", "கத்திரிக்காய்", "बैंगन", "kg", 45),
    ("Ladies finger", "வெண்டைக்காய்", "भिंडी", "kg", 50),
    ("Beans", "பீன்ஸ்", "बीन्स", "kg", 70),
    ("Cabbage", "முட்டைகோஸ்", "पत्ता गोभी", "kg", 30),
    ("Drumstick", "முருங்கைக்காய்", "सहजन", "kg", 80),
    ("Beetroot", "பீட்ரூட்", "चुकंदर", "kg", 50),
    ("Green chilli", "பச்சை மிளகாய்", "हरी मिर्च", "kg", 80),
    ("Ginger", "இஞ்சி", "अदरक", "kg", 120),
    ("Pumpkin", "பூசணிக்காய்", "कद्दू", "kg", 30),
    ("Coriander leaves", "கொத்தமல்லி", "धनिया पत्ती", "bunch", 10),
    ("Curry leaves", "கறிவேப்பிலை", "करी पत्ता", "bunch", 10),
    ("Raw banana", "வாழைக்காய்", "कच्चा केला", "piece", 12),
    ("Cauliflower", "காலிஃபிளவர்", "फूलगोभी", "piece", 40),
]

SHOPS = [
    {
        "phone": "9000000001", "owner": "Murugan",
        "name": "Murugan Vegetables", "address": "South Usman Road, T Nagar, Chennai",
        "lat": 13.0418, "lng": 80.2341, "factor": 1.00,
        "base_fee": 20, "base_km": 2, "per_km_fee": 6, "max_radius_km": 5,
        "free_above": 500, "min_order": 100, "upi_id": "demo.murugan@examplebank",
        "offers_pickup": 1, "offers_delivery": 1,
    },
    {
        "phone": "9000000002", "owner": "Lakshmi",
        "name": "Lakshmi Fresh Veg", "address": "Kodambakkam High Road, Chennai",
        "lat": 13.0521, "lng": 80.2255, "factor": 1.05,
        "base_fee": 15, "base_km": 1, "per_km_fee": 8, "max_radius_km": 4,
        "free_above": 0, "min_order": 80, "upi_id": "",
        "offers_pickup": 1, "offers_delivery": 1,
    },
    {
        "phone": "9000000003", "owner": "Selvam",
        "name": "Selvam Kaikari Kadai", "address": "Adyar Main Road, Chennai",
        "lat": 13.0067, "lng": 80.2570, "factor": 0.95,
        "base_fee": 0, "base_km": 0, "per_km_fee": 0, "max_radius_km": 1,
        "free_above": 0, "min_order": 60, "upi_id": "demo.selvam@examplebank",
        "offers_pickup": 1, "offers_delivery": 0,
    },
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _add_user(conn, name, phone, role, address="", lat=None, lng=None):
    salt = new_salt()
    cur = conn.execute(
        "INSERT INTO users(name, phone, pin_hash, salt, role, lang, address, lat, lng, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (name, phone, hash_pin("1234", salt), salt, role, "en", address, lat, lng, _now()),
    )
    return cur.lastrowid


def seed(conn) -> None:
    for s in SHOPS:
        uid = _add_user(conn, s["owner"], s["phone"], "shopkeeper")
        cur = conn.execute(
            "INSERT INTO shops(owner_id, name, owner_name, phone, address, lat, lng,"
            " offers_pickup, offers_delivery, base_fee, base_km, per_km_fee, max_radius_km,"
            " free_above, min_order, upi_id, approved, paid_until, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,'2999-12-31',?)",
            (uid, s["name"], s["owner"], s["phone"], s["address"], s["lat"], s["lng"],
             s["offers_pickup"], s["offers_delivery"], s["base_fee"], s["base_km"],
             s["per_km_fee"], s["max_radius_km"], s["free_above"], s["min_order"],
             s["upi_id"], _now()),
        )
        shop_id = cur.lastrowid
        for en, ta, hi, unit, price in CATALOG:
            conn.execute(
                "INSERT INTO items(shop_id, name_en, name_ta, name_hi, unit, est_price)"
                " VALUES (?,?,?,?,?,?)",
                (shop_id, en, ta, hi, unit, round(price * s["factor"])),
            )
    _add_user(conn, "Demo Customer", "9000000010", "customer",
              "12, Demo Street, T Nagar, Chennai", 13.0430, 80.2330)
    conn.commit()


def seed_if_empty() -> bool:
    conn = dbm.connect()
    try:
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            seed(conn)
            return True
        return False
    finally:
        conn.close()


if __name__ == "__main__":
    dbm.init_db()
    print("Seeded demo data." if seed_if_empty() else "Database already has users; nothing seeded.")
    sys.exit(0)
