# Naalai Kaikari (நாளை காய்கறி / कल की सब्ज़ी)

**A pre-order app for local vegetable shops.** Customers order vegetables a day ahead and choose pickup or home delivery.
The shopkeeper sees the total needed before going to the market, so buying is planned instead of guessed.

The app is an installable mobile web app (PWA) in **English, Tamil and Hindi**. It is a working prototype and has not yet
been used by real shops.

## Features

**Customer**
- Find nearby shops and order vegetables for tomorrow before the shop's cutoff time.
- Choose pickup (with a time slot) or delivery (fee depends on distance).
- Kilo items start at 100 g and go up in 50 g steps.
- Ask for a vegetable the shop does not list; the shop replies with a price and the customer says yes or no.
- Pay by cash, or by UPI (pay the shop's UPI ID and enter the 12-digit reference).
- Notices for: bill ready, order ready for pickup or delivery, payment confirmed.

**Shopkeeper**
- Add vegetables by typing a name once; the app fills the Tamil and Hindi names, so each customer sees their own language.
- Buying list with the total per vegetable and a suggested extra that learns from the shop's end-of-day notes.
- Enter prices, mark items unavailable, send bills, mark orders Ready and done.
- Settings: cutoff time, daily order limit, pickup slots, delivery fees, how long customers have to answer a quote.
- Notices for: new order, customer paid by UPI, subscription decision.

**Owner (admin)**
- A shop is shown to customers only while its subscription is paid.
- `/admin` page (protected by a secret key) lists pending subscription payments to approve or reject (30 days each).
- Optional demo mode approves payments at once, for presentations.

## Technology

Python, Flask, SQLite (WAL), JavaScript, HTML/CSS, PWA (service worker), Playwright for browser tests.
There is no build step and no paid service. Incoming data is checked by a small pure-Python validator (`app/schema.py`).

## Run it

```bash
pip install -r requirements.txt
python -m flask --app app.main run --host 0.0.0.0 --port 8000
```

Open http://localhost:8000. Demo data is created on first run (PIN for all: **1234**):

| Role | Mobile |
|------|--------|
| Customer | 9000000010 |
| Shopkeepers | 9000000001, 9000000002, 9000000003 |

## Settings (environment variables)

| Variable | Meaning | Default |
|----------|---------|---------|
| `NK_DB` | Path of the SQLite file | `data/naalai.db` |
| `NK_SEED` | `0` = do not create demo users and shops (use in production) | `1` |
| `NK_SUB_REQUIRED` | `1` = shops must pay a subscription to be shown | `1` |
| `NK_SUB_PRICE` / `NK_SUB_DAYS` | Subscription price (rupees) and length (days) | `99` / `30` |
| `NK_PLATFORM_UPI` | The owner's UPI ID that receives subscriptions | empty |
| `NK_ADMIN_KEY` | Secret key for `/admin` (admin is off if empty) | empty |
| `NK_DEMO_PAY` | `1` = demo mode: payments are approved at once | `0` |

Never put a real key or UPI ID in the code. Set them as environment variables on the server.

## Tests

```bash
python -m tests.test_flow
python -m tests.test_new
python -m tests.test_pay
```

They cover the order flow, billing, requests, slots and limits, subscription, UPI references and notices.

## Layout

```
app/main.py      Flask API (orders, billing, requests, subscription, notices)
app/db.py        database schema and automatic upgrade
app/schema.py    input validation
app/security.py  PIN hashing
app/seed.py      demo data
static/          the mobile app: index.html, admin.html, style.css, sw.js, manifest, icons
static/js/       i18n.js (3 languages) · core.js · customer.js · shop.js · app.js · admin.js
tests/           test_flow.py · test_new.py · test_pay.py
```

## Known limits and next steps

- The app never holds money. UPI payments are confirmed by a person checking the reference. Razorpay could confirm them automatically later.
- Notices appear inside the app and refresh every 30 seconds; phone push notifications are not included.
- Login is mobile number plus a 4-digit PIN, with no OTP and no PIN reset yet.
- SQLite fits a prototype; a real launch needs PostgreSQL, backups and paid hosting.
- Distance is estimated from straight-line distance, not a road route.
