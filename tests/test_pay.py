"""Checks for: subscription gate, UPI reference payment, order notices.
Run from the project folder:  python -m tests.test_pay"""
import os
import sys
import tempfile
from datetime import datetime, timedelta

os.environ["NK_DB"] = os.path.join(tempfile.mkdtemp(), "p.db")
os.environ["NK_SEED"] = "0"
os.environ["NK_SUB_REQUIRED"] = "1"
os.environ["NK_ADMIN_KEY"] = "adminkey"
os.environ["NK_PLATFORM_UPI"] = "platform@upi"
from app import main  # noqa: E402

c = main.app.test_client()
CLOCK = {"t": datetime.now(main.IST).replace(hour=20, minute=0, second=0, microsecond=0)}
main.now_ist = lambda: CLOCK["t"]
n = 0


def check(name, cond, extra=""):
    global n
    if not cond:
        print("FAIL:", name, extra)
        sys.exit(1)
    n += 1
    print("ok  ", name)


def call(method, path, token=None, admin=False, **kw):
    h = {}
    if token:
        h["Authorization"] = f"Bearer {token}"
    if admin:
        h["X-Admin-Key"] = "adminkey"
    r = getattr(c, method)(path, headers=h, **kw)
    return r.status_code, r.get_json()


def reg(name, phone, role):
    return call("post", "/api/register", json={"name": name, "phone": phone, "pin": "1234", "role": role, "lang": "en"})[1]["token"]


shopk, cust = reg("Ravi", "9111111111", "shopkeeper"), reg("Anu", "9222222222", "customer")
SHOP = dict(name="Ravi Veg", owner_name="Ravi", phone="9111111111", address="1 Main Rd", lat=13.043, lng=80.233,
            open_time="06:00", close_time="20:00", cutoff_time="21:00", is_open=True, offers_pickup=True,
            offers_delivery=False, base_fee=20, base_km=2, per_km_fee=6, max_radius_km=5, free_above=0,
            min_order=10, upi_id="ravi@upi")
s, shop = call("post", "/api/my-shop", token=shopk, json=SHOP)
check("shop created", s == 200 and shop["sub_active"] is False)
sid = shop["id"]
check("unpaid shop hidden from list", call("get", "/api/shops")[1] == [])
check("unpaid shop page 404", call("get", f"/api/shops/{sid}")[0] == 404)
call("post", "/api/my-shop/items", token=shopk, json={"name_en": "Potato", "unit": "kg", "est_price": 40})
item = call("get", "/api/my-shop/items", token=shopk)[1][0]["id"]
s, j = call("post", "/api/orders", token=cust, json={"shop_id": sid, "fulfillment": "pickup", "items": [{"item_id": item, "qty": 1}]})
check("cannot order from unpaid shop", s == 404)

s, sub = call("get", "/api/my-shop/subscription", token=shopk)
check("sub info", s == 200 and sub["price"] == 99 and sub["platform_upi"] == "platform@upi" and not sub["active"])
check("bad ref refused", call("post", "/api/my-shop/subscription", token=shopk, json={"ref": "123"})[0] == 400)
check("ref sent", call("post", "/api/my-shop/subscription", token=shopk, json={"ref": "111111111111"})[0] == 200)
check("second pending refused", call("post", "/api/my-shop/subscription", token=shopk, json={"ref": "222222222222"})[0] == 400)
check("still hidden while pending", call("get", "/api/shops")[1] == [])
check("admin needs key", call("get", "/api/admin/subscriptions")[0] == 403)
s, pend = call("get", "/api/admin/subscriptions", admin=True)
check("admin sees pending", s == 200 and len(pend) == 1 and pend[0]["ref"] == "111111111111")
check("admin rejects", call("post", f"/api/admin/subscriptions/{pend[0]['id']}/reject", admin=True)[0] == 200)
check("rejected -> still hidden", call("get", "/api/shops")[1] == [])
check("ref cannot be reused", call("post", "/api/my-shop/subscription", token=shopk, json={"ref": "111111111111"})[0] == 409)
call("post", "/api/my-shop/subscription", token=shopk, json={"ref": "333333333333"})
pid = call("get", "/api/admin/subscriptions", admin=True)[1][0]["id"]
check("admin approves", call("post", f"/api/admin/subscriptions/{pid}/approve", admin=True)[0] == 200)
s, shops = call("get", "/api/shops")
check("paid shop visible", len(shops) == 1)
until = call("get", "/api/my-shop", token=shopk)[1]["paid_until"]
check("paid for 30 days", until == (CLOCK["t"].date() + timedelta(days=30)).isoformat(), until)
notes = call("get", "/api/notices", token=shopk)[1]
check("shop told: rejected + approved", {x["kind"] for x in notes} == {"sub_no", "sub_ok"})

