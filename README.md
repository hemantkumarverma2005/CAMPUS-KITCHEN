# Campus Nights (`CAMPUS-KITCHEN`)

**Scheduled late-night hostel food delivery powered by dynamic wave pricing, multi-kitchen batching, and prep-time sync.**

[![Live Demo](https://img.shields.io/badge/Live_Demo-campus--nights.onrender.com-46E3B7?style=for-the-badge&logo=render&logoColor=white)](https://campus-nights.onrender.com/)
[![GitHub Repo](https://img.shields.io/badge/GitHub-CAMPUS--KITCHEN-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/hemantkumarverma2005/CAMPUS-KITCHEN)
[![Python](https://img.shields.io/badge/Python-3.x_(Zero_Dependencies)-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/Tests-24_Passing-2EA043?style=for-the-badge)](https://github.com/hemantkumarverma2005/CAMPUS-KITCHEN#tests)

Built for **Swiggy Food for Thought 2.0** by **Madhav Preeth, Geetansh Vikram, and Hemant Verma** (NIT Silchar).

> **Prototype Notice:** This is a **simulated prototype** built for hackathon evaluation. No real orders or real payments are processed. Swiggy MCP calls are mocked locally (see `mcp_sim.py`), and all money and distance figures in `econ.py` are labeled **placeholders**.

---

## Live Deployment & Judge Quick Start

- **Live App:** [https://campus-nights.onrender.com/](https://campus-nights.onrender.com/)
- **API Docs (Live):** [https://campus-nights.onrender.com/docs](https://campus-nights.onrender.com/docs)
- **Source Code:** [https://github.com/hemantkumarverma2005/CAMPUS-KITCHEN](https://github.com/hemantkumarverma2005/CAMPUS-KITCHEN)

> **Render Free Tier Note:** The first request after ~15 minutes of inactivity may take **30–60 seconds** to wake up. SQLite storage resets on service restarts/redeploys, and `CN_DEMO=1` automatically re-seeds the demo state cleanly.

### Demo Logins (`CN_DEMO=1`)
| Role | Username | Password | What to Try |
| :--- | :--- | :--- | :--- |
| **Student** | `student` | `student123` | Browse open waves, place an order (up to 3 kitchens), check **Birthday Drop** split-pay & **Club events** GST invoice. |
| **Captain** | `captain` | `captain123` | View batched trip schedule & prep-time sync, hand over orders with pickup codes, tick **"late or cold"** for ₹20 quality credit. |
| **Admin** | `admin` | *(set `ADMIN_PASSWORD`, or check printed log on first start)* | Lock waves, inspect **Numbers** (wave vs. status quo), tweak sliders in **Economics lab** (`Deck base case` preset), view **Brand scorecard**. |

Pre-seeded demo state loads **3 kitchens**, **3 night slots for hostel H1** (`10:30 PM`, `11:45 PM Birthday Drop`, `1:15 AM`, each locking 40 min earlier with `9`, `8`, and `5` existing orders), plus yesterday's delivered slot with ratings.

---

## The Problem & Our Solution

Late-night hostel deliveries are expensive and inefficient when every student orders individually on a separate rider. **Campus Nights** introduces scheduled **Waves**:
- Students join a shared night slot (*Wave*) and order from **up to 3 kitchens**.
- **One rider loop** collects every bag at lock time instead of dispatching one rider per order.
- As more orders join the wave, the **fee drops for everyone** (`₹30 → ₹10`), with automatic refunds of the difference at lock.
- A **Wave Captain** handles final gate handovers using unique pickup codes.

---

## Key Features & Evaluation Highlights

### 1. Core Delivery & Economics Engine
- **Dynamic Wave Pricing:** Fee ladder of `₹30 / ₹25 / ₹20 / ₹15 / ₹10` at `0 / 3 / 5 / 8 / 10` orders. Students pay today's live tier; at lock everyone settles at the **final (lowest) fee** and is refunded the difference. Fees only go down.
- **Minimum Wave Protection:** Slots with fewer than **5 orders** are cancelled at lock with full refunds—no rider is dispatched.
- **One Rider Loop:** Builds a single route across all kitchens (nearest market first) and compares km & rider cost against the status quo (one rider per order).
- **Prep-Time Sync:** Staggers kitchen start times based on each kitchen's prep time so all bags finish together.
- **Volume Guarantee:** Automatically tops up kitchens whose wave sales fall below the guarantee threshold (tracked as a cost).
- **Quality Credit:** Captains can mark *"late or cold"* at handover to instantly credit the student **₹20**.

### 2. Multi-Workflow Campus Experience
- **Simulated Checkout:** Itemized fee breakdown, bundling savings, and simulated UPI / wallet payment step.
- **Birthday Drop:** Special birthday slots featuring Instamart add-ons (simulated `search_products`) and split-payment plans with per-friend paid/unpaid tracking.
- **Menu Beta & Brand Scorecard:** Beta items are badged, students rate kitchens post-delivery, and admins track performance in the **Brand scorecard** tab.
- **Campus Org (*Club events*):** Dinner planning with simulated Dineout search/slot availability and a printable sample GST invoice.
- **Admin Economics Lab:** Interactive sliders (`POST /simulate`) with **App default** and **Deck base case** presets to stress-test wave vs. status-quo unit economics alongside slot, kitchen, and captain management.

---

## Swiggy MCP Integration: Real vs. Simulated

Nothing is sent to Swiggy. The server records what it *would* send using real tool names in a live **MCP log** (button in the top bar):
- **`EXISTING`** — Real tool names from Swiggy's Builders Club MCP ([docs](https://mcp.swiggy.com/builders/docs/) overview lists Food: 20, Instamart: 16, Dineout: 11, Scenes: 15 — 62 total). This prototype simulates **13 of them** (`7` Food, `3` Instamart, `3` Dineout) locally in `mcp_sim.py`.
- **`PROPOSED`** — **12** new Campus Nights primitives not offered by Swiggy MCP today (`wave.*`, `trip.bundle`, `prep.sync`, `kitchen.guarantee`, `gate.handover`, `quality.credit`, `menu.beta_rate`, `split.pay`, `org.invoice`).

**Real-Server v1 Constraints Accounted For:**
- A Swiggy Food cart holds **one restaurant** (changing the restaurant flushes the cart)
- Builders Club v1 defaults to **cash-on-delivery**
- Carts are **capped at ₹1,000**
- Order cancellation is handled through Swiggy customer care, not a tool

---

## Architecture & Security

- **Zero Dependencies:** Built purely on the **Python standard library + SQLite**. The same server serves both the REST API and the vanilla HTML/CSS/JS frontend (`web/`).
- **Password & Session Security:** `PBKDF2-SHA256` with per-user salts; random bearer tokens stored hashed with 12-hour expiry.
- **Brute-Force Protection:** Login throttled to 5 failed attempts per `ID+IP` = 1-minute lock.
- **Server-Side Integrity:** Student identity is derived strictly from the session (never the request body); all item, add-on, and fee prices are computed server-side in integer paise.
- **Constant-Time Verification:** Pickup codes are unique per slot and compared with `hmac.compare_digest`.
- **Safe Migrations & Seed Hygiene:** Older SQLite DBs auto-upgrade new columns on startup; seeded demo students have unusable password hashes (`"!"`) and cannot be logged into.

### Repository Structure
```text
server.py         # REST API, static file server, auth, migrations, CN_DEMO seeder
econ.py           # Pricing ladder, route distance, unit-economics model & lab presets
mcp_sim.py        # Simulated Swiggy MCP catalogue, JSON-RPC log & sample data
test_api.py       # 24 automated API, concurrency, security, migration & preset tests
web/              # Frontend SPA (index.html, css/app.css, js/*.js)
```

---

## API Reference

All endpoints speak JSON with `Authorization: Bearer <token>`. Money is in **integer paise**; times are **epoch seconds**. Full list available at `/docs`.

| Method | Path | Access |
| :--- | :--- | :--- |
| `POST` | `/auth/signup`, `/auth/login` | public |
| `POST` | `/auth/logout`, `GET /me` | any |
| `GET` | `/hostels` | public |
| `POST` | `/waves/{id}/quote` `{items, birthday?}` | student |
| `POST` | `/my/orders/{id}/rate`, `/my/orders/{id}/split/{n}/pay` | student |
| `POST` | `/mcp/instamart/search_products`, `/mcp/dineout/search_restaurants_dineout`, `/mcp/dineout/get_available_slots` | student |
| `POST` / `GET` | `/events`, `GET /events/{id}` (sample invoice) | student |
| `GET` | `/mcp/tools`, `/mcp/log` | any |
| `GET` | `/waves`, `/waves/{id}`, `/menu` | any (students see open slots only) |
| `POST` | `/waves/{id}/orders` `{items, payment:{method}, birthday?}` | student |
| `GET` | `/my/orders` | student |
| `GET` | `/waves/{id}/orders`, `/waves/{id}/trips` | captain, admin |
| `POST` | `/waves/{id}/handover` `{code, late?}` | captain, admin |
| `POST` | `/kitchens`, `/kitchens/{id}/items`, `/items/{id}/remove`, `/waves`, `/waves/{id}/lock`, `/staff` | admin |
| `GET` | `/waves/{id}/economics`, `/staff`, `/brand/scorecard` | admin |
| `POST` | `/simulate` (economics lab, optional `preset`: `default` \| `deck_base`) | admin |

---

## Run Locally

```bash
# macOS / Linux
CN_DEMO=1 python server.py

# Windows PowerShell
$env:CN_DEMO="1"; python server.py
```

Open **http://127.0.0.1:8080/** (API docs at `/docs`).

### Environment Variables
| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `CN_DEMO` | unset | Set `1` to seed kitchens, 3 active night slots, delivered history & demo accounts. |
| `ADMIN_USER` | `admin` | Admin login username created on first boot. |
| `ADMIN_PASSWORD` | random (printed once) | Admin password (8–72 chars). Set explicitly on Render/cloud hosts. |
| `HOST` | `127.0.0.1` | Bind address (use `0.0.0.0` on Render/cloud hosts). |
| `PORT` | `8080` | Server port (Render injects `PORT` automatically). |
| `CN_DB` | `campus.db` | Path to SQLite database file. |
| `CN_TZ_OFFSET_MIN` | `330` (IST) | Timezone offset in minutes for nightly slot generation. |
| `CORS_ORIGIN` | empty (same-origin) | Set only if hosting the UI on a separate origin. |
| `PYTHONUNBUFFERED` | unset | Set `1` on Render so startup logs flush immediately. |

---

## Tests

```bash
python -B -m unittest -v
```

Runs **24 automated tests** covering auth/roles, login throttling, wave pricing & final-fee refunds, minimum-wave cancellation, single-rider loop & prep sync, capacity concurrency races, auto-lock, quality credits, Birthday Drop, Menu Beta ratings & scorecard, Campus Org events & GST invoice, MCP log scoping, old-DB upgrades, demo seeding, and the `Deck base case` preset.

---

## Notes & Limitations

- Every money and distance figure in `econ.py` (commission, leakage, rider cost, distances, status-quo fee, guarantee, minimum wave, fee ladder) is a **placeholder**. Replace them with real survey/pilot data before quoting results externally.
- No real payment gateway or live GPS rider tracking. Stages (`Cooking → On the way`) are derived from the prep-time schedule.
- Older SQLite databases upgrade automatically when `server.py` starts.
- Live deployment runs on Render's free tier: build command `python --version`, start command `python server.py`, health check `/hostels`, env vars `HOST=0.0.0.0`, `CN_DEMO=1`, `CN_TZ_OFFSET_MIN=330`, `PYTHONUNBUFFERED=1`, and your own `ADMIN_PASSWORD`.
