# Naalai Kaikari (நாளை காய்கறி / कल की सब्ज़ी)

Order vegetables from neighbourhood shops **a day ahead**. The shopkeeper sees exactly how much of each
vegetable to buy, buys it at the market, enters the real prices, and customers get a bill for what was
actually bought. Pickup or home delivery (distance-based charge), COD or UPI.

Installable mobile app (PWA) in **English, Tamil and Hindi**. Python (Flask + SQLite) backend, no build step.

## Run it

```bash
pip install -r requirements.txt
python -m flask --app app.main run --host 0.0.0.0 --port 8000
```

Open http://localhost:8000. Demo data is created on first run (PIN for all: **1234**):

| Role | Mobile |
|------|--------|
| Customer | 9000000010 |
| Shopkeepers | 9000000001 (Murugan, has UPI), 9000000002, 9000000003 (pickup only) |

On localhost a "Use demo location (T Nagar)" button is shown so you can try it on a laptop.

Tests: `python -m tests.test_flow` (54 end-to-end checks of the whole order → bill → payment flow).

## Try the whole flow

1. Log in as the customer, open **Murugan Vegetables**, add vegetables, choose pickup or delivery, place the order (for tomorrow).
2. Log in as shopkeeper 9000000001: **Buy list → Tomorrow** shows the total per vegetable.
3. Next morning (**Today** tab) the shopkeeper enters market prices (or marks an item not available) and taps *Send bills*.
   Bills can only be sent after the shop's cutoff time.
4. The customer sees the bill, may remove any item priced more than 15% above the estimate, picks COD or UPI.
5. Shopkeeper marks paid / delivered; the customer can rate the shop.

## Put it on a phone

Phones only allow **location** and **Add to Home Screen** on HTTPS. Deploy to any host that gives you HTTPS, then open the
link in Chrome and choose *Add to Home Screen*.

```bash
gunicorn --workers 1 --threads 4 --bind 0.0.0.0:$PORT app.main:app
```

Use **one worker** (the wrong-PIN lock-out is kept in memory) with several threads.

### Settings (environment variables)

| Variable | Meaning |
|----------|---------|
| `NK_DB` | Path of the SQLite file (default `data/naalai.db`). Put it on a persistent disk. |
| `NK_SEED=0` | **Set this in production** so demo users and shops are not created. |
| `NK_REQUIRE_APPROVAL=1` | New shops stay hidden until approved. |
| `NK_ADMIN_KEY` | Enables approval: `GET /api/admin/shops/pending`, `POST /api/admin/shops/<id>/approve` with header `X-Admin-Key`. |

## How the main rules work

* **Cutoff:** each shop sets an evening cutoff (default 21:00). Orders for tomorrow close then; customers can cancel until then.
* **Bill after buying:** vegetables are billed at the price the shopkeeper enters; the shop's usual prices update to those.
* **Price protection:** an item priced >15% above the estimate can be removed by the customer before paying.
* **Delivery fee:** `base_fee + max(0, ceil(km) − base_km) × per_km_fee`, free above an optional order value, and no delivery beyond
  the shop's maximum distance. Distance = straight-line × 1.3 (approximate road distance).
* **UPI:** a `upi://pay` link with the exact amount opens the customer's UPI app; the shopkeeper marks the order paid.
  There is no payment gateway.

## Known limits (good next steps)

* No push notifications yet: the open order screen refreshes every 30 seconds. Add Web Push or WhatsApp/SMS messages.
* Login is mobile number + 4-digit PIN (no OTP). Add SMS OTP before a public launch.
* Distance is estimated, not routed (swap in OSRM for real road distance).
* One shop per order; no in-app chat.

## Layout

```
app/main.py      Flask API (orders, billing, rules)     app/db.py, seed.py, security.py
static/          the mobile app: index.html, style.css, sw.js, manifest, icons
static/js/       i18n.js (3 languages) · core.js · customer.js · shop.js · app.js
tests/test_flow.py
```

## What the shop and the customers can do (latest)
- **Amounts for kilo items** start at 100 g, then go up 50 g at a time.
- **Vegetable requests with a price.** The customer asks for a vegetable → the shopkeeper says Yes (with a price) or No →
  the customer gets a notice (red dot on the Shops tab + a box at the top) and says Yes or No to the price.
  Yes adds it to their order (or to their cart if they have no open order). No / expired closes the request.
  When the shop says Yes the vegetable also appears for every other customer.
- **Time limit for the customer's answer** and **most orders per day**: My shop → Shop settings.
- **Pickup time slots**, **Ready button**, **suggested extra to buy** (learned from the shopkeeper's end-of-day notes).
- Tests: `python -m tests.test_flow` and `python -m tests.test_new` (run from the project folder).
- Updating an existing live copy: upload the new files, keep the `data` folder as it is, press Reload.
  The database upgrades itself on start.


## Subscription, UPI payment and notices (prototype, all free)

**Shop subscription.** A shop is shown to customers only while it is paid. The shopkeeper pays the app owner's UPI ID,
types the 12-digit UPI reference, and the owner approves it at `/admin` (admin key required). Approval gives 30 days.
Existing shops get 30 free days when the app upgrades. Check the reference in your own bank/UPI app **before** approving.

| Variable | Meaning | Default |
|---|---|---|
| `NK_SUB_REQUIRED` | `1` = shops must pay, `0` = off (demo) | `1` |
| `NK_SUB_PRICE` | price in rupees | `99` |
| `NK_SUB_DAYS` | days per payment | `30` |
| `NK_PLATFORM_UPI` | YOUR UPI id that receives subscriptions | empty (set it) |
| `NK_ADMIN_KEY` | secret key for `/admin` | empty (admin off) |
| `NK_DEMO_PAY` | `1` = demo: subscription and UPI payments are approved at once, with a yellow Demo banner | `0` |

**Customer UPI payment.** The customer pays the shop's own UPI ID and types the 12-digit reference; the shop taps
*Mark as paid*. The app never holds money. A reference cannot be used twice in one shop.

**Notices (in-app, red dot).** Shop: new order, customer paid, subscription decision. Customer: bill ready, order ready
(pickup/delivery), payment confirmed. Refresh every 30 s. Not phone push (needs paid hosting).

**Prices.** The shopkeeper sets "Your price" per vegetable; customers see it as "Shop price", then the real price after billing.

Tests: `python -m tests.test_flow`, `python -m tests.test_new`, `python -m tests.test_pay`.
