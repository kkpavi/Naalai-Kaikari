"""Checks for: daily order limit, pickup slots, Ready button, end-of-day notes + learned extra,
vegetable requests with a price quote (customer says yes/no), 100 g start / 50 g steps, DB upgrade.
Run from the project folder:  python -m tests.test_new"""
import os
import re
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta

DB = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["NK_DB"] = DB
os.environ["NK_SEED"] = "1"
os.environ["NK_SUB_REQUIRED"] = "0"
from app import main  # noqa: E402

c = main.app.test_client()
BASE = datetime.now(main.IST).replace(hour=20, minute=0, second=0, microsecond=0)
CLOCK = {"t": BASE}
main.now_ist = lambda: CLOCK["t"]
n = 0


def check(name, cond, extra=""):
    global n
    if not cond:
        print("FAIL:", name, extra)
        sys.exit(1)
    n += 1
    print("ok  ", name)


def call(method, path, token=None, **kw):
    h = {"Authorization": f"Bearer {token}"} if token else {}
    r = getattr(c, method)(path, headers=h, **kw)
    return r.status_code, r.get_json()


def login(p, pin="1234"):
    return call("post", "/api/login", json={"phone": p, "pin": pin})[1]["token"]


cust, shopk = login("9000000010"), login("9000000001")
s, shop = call("get", "/api/my-shop", token=shopk)
check("shop has new setting fields", shop["max_orders"] == 0 and shop["pickup_slots"] == "" and shop["buffer_pct"] == 25 and shop["answer_hours"] == 0)
mid = shop["id"]
LAT, LNG = 13.0430, 80.2330
KEYS = ("name", "owner_name", "phone", "address", "lat", "lng", "open_time", "close_time", "cutoff_time", "is_open",
        "offers_pickup", "offers_delivery", "base_fee", "base_km", "per_km_fee", "max_radius_km", "free_above",
        "min_order", "upi_id", "max_orders", "pickup_slots", "slot_cap", "buffer_pct", "answer_hours")


def save(**over):
    body = {k: shop[k] for k in KEYS}
    body.update(over)
    return call("put", "/api/my-shop", token=shopk, json=body)


s, items = call("get", f"/api/shops/{mid}?lat={LAT}&lng={LNG}")
potato = next(i for i in items["items"] if i["name_en"] == "Potato")["id"]


def order(token=None, **over):
    b = {"shop_id": mid, "fulfillment": "pickup", "items": [{"item_id": potato, "qty": 5}]}
    b.update(over)
    return call("post", "/api/orders", token=token or cust, json=b)


# ---- kilo amounts: 100 g smallest, then 50 g steps
for q, ok in ((0.1, True), (0.15, True), (0.2, True), (3.35, True), (0.05, False), (0.07, False), (0.12, False)):
    s, j = order(items=[{"item_id": potato, "qty": q}] + [{"item_id": next(i for i in items["items"] if i["name_en"] == "Onion")["id"], "qty": 5}])
    check(f"kg qty {q} {'accepted' if ok else 'refused'}", (s == 200) == ok, str(j))
    if s == 200:
        call("post", f"/api/orders/{j['id']}/cancel", token=cust)

# ---- pickup slots
s, j = save(pickup_slots="9,7,7", slot_cap=1)
check("slots saved sorted + unique", s == 200 and j["pickup_slots"] == "07,09", str(j))
check("bad slot hour rejected", save(pickup_slots="7,30")[0] == 400)
check("bad slot text rejected", save(pickup_slots="abc")[0] == 400)
save(pickup_slots="07,09", slot_cap=1)
s, d = call("get", f"/api/shops/{mid}", token=cust)
check("detail lists slots with room left", d["slots"] == [{"h": "07", "left": 1}, {"h": "09", "left": 1}], str(d["slots"]))
check("pickup without slot refused", order()[1]["error"] == "bad_slot")
check("unknown slot refused", order(pickup_slot="11")[1]["error"] == "bad_slot")
s, o = order(pickup_slot="7")
check("pickup with slot ok", s == 200, str(o))
check("slot now full -> refused", order(pickup_slot="07")[1]["error"] == "slot_full")
check("other slot still ok", order(pickup_slot="09")[0] == 200)
s, d = call("get", f"/api/shops/{mid}", token=cust)
check("left counts drop to 0", all(x["left"] == 0 for x in d["slots"]))
s, o3 = order(fulfillment="delivery", address="x", lat=LAT, lng=LNG)
check("delivery needs no slot", s == 200, str(o3))

