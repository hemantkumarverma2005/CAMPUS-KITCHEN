# Campus Kitchen (Campus Nights API)

A lightweight, zero-dependency Python backend prototype for scheduled hostel food delivery (**Waves**), **One Trip, Many Kitchens** batching, and **Wave Captain** gate handovers. Built strictly with the Python standard library and SQLite (WAL mode).

## Core Features

- **Scheduled Waves:** Admins create hostel Waves with a capacity limit and Unix epoch cutoff time. Waves automatically lock once the cutoff passes (lazy evaluation with no background threads to leak).
- **One Trip, Many Kitchens:** Locking a Wave groups orders by market into a single trip per market with per-kitchen pickup stops. Orders support up to **5 kitchens** per student.
- **Wave Captain Handover:** Every order generates a unique 6-character pickup code. Captains verify the code at the hostel gate using constant-time comparison (`hmac.compare_digest`). Handover and lock operations are idempotent.
- **Unit Economics:** Calculates GMV, commission + wave fee revenue, delivery cost, and net profit per order (all money stored and computed in integer paise).
- **Production-Minded Safeguards:**
  - `BEGIN IMMEDIATE` SQLite transactions prevent capacity and lock race conditions.
  - Role-based API key authentication (`X-API-Key`) for `admin`, `captain`, and `student` roles.
  - Strict input validation, consistent JSON error responses, 10-second request timeouts, and zero internal stack-trace leakage.
  - Built-in CORS headers and a standalone `demo.html` visual tester.

## Project Structure

```text
CAMPUS-KITCHEN/
├── server.py      # Zero-dependency HTTP API + SQLite schema & handlers
├── test_api.py    # 8 integration tests (auth, races, auto-lock, economics)
├── demo.html      # Browser-based visual API tester
└── README.md      # Project documentation
```

## Quick Start

### 1. Set Role API Keys (16+ characters each) & Run Server

**PowerShell (Windows):**
```powershell
$env:ADMIN_KEY="YOUR_ADMIN_KEY_MIN_16_CHARS"
$env:CAPTAIN_KEY="YOUR_CAPTAIN_KEY_MIN_16_CHARS"
$env:STUDENT_KEY="YOUR_STUDENT_KEY_MIN_16_CHARS"
python server.py
```

**Bash / WSL / macOS / Linux:**
```bash
ADMIN_KEY="YOUR_ADMIN_KEY_MIN_16_CHARS" \
CAPTAIN_KEY="YOUR_CAPTAIN_KEY_MIN_16_CHARS" \
STUDENT_KEY="YOUR_STUDENT_KEY_MIN_16_CHARS" \
python server.py
```

The server listens on `http://127.0.0.1:8080` by default (configurable via `HOST`, `PORT`, and `CN_DB` environment variables).

- Open `http://127.0.0.1:8080/` in your browser for the built-in endpoint reference.
- Open `demo.html` directly in your browser to test all endpoints visually.

### 2. Run Integration Tests

```bash
python -m unittest -v
```

Covers authentication/RBAC, public landing page, strict input validation, multi-kitchen trip grouping, idempotent orders, a 10-thread capacity race condition, cutoff auto-locking, handover verification, and economics math.

## API Endpoints

Pass your role key in the `X-API-Key` header for all routes except `/` (and `/doc`, `/docs`).

| Method | Endpoint | Allowed Roles | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | Public | HTML API overview and status page |
| `POST` | `/kitchens` | `admin` | Register a kitchen (`name`, `market`) |
| `POST` | `/waves` | `admin` | Create a Wave (`hostel`, `capacity`, `cutoff` epoch) |
| `GET` | `/waves/{id}` | `admin`, `captain`, `student` | Read Wave status and order count (triggers lazy auto-lock) |
| `POST` | `/waves/{id}/orders` | `student`, `admin` | Place an order (max 5 kitchens, 1 order per student per Wave) |
| `POST` | `/waves/{id}/lock` | `admin` | Lock a Wave and generate market trips (idempotent) |
| `GET` | `/waves/{id}/trips` | `admin`, `captain` | View grouped trips and kitchen pickup stops |
| `POST` | `/orders/{id}/handover` | `captain`, `admin` | Hand over an order using its 6-character `code` |
| `GET` | `/waves/{id}/economics` | `admin` | View GMV, revenue, delivery cost, and net profit in paise |

## Example Payloads

**1. Create Kitchen (`POST /kitchens`)** — *Admin key*
```json
{
  "name": "Night Bites",
  "market": "Central"
}
```

**2. Create Wave (`POST /waves`)** — *Admin key* (`cutoff` is a Unix epoch timestamp in seconds within the next 7 days)
```json
{
  "hostel": "H1",
  "capacity": 10,
  "cutoff": 1797672000
}
```

**3. Place Order (`POST /waves/1/orders`)** — *Student key* (money is in integer paise; `10000` = ₹100)
```json
{
  "student_id": "S101",
  "items": [
    {
      "kitchen_id": 1,
      "name": "Rolls",
      "price_paise": 10000,
      "qty": 2
    }
  ]
}
```

**4. Handover Order (`POST /orders/1/handover`)** — *Captain key*
```json
{
  "code": "a1b2c3"
}
```

## Notes & Assumptions

- Economics constants (`COMMISSION_BP = 2000`, `WAVE_FEE = 1000`, `TRIP_COST = 15000`) at the top of `server.py` are placeholder assumptions—update them with real unit-economics figures.
- Students currently share one role key and supply their own `student_id`; a production deployment should replace this with per-user authentication.
- There is no payment gateway, live rider dispatch, or tracking integration yet—trips represent batched pickup plans.
- `Access-Control-Allow-Origin: *` is enabled in `server.py` for convenient local testing with `demo.html`. Restrict or remove it before deploying publicly.
