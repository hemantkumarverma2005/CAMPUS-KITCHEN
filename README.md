# Campus Nights

Scheduled **late-night hostel food delivery**. Students join a night slot (a *Wave*), order from up to 3 kitchens, and **one rider loop** collects everything. The more students join, the lower the wave fee drops for everyone (₹30 → ₹10). A **Wave Captain** hands each order over at the gate using a pickup code.

> **This is a simulated prototype.** No real orders, no real payments. Swiggy MCP calls are mocked locally (see `mcp_sim.py`). All money and distance numbers in `econ.py` are **placeholders**.

Zero dependencies: Python standard library + SQLite. The web app is served by the same server.

## Run it

```bash
CN_DEMO=1 python server.py
```

Open **http://127.0.0.1:8080/**. The admin password is printed once in the terminal (or set `ADMIN_PASSWORD`, min 8 chars; `ADMIN_USER` defaults to `admin`).

Demo logins: `student` / `student123`, `captain` / `captain123`, `admin` / (printed). `CN_DEMO=1` loads three kitchens, three night slots for hostel H1 (10:30 PM, 11:45 PM Birthday Drop, 1:15 AM; each locks 40 min earlier) already holding 9, 8 and 5 orders, plus yesterday's delivered slot with ratings. Set `CN_TZ_OFFSET_MIN` if you are not in IST (default 330).

Other settings: `HOST`, `PORT`, `CN_DB`, `CORS_ORIGIN` (only if the UI is hosted on another origin).

## What it does

- **Wave pricing.** The fee ladder is ₹30 / ₹25 / ₹20 / ₹15 / ₹10 at 0 / 3 / 5 / 8 / 10 orders. You pay today's fee; when the slot locks everyone is settled at the **final** (lowest) fee and refunded the difference. Fees only go down.
- **Minimum wave.** Below 5 orders a slot is cancelled at lock and everyone is fully refunded. No rider is sent.
- **One rider loop.** At lock the server builds one route across every kitchen (nearest market first) and shows km and rider cost vs the status quo (each order on its own rider).
- **Prep-time sync.** Each kitchen has a prep time. Start times are staggered so every bag is ready together. Students and captains see the schedule.
- **Volume guarantee.** A kitchen whose wave sales fall under the guarantee is topped up (counted as a cost).
- **Quality credit.** The captain can tick "late or cold" at handover to credit the student ₹20.
- **Checkout.** Fee breakdown, bundling savings, and a *simulated* UPI / wallet payment step.
- **Birthday Drop** (birthday slots): Instamart add-ons (simulated `search_products`) and a split-payment plan with a paid / unpaid status per friend.
- **Menu Beta:** beta items are badged; students rate kitchens after delivery; Admin has a **Brand scorecard** tab.
- **Campus Org:** a *Club events* tab plans a dinner with simulated Dineout search and slots, then shows a printable sample GST invoice.
- **Admin:** slots (regular or birthday), per-slot trip view, **Numbers** (wave vs status quo), an **Economics lab** with sliders, kitchens (prep time, beta items), captains.

## Swiggy MCP: what is real and what is not

Nothing is sent to Swiggy. The server records what it *would* send, using real tool names, in a live **MCP log** (button in the top bar):

- `EXISTING` = a tool in Swiggy's Builders Club MCP (Food 14 tools, Instamart 13, Dineout 8). Simulated here.
- `PROPOSED` = a Campus Nights idea Swiggy MCP does not offer today (`wave.*`, `trip.bundle`, `prep.sync`, `kitchen.guarantee`, ...).

Constraints of the real servers that a production version must respect: a Food cart holds **one restaurant**, Builders Club v1 is **cash-on-delivery only**, carts are **capped at ₹1000**, and cancelling is done through Swiggy customer care, not a tool.

## Security notes

- Passwords: PBKDF2-SHA256 with per-user salt. Sessions: random bearer token, stored hashed, 12 h expiry.
- Login is throttled (5 wrong attempts per ID+IP = 1 minute lock).
- The student's identity comes from the session, never from the request body.
- Prices (items, add-ons, fees) are computed on the server, never taken from the client.
- Pickup codes are unique per slot and compared in constant time.
- Seeded demo students have an unusable password hash and cannot be logged into.

## API (all JSON, `Authorization: Bearer <token>`)

| Method | Path | Who |
|---|---|---|
| POST | `/auth/signup`, `/auth/login` | public |
| POST | `/auth/logout`, GET `/me` | any |
| GET | `/hostels` | public |
| POST | `/waves/{id}/quote` `{items, birthday?}` | student |
| POST | `/my/orders/{id}/rate`, `/my/orders/{id}/split/{n}/pay` | student |
| POST | `/mcp/instamart/search_products`, `/mcp/dineout/search_restaurants_dineout`, `/mcp/dineout/get_available_slots` | student |
| POST/GET | `/events`, GET `/events/{id}` (sample invoice) | student |
| GET | `/mcp/tools`, `/mcp/log` | any |
| GET | `/waves`, `/waves/{id}`, `/menu` | any (students see open slots only) |
| POST | `/waves/{id}/orders` `{items, payment:{method}, birthday?}` | student |
| GET | `/my/orders` | student |
| GET | `/waves/{id}/orders`, `/waves/{id}/trips` | captain, admin |
| POST | `/waves/{id}/handover` `{code}` | captain, admin |
| POST | `/kitchens`, `/kitchens/{id}/items`, `/items/{id}/remove`, `/waves`, `/waves/{id}/lock`, `/staff` | admin |
| GET | `/waves/{id}/economics`, `/staff`, `/brand/scorecard` | admin |
| POST | `/simulate` (economics lab) | admin |

Money is integer paise; times are epoch seconds. Full list at `/docs`.

## Tests

```bash
python -B -m unittest -v     # 23 API, concurrency, security, upgrade and demo-seed tests
```

## Notes

- Every number in `econ.py` (commission, leakage, rider cost, distances, status-quo fee, guarantee, minimum wave, fee ladder) is a **placeholder**. The UI labels them. Replace them with real data before quoting results.
- Older databases upgrade automatically (new columns are added on start).
- No payment gateway, no live rider tracking. Stages (Cooking → On the way) are derived from the prep schedule.