# ---- daily limit
s, j = save(max_orders=3, pickup_slots="", slot_cap=0)
check("limit saved", s == 200 and j["max_orders"] == 3)
check("limit reached -> shop_full", order()[1]["error"] == "shop_full")
s, lst = call("get", f"/api/shops?lat={LAT}&lng={LNG}")
check("list shows 0 spots left", next(x for x in lst if x["id"] == mid)["spots_left"] == 0)
save(max_orders=4)
check("room again after raising limit", order()[0] == 200)
save(max_orders=0)
s, lst = call("get", f"/api/shops?lat={LAT}&lng={LNG}")
check("no limit -> spots_left None", next(x for x in lst if x["id"] == mid)["spots_left"] is None)
save(max_orders=5)
s, mine = call("get", "/api/orders", token=cust)
check("order cancelled", call("post", f"/api/orders/{mine[0]['id']}/cancel", token=cust)[0] == 200)
s, lst = call("get", f"/api/shops?lat={LAT}&lng={LNG}")
check("cancel frees a spot", next(x for x in lst if x["id"] == mid)["spots_left"] == 2)
save(max_orders=0)

# ---- bill + Ready (the clock moves past midnight so the orders are due "today")
tom = call("get", "/api/meta")[1]["tomorrow"]
CLOCK["t"] = BASE.replace(hour=22)
s, summ = call("get", f"/api/my-shop/summary?date={tom}", token=shopk)
check("summary says ordering closed after cut-off", summ["ordering_closed"] is True)
check("summary carries buffer_pct", summ["buffer_pct"] == 25)
CLOCK["t"] = BASE.replace(hour=5) + timedelta(days=1)
today = call("get", "/api/meta")[1]["today"]
s, summ = call("get", f"/api/my-shop/summary?date={today}", token=shopk)
prices = [{"item_id": i["item_id"], "price": 30, "unavailable": False} for i in summ["items"]]
check("bill sent", call("post", "/api/my-shop/bill", token=shopk, json={"date": today, "prices": prices})[0] == 200)
s, orders = call("get", f"/api/my-shop/orders?date={today}", token=shopk)
live = [x for x in orders if x["status"] == "billed"]
check("pickups sorted by slot after deliveries", live[0]["fulfillment"] == "delivery")
oid = live[0]["id"]
s, r = call("post", f"/api/my-shop/orders/{oid}/ready", token=shopk, json={"ready": True})
check("mark ready", s == 200 and r["ready"] is True)
check("customer sees ready", call("get", f"/api/orders/{oid}", token=cust)[1]["ready"] is True)
check("customer cannot mark ready", call("post", f"/api/my-shop/orders/{oid}/ready", token=cust, json={"ready": False})[0] == 403)
check("un-ready", call("post", f"/api/my-shop/orders/{oid}/ready", token=shopk, json={"ready": False})[1]["ready"] is False)

# ================= vegetable requests with a price quote =================
CLOCK["t"] = BASE.replace(hour=10)   # 10:00, ordering for tomorrow is open until 21:00
cust2 = call("post", "/api/register", json={"name": "Priya", "phone": "9333333333", "pin": "4321", "role": "customer"})[1]["token"]
cancelled = [x["id"] for x in call("get", "/api/orders", token=cust)[1] if x["status"] == "placed" and x["order_date"] == (BASE + timedelta(days=1)).date().isoformat()]


def mk_request(name="Mushroom", qty=1, unit="kg", token=None):
    return call("post", "/api/requests", token=token or cust, json={"shop_id": mid, "name": name, "qty": qty, "unit": unit})


s, r1 = mk_request()
check("request created, waiting", s == 200 and r1["state"] == "waiting", str(r1))
check("shopkeeper cannot request", call("post", "/api/requests", token=shopk, json={"shop_id": mid, "name": "x"})[0] == 403)
check("bad qty refused", mk_request(qty=0.05)[0] == 400 and mk_request(qty=0.3, unit="piece")[0] == 400)
check("0.1 kg request fine", mk_request(name="Y", qty=0.1)[0] == 200)
for i in range(3):
    mk_request(name=f"V{i}")
check("6th pending refused", mk_request(name="Z")[1]["error"] == "req_limit")
s, inbox = call("get", "/api/my-shop/requests", token=shopk)
check("shopkeeper inbox has 5 with customer name", len(inbox) == 5 and inbox[0]["customer_name"])
check("customer cannot read inbox", call("get", "/api/my-shop/requests", token=cust)[0] == 403)
check("nothing to answer before the shop replies", call("get", "/api/requests/updates", token=cust)[1] == [])
check("cannot answer a request nobody quoted", call("post", f"/api/requests/{r1['id']}/answer", token=cust, json={"answer": "yes"})[1]["error"] == "bad_state")