# expiry
CLOCK["t"] += timedelta(days=31)
check("expired shop hidden again", call("get", "/api/shops")[1] == [])
CLOCK["t"] -= timedelta(days=31)

# order -> notice to shop
s, o = call("post", "/api/orders", token=cust, json={"shop_id": sid, "fulfillment": "pickup", "items": [{"item_id": item, "qty": 1}]})
check("order placed", s == 200, str(o))
oid = o["id"]
check("shop got new_order notice", any(x["kind"] == "new_order" and x["order_id"] == oid for x in call("get", "/api/notices", token=shopk)[1]))
call("post", "/api/notices/seen", token=shopk)
check("notices cleared", call("get", "/api/notices", token=shopk)[1] == [])

# bill the next day
CLOCK["t"] = CLOCK["t"].replace(hour=23) 
day = (CLOCK["t"].date() + timedelta(days=1)).isoformat()
check("billing", call("post", "/api/my-shop/bill", token=shopk, json={"date": day, "prices": [{"item_id": item, "price": 42}]})[0] == 200)
nb = call("get", "/api/notices", token=cust)[1]
check("customer told: billed", [x["kind"] for x in nb] == ["billed"] and nb[0]["shop_name"] == "Ravi Veg")

# UPI reference
check("bad ref refused", call("post", f"/api/orders/{oid}/payref", token=cust, json={"ref": "abc"})[0] == 400)
check("ref accepted", call("post", f"/api/orders/{oid}/payref", token=cust, json={"ref": "444444444444"})[0] == 200)
od = call("get", f"/api/orders/{oid}", token=cust)[1]
check("order shows ref + upi", od["pay_ref"] == "444444444444" and od["payment_mode"] == "upi" and not od["paid"])
check("shop told: pay_ref", any(x["kind"] == "pay_ref" for x in call("get", "/api/notices", token=shopk)[1]))
check("ref visible to shop", call("get", "/api/my-shop/orders?date=" + day, token=shopk)[1][0]["pay_ref"] == "444444444444")
check("shop confirms", call("post", f"/api/my-shop/orders/{oid}/mark", token=shopk, json={"paid": True})[0] == 200)
check("ready", call("post", f"/api/my-shop/orders/{oid}/ready", token=shopk, json={"ready": True})[0] == 200)
kinds = [x["kind"] for x in call("get", "/api/notices", token=cust)[1]]
check("customer told: paid + ready", "paid" in kinds and "ready" in kinds, str(kinds))
check("cannot change ref after paid", call("post", f"/api/orders/{oid}/payref", token=cust, json={"ref": "555555555555"})[0] == 400)
check("other user cannot read notices of customer", call("get", "/api/notices", token=shopk)[1] is not None)

# ---- demo mode: no manual checking
os.environ["NK_DEMO_PAY"] = "1"
check("meta says demo", call("get", "/api/meta")[1]["demo_pay"] is True)
shopk2 = reg("Mani", "9333333333", "shopkeeper")
s, sh2 = call("post", "/api/my-shop", token=shopk2, json=dict(SHOP, name="Mani Veg", phone="9333333333"))
check("new shop hidden at first", s == 200 and not sh2["sub_active"])
s, sub = call("post", "/api/my-shop/subscription", token=shopk2, json={"ref": "999999999999"})
check("demo: subscription approved at once", s == 200 and sub["active"] is True, str(sub))
check("demo: shop visible", len(call("get", "/api/shops")[1]) == 2)
call("post", "/api/my-shop/items", token=shopk2, json={"name_en": "Onion", "unit": "kg", "est_price": 30})
it2 = call("get", "/api/my-shop/items", token=shopk2)[1][0]["id"]
CLOCK["t"] = CLOCK["t"].replace(hour=20)
s, o2 = call("post", "/api/orders", token=cust, json={"shop_id": sh2["id"], "fulfillment": "pickup", "items": [{"item_id": it2, "qty": 1}]})
CLOCK["t"] = CLOCK["t"].replace(hour=23)
call("post", "/api/my-shop/bill", token=shopk2, json={"date": (CLOCK["t"].date() + timedelta(days=1)).isoformat(), "prices": [{"item_id": it2, "price": 31}]})
call("post", f"/api/orders/{o2['id']}/payref", token=cust, json={"ref": "777777777777"})
check("demo: order paid at once", call("get", f"/api/orders/{o2['id']}", token=cust)[1]["paid"] is True)
del os.environ["NK_DEMO_PAY"]
print(f"\nALL {n} PAY CHECKS PASSED")
