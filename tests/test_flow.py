"""End-to-end test of the whole Naalai Kaikari flow. Run:  python -m tests.test_flow"""
import os
import sys
import tempfile
from datetime import datetime, timedelta

os.environ["NK_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["NK_SEED"] = "1"
os.environ["NK_SUB_REQUIRED"] = "0"
os.environ["NK_ADMIN_KEY"] = "test-admin-key"

from app import main  # noqa: E402

c = main.app.test_client()
CLOCK = {"t": datetime.now(main.IST).replace(hour=20, minute=0, second=0, microsecond=0)}
main.now_ist = lambda: CLOCK["t"]  # control "now"

passed = 0


def check(name, cond, extra=""):
    global passed
    if not cond:
        print(f"FAIL: {name} {extra}")
        sys.exit(1)
    passed += 1
    print(f"ok   {name}")


def call(method, path, token=None, **kw):
    h = {"Authorization": f"Bearer {token}"} if token else {}
    r = getattr(c, method)(path, headers=h, **kw)
    return r.status_code, r.get_json()


def login(phone, pin="1234"):
    s, j = call("post", "/api/login", json={"phone": phone, "pin": pin})
    assert s == 200, (s, j)
    return j["token"]


cust = login("9000000010")
shopk = login("9000000001")
shopk2 = login("9000000002")
shopk3 = login("9000000003")
LAT, LNG = 13.0430, 80.2330

# --- shops list
s, shops = call("get", f"/api/shops?lat={LAT}&lng={LNG}")
check("3 demo shops listed", s == 200 and len(shops) == 3)
check("sorted by distance", shops[0]["distance_km"] <= shops[1]["distance_km"] <= shops[2]["distance_km"])
by = {x["name"]: x for x in shops}
check("far pickup-only shop cannot deliver", by["Selvam Kaikari Kadai"]["can_deliver"] is False)
check("near shop can deliver", by["Murugan Vegetables"]["can_deliver"] is True)
check("ordering open at 8pm", by["Murugan Vegetables"]["ordering_open"] is True)
mid = by["Murugan Vegetables"]["id"]
s, det = call("get", f"/api/shops/{mid}?lat={LAT}&lng={LNG}")
items = {i["name_en"]: i for i in det["items"]}
check("shop items include Tamil+Hindi names", items["Potato"]["name_ta"] and items["Potato"]["name_hi"])

# --- validation / auth
check("no token -> 401", call("get", "/api/orders")[0] == 401)
check("bad token -> 401", call("get", "/api/orders", token="nope")[0] == 401)
check("customer blocked from shop API", call("get", "/api/my-shop/summary?date=2030-01-01", token=cust)[0] == 403)
check("bad json -> 400", call("post", "/api/orders", token=cust, data="x")[0] == 400)

# --- customer 1: delivery
order1 = {"shop_id": mid, "fulfillment": "delivery", "address": "12 Demo St", "lat": LAT, "lng": LNG,
          "items": [{"item_id": items["Potato"]["id"], "qty": 3}, {"item_id": items["Tomato"]["id"], "qty": 2.5}]}
s, o1 = call("post", "/api/orders", token=cust, json=order1)
check("delivery order placed, fee 20", s == 200 and o1["delivery_fee"] == 20, str(o1))
check("estimate = 105+75+20", o1["estimated_total"] == 200)
s, j = call("post", "/api/orders", token=cust, json={**order1, "items": [{"item_id": items["Potato"]["id"], "qty": 0.07}]})
check("bad qty (0.07 kg) rejected", s == 400 and j["error"] == "bad_qty")
s, j = call("post", "/api/orders", token=cust, json={**order1, "items": [{"item_id": items["Potato"]["id"], "qty": 0.05}]})
check("below 100 g rejected", s == 400 and j["error"] == "bad_qty")
s, j = call("post", "/api/orders", token=cust, json={**order1, "items": [{"item_id": items["Potato"]["id"], "qty": 1}]})
check("below min order rejected", s == 400 and j["error"] == "min_order")
s, j = call("post", "/api/orders", token=cust, json={**order1, "lat": 13.20, "lng": 80.40})
check("out of delivery range rejected", s == 400 and j["error"] == "out_of_range")
sel = by["Selvam Kaikari Kadai"]["id"]
s, det3 = call("get", f"/api/shops/{sel}")
it3 = {i["name_en"]: i for i in det3["items"]}
s, j = call("post", "/api/orders", token=cust, json={"shop_id": sel, "fulfillment": "delivery", "address": "x", "lat": LAT, "lng": LNG,
                                                    "items": [{"item_id": it3["Potato"]["id"], "qty": 3}]})
check("pickup-only shop refuses delivery", s == 400 and j["error"] == "no_delivery")

# --- customer 2 (registers fresh): pickup
s, j = call("post", "/api/register", json={"name": "Priya", "phone": "9111111111", "pin": "4321", "role": "customer", "lang": "ta"})
check("register customer", s == 200 and j["user"]["lang"] == "ta")
cust2 = j["token"]
check("duplicate phone -> 409", call("post", "/api/register", json={"name": "x", "phone": "9111111111", "pin": "4321", "role": "customer"})[0] == 409)
s, o2 = call("post", "/api/orders", token=cust2, json={"shop_id": mid, "fulfillment": "pickup",
             "items": [{"item_id": items["Potato"]["id"], "qty": 1}, {"item_id": items["Onion"]["id"], "qty": 2}]})
check("pickup order has no fee", s == 200 and o2["delivery_fee"] == 0)

# --- cancel before cutoff
s, o3 = call("post", "/api/orders", token=cust2, json={"shop_id": mid, "fulfillment": "pickup",
             "items": [{"item_id": items["Carrot"]["id"], "qty": 2}]})
check("cancel before cutoff ok", call("post", f"/api/orders/{o3['id']}/cancel", token=cust2)[0] == 200)

# --- other customer cannot read my order
check("stranger cannot read order", call("get", f"/api/orders/{o1['id']}", token=cust2)[0] == 404)

# --- shop dashboard totals
tomorrow = (CLOCK["t"].date() + timedelta(days=1)).isoformat()
s, sm = call("get", f"/api/my-shop/summary?date={tomorrow}", token=shopk)
tot = {i["name_en"]: i["qty"] for i in sm["items"]}
check("buying list: potato 4, tomato 2.5, onion 2, carrot (cancelled) absent",
      tot == {"Potato": 4, "Tomato": 2.5, "Onion": 2}, str(tot))
check("2 placed + 1 cancelled", sm["counts"]["placed"] == 2 and sm["counts"]["cancelled"] == 1)
check("other shop sees nothing", call("get", f"/api/my-shop/summary?date={tomorrow}", token=shopk2)[1]["items"] == [])

# --- billing too early / after cutoff
prices = {"date": tomorrow, "prices": [
    {"item_id": items["Potato"]["id"], "price": 40},
    {"item_id": items["Tomato"]["id"], "price": 40},
    {"item_id": items["Onion"]["id"], "price": 0, "unavailable": True}]}
s, j = call("post", "/api/my-shop/bill", token=shopk, json=prices)
check("billing before cutoff blocked", s == 400 and j["error"] == "bill_too_early")
CLOCK["t"] = CLOCK["t"].replace(hour=22)
s, j = call("post", "/api/orders", token=cust, json=order1)
check("new order after cutoff rejected", s == 400 and j["error"] == "cutoff_passed")
check("cancel after cutoff rejected", call("post", f"/api/orders/{o2['id']}/cancel", token=cust2)[1]["error"] == "cancel_closed")
s, j = call("post", "/api/my-shop/bill", token=shopk, json={"date": tomorrow, "prices": prices["prices"][:1]})
check("missing price blocks billing", s == 400 and j["error"] == "price_missing")
s, j = call("get", f"/api/orders/{o1['id']}", token=cust)
check("failed billing left orders untouched", j["status"] == "placed")
s, j = call("post", "/api/my-shop/bill", token=shopk, json=prices)
check("billed 2 orders", s == 200 and j["billed"] == 2)

s, b1 = call("get", f"/api/orders/{o1['id']}", token=cust)
check("cust1 bill = 120+100+20 fee = 240", b1["status"] == "billed" and b1["total"] == 240, str(b1["total"]))
flagged = [i for i in b1["items"] if i["price_flagged"]]
check("tomato flagged (+33% > 15%), potato not (+14%)", [i["name_en"] for i in flagged] == ["Tomato"])
s, b2 = call("get", f"/api/orders/{o2['id']}", token=cust2)
check("cust2: onion unavailable, bill = 40, no fee", b2["total"] == 40 and b2["delivery_fee"] == 0)

# --- price protection
s, j = call("post", f"/api/orders/{o1['id']}/reject", token=cust, json={"order_item_ids": [flagged[0]["id"]]})
check("customer removes overpriced tomato", s == 200)
pot = [i for i in b1["items"] if i["name_en"] == "Potato"][0]
s, j = call("post", f"/api/orders/{o1['id']}/reject", token=cust, json={"order_item_ids": [pot["id"]]})
check("cannot remove a fairly priced item", s == 400)
s, b1 = call("get", f"/api/orders/{o1['id']}", token=cust)
check("after removal: 120 + 20 fee = 140", b1["total"] == 140, str(b1["total"]))

# --- payment
check("COD ok", call("post", f"/api/orders/{o1['id']}/payment", token=cust, json={"mode": "cod"})[0] == 200)
check("UPI ok when shop has UPI", call("post", f"/api/orders/{o1['id']}/payment", token=cust, json={"mode": "upi"})[0] == 200)

# --- owner adjusts weight, marks paid/complete
s, sh_orders = call("get", f"/api/my-shop/orders?date={tomorrow}", token=shopk)
check("delivery orders listed before pickup", [o["fulfillment"] for o in sh_orders if o["status"] != "cancelled"][0] == "delivery")
o2o = [o for o in sh_orders if o["id"] == o2["id"]][0]
p2 = [i for i in o2o["items"] if i["name_en"] == "Potato"][0]
s, j = call("post", f"/api/my-shop/orders/{o2['id']}/adjust", token=shopk, json={"items": [{"order_item_id": p2["id"], "qty_final": 0.9}]})
check("weight adjusted: 0.9kg x 40 = 36", s == 200 and j["total"] == 36, str(j.get("total")))
check("other shop cannot touch my order", call("post", f"/api/my-shop/orders/{o2['id']}/adjust", token=shopk2, json={"items": [{"order_item_id": p2["id"], "qty_final": 1}]})[0] == 404)
s, j = call("post", f"/api/my-shop/orders/{o1['id']}/mark", token=shopk, json={"paid": True, "completed": True})
check("marked paid + completed", s == 200 and j["paid"] and j["status"] == "completed")

# --- rating
check("rate completed order", call("post", f"/api/orders/{o1['id']}/rate", token=cust, json={"stars": 5, "comment": "fresh"})[0] == 200)
check("double rating -> 409", call("post", f"/api/orders/{o1['id']}/rate", token=cust, json={"stars": 4})[0] == 409)
check("cannot rate uncompleted order", call("post", f"/api/orders/{o2['id']}/rate", token=cust2, json={"stars": 4})[0] == 400)
s, shops = call("get", "/api/shops")
check("rating shows on shop", [x for x in shops if x["id"] == mid][0]["rating_avg"] == 5.0)

# --- shop registration + approval gate
s, j = call("post", "/api/register", json={"name": "Ravi", "phone": "9222222222", "pin": "1111", "role": "shopkeeper"})
newshop = j["token"]
shop_body = {"name": "Ravi Veg", "owner_name": "Ravi", "phone": "9222222222", "address": "Anna Nagar", "lat": 13.085, "lng": 80.21}
s, j = call("post", "/api/my-shop", token=newshop, json=shop_body)
check("shop registered", s == 200 and j["approved"] is True)
check("second shop for same owner -> 409", call("post", "/api/my-shop", token=newshop, json=shop_body)[0] == 409)
check("add item", call("post", "/api/my-shop/items", token=newshop, json={"name_en": "Spinach", "name_ta": "கீரை", "unit": "bunch", "est_price": 15})[0] == 200)
check("shop needs pickup or delivery", call("put", "/api/my-shop", token=newshop, json={**shop_body, "offers_pickup": False, "offers_delivery": False})[0] == 400)
check("admin endpoint needs key", call("get", "/api/admin/shops/pending")[0] == 403)

# --- PIN lockout
for _ in range(5):
    call("post", "/api/login", json={"phone": "9000000003", "pin": "0000"})
s, j = call("post", "/api/login", json={"phone": "9000000003", "pin": "1234"})
check("5 wrong PINs lock the account", s == 429)

# --- headers + static
r = c.get("/")
check("app shell served with CSP", r.status_code == 200 and "Content-Security-Policy" in r.headers)
check("api not cached", c.get("/api/meta").headers["Cache-Control"] == "no-store")

print(f"\nALL {passed} CHECKS PASSED")