# shop says yes with a price
save(answer_hours=0)
s, acc = call("post", f"/api/my-shop/requests/{r1['id']}/accept", token=shopk,
              json={"price": 120, "name_en": "Mushroom", "name_ta": "காளான்", "name_hi": "मशरूम"})
check("accept creates item", s == 200 and acc["item_id"], str(acc))
s, d = call("get", f"/api/shops/{mid}", token=cust2)
mush = [i for i in d["items"] if i["name_en"] == "Mushroom"]
check("other customers now see it with Tamil name + price", mush and mush[0]["name_ta"] == "காளான்" and mush[0]["est_price"] == 120)
s, upd = call("get", "/api/requests/updates", token=cust)
check("customer is told about the price (quoted)", len(upd) == 1 and upd[0]["state"] == "quoted" and upd[0]["price"] == 120 and upd[0]["shop_name"], str(upd))
check("other customer is not told", call("get", "/api/requests/updates", token=cust2)[1] == [])
check("other customer cannot answer it", call("post", f"/api/requests/{r1['id']}/answer", token=cust2, json={"answer": "yes"})[0] == 404)
check("bad answer refused", call("post", f"/api/requests/{r1['id']}/answer", token=cust, json={"answer": "maybe"})[0] == 400)
check("cannot accept twice", call("post", f"/api/my-shop/requests/{r1['id']}/accept", token=shopk, json={"price": 10})[0] == 404)

# customer says yes, no open order yet -> waits in cart, then the order marks it applied
for x in call("get", "/api/orders", token=cust)[1]:
    if x["status"] == "placed":
        call("post", f"/api/orders/{x['id']}/cancel", token=cust)
s, ans = call("post", f"/api/requests/{r1['id']}/answer", token=cust, json={"answer": "yes"})
check("yes with no open order -> not applied yet", s == 200 and ans["applied"] is False and ans["order_id"] is None, str(ans))
s, mine = call("get", f"/api/requests?shop_id={mid}", token=cust)
check("request shows 'yes', in cart", next(x for x in mine if x["id"] == r1["id"])["state"] == "yes" and not next(x for x in mine if x["id"] == r1["id"])["applied"])
check("answer notice is gone", call("get", "/api/requests/updates", token=cust)[1] == [])
check("cannot answer twice", call("post", f"/api/requests/{r1['id']}/answer", token=cust, json={"answer": "no"})[1]["error"] == "bad_state")
s, o = order(items=[{"item_id": acc["item_id"], "qty": 1}, {"item_id": potato, "qty": 5}])
check("order with the vegetable placed", s == 200, str(o))
s, mine = call("get", f"/api/requests?shop_id={mid}", token=cust)
check("request marked applied by the order", next(x for x in mine if x["id"] == r1["id"])["applied"] is True)

# second request: customer already has an open order -> yes adds it to that order
s, r2 = mk_request(name="Cauliflower", qty=2)
acc2 = call("post", f"/api/my-shop/requests/{r2['id']}/accept", token=shopk, json={"price": 55})[1]
s, ans = call("post", f"/api/requests/{r2['id']}/answer", token=cust, json={"answer": "yes"})
check("yes with an open order -> added to it", s == 200 and ans["applied"] is True and ans["order_id"] == o["id"], str(ans))
s, od = call("get", f"/api/orders/{o['id']}", token=cust)
line = [i for i in od["items"] if i["item_id"] == acc2["item_id"]]
check("order now contains the vegetable with the requested qty", line and line[0]["qty_ordered"] == 2, str(od["items"]))
s, summ = call("get", f"/api/my-shop/summary?date={(BASE + timedelta(days=1)).date().isoformat()}", token=shopk)
check("shopkeeper's buying list shows it", any(i["item_id"] == acc2["item_id"] and i["qty"] == 2 for i in summ["items"]))

# customer says no
s, r3 = mk_request(name="Broccoli")
call("post", f"/api/my-shop/requests/{r3['id']}/accept", token=shopk, json={"price": 90})
s, ans = call("post", f"/api/requests/{r3['id']}/answer", token=cust, json={"answer": "no"})
check("customer says no", s == 200 and ans["applied"] is False)
s, mine = call("get", f"/api/requests?shop_id={mid}", token=cust)
check("state is 'no'", next(x for x in mine if x["id"] == r3["id"])["state"] == "no")

# shop says no -> customer is notified, can dismiss
s, r4 = mk_request(name="Truffle")
check("decline works", call("post", f"/api/my-shop/requests/{r4['id']}/decline", token=shopk)[0] == 200)
s, upd = call("get", "/api/requests/updates", token=cust)
check("customer is told 'cannot get it'", len(upd) == 1 and upd[0]["state"] == "rejected" and upd[0]["name"] == "Truffle", str(upd))
check("dismiss notice", call("post", f"/api/requests/{r4['id']}/seen", token=cust)[0] == 200 and call("get", "/api/requests/updates", token=cust)[1] == [])
check("cannot dismiss someone else's", call("post", f"/api/requests/{r4['id']}/seen", token=cust2)[0] == 404)

# same name reuses the shop's item
s, r5 = mk_request(name="mushroom")
acc5 = call("post", f"/api/my-shop/requests/{r5['id']}/accept", token=shopk, json={"price": 130})[1]
check("same name reuses existing item (price updated)", acc5["item_id"] == acc["item_id"]
      and [i for i in call("get", f"/api/shops/{mid}", token=cust)[1]["items"] if i["id"] == acc["item_id"]][0]["est_price"] == 130)

# answer time limit
save(answer_hours=1)
s, r6 = mk_request(name="Kiwi")
s, a6 = call("post", f"/api/my-shop/requests/{r6['id']}/accept", token=shopk, json={"price": 200})
check("deadline is 1 hour away", datetime.fromisoformat(a6["answer_by"]) == CLOCK["t"] + timedelta(hours=1), str(a6))
CLOCK["t"] = BASE.replace(hour=12)
check("quote expired after the hour", call("get", f"/api/requests?shop_id={mid}", token=cust)[1][0]["state"] in ("expired", "yes", "no", "quoted"))
mine = call("get", f"/api/requests?shop_id={mid}", token=cust)[1]
check("state is 'expired'", next(x for x in mine if x["id"] == r6["id"])["state"] == "expired")
check("expired answer refused", call("post", f"/api/requests/{r6['id']}/answer", token=cust, json={"answer": "yes"})[1]["error"] == "req_expired")
check("expired quote not shown as a notice", all(u["id"] != r6["id"] for u in call("get", "/api/requests/updates", token=cust)[1]))
save(answer_hours=0)
CLOCK["t"] = BASE.replace(hour=10)
s, r7 = mk_request(name="Plum")
a7 = call("post", f"/api/my-shop/requests/{r7['id']}/accept", token=shopk, json={"price": 80})[1]
check("no setting -> deadline is the cut-off (21:00)", datetime.fromisoformat(a7["answer_by"]).hour == 21)
s, r8 = mk_request(name="Lychee")
CLOCK["t"] = BASE.replace(hour=22)   # after cut-off
check("after cut-off: new request refused", mk_request(name="Late")[1]["error"] == "cutoff_passed")
check("after cut-off: shop cannot accept", call("post", f"/api/my-shop/requests/{r8['id']}/accept", token=shopk, json={"price": 80})[1]["error"] == "cutoff_passed")
check("after cut-off: answer refused", call("post", f"/api/requests/{r7['id']}/answer", token=cust, json={"answer": "yes"})[1]["error"] == "req_expired")
check("answer_hours must be 0-24", save(answer_hours=25)[0] == 400)

# ---- learned extra from end-of-day notes
CLOCK["t"] = BASE
save(buffer_pct=40)


def stock_day(k, bought, left):
    """a day k days ago: a 4 kg pre-order for potato, then the shopkeeper's notes"""
    CLOCK["t"] = BASE - timedelta(days=k + 1)
    s, o_ = order(items=[{"item_id": potato, "qty": 4}], token=cust2)
    assert s == 200, o_
    day = (BASE - timedelta(days=k)).date().isoformat()
    CLOCK["t"] = BASE + timedelta(hours=2)
    return call("post", "/api/my-shop/stock", token=shopk, json={"date": day, "rows": [{"item_id": potato, "bought": bought, "leftover": left}]})


tomorrow = (BASE + timedelta(days=1)).date().isoformat()


def potato_row():
    CLOCK["t"] = BASE
    s, sm = call("get", f"/api/my-shop/summary?date={tomorrow}", token=shopk)
    return next(i for i in sm["items"] if i["item_id"] == potato)


check("no notes -> shop default", potato_row()["suggest_pct"] == 40 and potato_row()["learned_days"] == 0)
check("note saved", stock_day(1, 4.8, 0)[0] == 200)
check("note saved 2", stock_day(2, 4.8, 0)[0] == 200)
check("2 days of notes is not enough", potato_row()["learned_days"] == 0 and potato_row()["suggest_pct"] == 40)
check("note saved 3", stock_day(3, 4.8, 0)[0] == 200)
r = potato_row()
check("3 days -> learned 20%", r["suggest_pct"] == 20 and r["learned_days"] == 3, str(r))
stock_day(4, 5.0, 0.8)
r = potato_row()
check("4th day averages in (-> 15%)", r["learned_days"] == 4 and r["suggest_pct"] == 15, str(r))
s, got = call("get", f"/api/my-shop/stock?date={(BASE - timedelta(days=1)).date().isoformat()}", token=shopk)
check("notes can be read back", got == [{"item_id": potato, "bought": 4.8, "leftover": 0.0}], str(got))
CLOCK["t"] = BASE
check("future day refused", call("post", "/api/my-shop/stock", token=shopk, json={"date": tomorrow, "rows": [{"item_id": potato, "bought": 1, "leftover": 0}]})[0] == 400)
check("negative refused", call("post", "/api/my-shop/stock", token=shopk, json={"date": BASE.date().isoformat(), "rows": [{"item_id": potato, "bought": -1}]})[0] == 400)
check("customer cannot save notes", call("post", "/api/my-shop/stock", token=cust, json={"date": BASE.date().isoformat(), "rows": [{"item_id": potato, "bought": 1}]})[0] == 403)
other = call("get", "/api/my-shop/items", token=login("9000000002"))[1][0]["id"]
check("other shop's vegetable refused", call("post", "/api/my-shop/stock", token=shopk, json={"date": BASE.date().isoformat(), "rows": [{"item_id": other, "bought": 1}]})[0] == 404)
check("empty row deletes the note", call("post", "/api/my-shop/stock", token=shopk, json={"date": (BASE - timedelta(days=4)).date().isoformat(), "rows": [{"item_id": potato}]})[0] == 200
      and potato_row()["learned_days"] == 3)

# ---- upgrading an OLD database (current schema minus every column/table added after the first release)
old_schema = main.dbm.SCHEMA
for line in ("    max_orders       INTEGER NOT NULL DEFAULT 0,\n", "    pickup_slots     TEXT NOT NULL DEFAULT '',\n",
             "    slot_cap         INTEGER NOT NULL DEFAULT 0,\n", "    buffer_pct       INTEGER NOT NULL DEFAULT 25,\n",
             "    answer_hours     INTEGER NOT NULL DEFAULT 0,\n",
             "    pickup_slot   TEXT NOT NULL DEFAULT '',\n", "    ready         INTEGER NOT NULL DEFAULT 0,\n"):
    assert line in old_schema, line
    old_schema = old_schema.replace(line, "")
old_schema = old_schema.replace("in_stock   INTEGER NOT NULL DEFAULT 1,\n    removed    INTEGER NOT NULL DEFAULT 0\n", "in_stock   INTEGER NOT NULL DEFAULT 1\n")
# a request table as the previous version made it
old_schema = old_schema.replace("    customer_answer TEXT NOT NULL DEFAULT '',\n    applied      INTEGER NOT NULL DEFAULT 0,\n    seen         INTEGER NOT NULL DEFAULT 0,\n    answer_by    TEXT,\n", "")
old_schema = re.sub(r"CREATE TABLE IF NOT EXISTS stock_log \(.*?\);\n", "", old_schema, flags=re.S)
old = os.path.join(tempfile.mkdtemp(), "old.db")
con = sqlite3.connect(old)
con.executescript(old_schema)
con.commit()
check("fixture really is old", "answer_hours" not in [r[1] for r in con.execute("PRAGMA table_info(shops)")]
      and "seen" not in [r[1] for r in con.execute("PRAGMA table_info(requests)")]
      and not con.execute("SELECT 1 FROM sqlite_master WHERE name='stock_log'").fetchone())
con.close()
os.environ["NK_DB"] = old
main.dbm.init_db()
main.dbm.init_db()  # running twice must be harmless
con = sqlite3.connect(old)
cols = {t: [r[1] for r in con.execute(f"PRAGMA table_info({t})")] for t in ("shops", "orders", "items", "requests")}
check("old DB gets new columns", all(x in cols["shops"] for x in ("buffer_pct", "slot_cap", "answer_hours", "max_orders", "pickup_slots"))
      and "ready" in cols["orders"] and "pickup_slot" in cols["orders"] and "removed" in cols["items"]
      and all(x in cols["requests"] for x in ("customer_answer", "applied", "seen", "answer_by")), str(cols))
check("old DB gets stock table", bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='stock_log'").fetchone()))
print(f"\nALL {n} NEW CHECKS PASSED")
