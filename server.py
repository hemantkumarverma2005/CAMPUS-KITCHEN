"""Campus Nights: Waves (delivery slots), One Trip Many Kitchens, Wave Captain handover.
Stdlib only. Run:  python server.py        (set CN_DEMO=1 for a full demo with sample data)
Accounts + sessions: students sign up themselves, the admin creates captains.
Money is integer paise. The web app in ./web is served from the same origin at /.

SIMULATED PROTOTYPE: no real orders, no real payments. Swiggy MCP calls are mocked (see mcp_sim.py).
Pricing / route / economics model lives in econ.py. Every number there is a placeholder."""
import hashlib, hmac, json, logging, math, os, random, re, secrets, sqlite3, time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import econ, mcp_sim

DB_PATH = os.environ.get("CN_DB", "campus.db")
WEB_DIR = Path(__file__).resolve().parent / "web"
CORS_ORIGIN = os.environ.get("CORS_ORIGIN", "")      # empty = same-origin only
MAX_BODY = 65536
SESSION_TTL, PBKDF2_ITERS = 12 * 3600, 200_000
LOGIN_MAX_FAILS, LOGIN_LOCK_SECS = 5, 60
MIN_DROP_GAP = 600                                   # gate delivery must be at least 10 min after cut-off
USERNAME = re.compile(r"[A-Za-z0-9_.-]{3,40}")
FAILS = {}                                           # (ip, username) -> [fails, locked_until]
now = time.time                                      # patched in tests
log = logging.getLogger("campus")
PAY_METHODS = ("upi", "wallet")
WAVE_KINDS = ("regular", "birthday")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  role TEXT NOT NULL, hostel TEXT, pw_hash TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
  expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS kitchens(id INTEGER PRIMARY KEY, name TEXT NOT NULL, market TEXT NOT NULL,
  prep_minutes INTEGER NOT NULL DEFAULT 15);
CREATE TABLE IF NOT EXISTS menu_items(id INTEGER PRIMARY KEY, kitchen_id INTEGER NOT NULL REFERENCES kitchens(id),
  name TEXT NOT NULL, price INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1, beta INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS waves(id INTEGER PRIMARY KEY, hostel TEXT NOT NULL, cutoff REAL NOT NULL,
  capacity INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open', drop_at REAL, locked_at REAL,
  kind TEXT NOT NULL DEFAULT 'regular');
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, wave_id INTEGER NOT NULL REFERENCES waves(id),
  student_id TEXT NOT NULL, req_hash TEXT NOT NULL, total INTEGER NOT NULL, code TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'placed', fee INTEGER NOT NULL DEFAULT 0, fee_final INTEGER,
  credit INTEGER NOT NULL DEFAULT 0, addons INTEGER NOT NULL DEFAULT 0, pay_method TEXT, pay_ref TEXT,
  UNIQUE(wave_id, student_id));
CREATE TABLE IF NOT EXISTS order_items(order_id INTEGER NOT NULL REFERENCES orders(id),
  kitchen_id INTEGER NOT NULL REFERENCES kitchens(id), name TEXT NOT NULL, price INTEGER NOT NULL, qty INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS trips(id INTEGER PRIMARY KEY, wave_id INTEGER NOT NULL REFERENCES waves(id),
  market TEXT NOT NULL, UNIQUE(wave_id, market));
CREATE TABLE IF NOT EXISTS trip_stops(trip_id INTEGER NOT NULL REFERENCES trips(id),
  kitchen_id INTEGER NOT NULL REFERENCES kitchens(id), item_count INTEGER NOT NULL, ord INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(trip_id, kitchen_id));
CREATE TABLE IF NOT EXISTS order_addons(order_id INTEGER NOT NULL REFERENCES orders(id), sku TEXT NOT NULL,
  name TEXT NOT NULL, price INTEGER NOT NULL, qty INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS birthday_drops(order_id INTEGER PRIMARY KEY REFERENCES orders(id),
  celebrant TEXT NOT NULL, message TEXT NOT NULL DEFAULT '', split_n INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS split_shares(order_id INTEGER NOT NULL REFERENCES orders(id), idx INTEGER NOT NULL,
  paid INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(order_id, idx));
CREATE TABLE IF NOT EXISTS ratings(order_id INTEGER NOT NULL REFERENCES orders(id),
  kitchen_id INTEGER NOT NULL REFERENCES kitchens(id), stars INTEGER NOT NULL, comment TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL, PRIMARY KEY(order_id, kitchen_id));
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, owner TEXT NOT NULL, club TEXT NOT NULL, venue_id TEXT NOT NULL,
  venue TEXT NOT NULL, day TEXT NOT NULL, slot TEXT NOT NULL, party INTEGER NOT NULL, per_head INTEGER NOT NULL,
  booking_ref TEXT NOT NULL, created REAL NOT NULL);
""" + mcp_sim.MCP_SCHEMA

# columns added after the first release: older databases are upgraded in place
MIGRATIONS = [("waves", "drop_at", "REAL"), ("waves", "locked_at", "REAL"),
              ("waves", "kind", "TEXT NOT NULL DEFAULT 'regular'"),
              ("kitchens", "prep_minutes", "INTEGER NOT NULL DEFAULT 15"),
              ("menu_items", "beta", "INTEGER NOT NULL DEFAULT 0"),
              ("orders", "fee", "INTEGER NOT NULL DEFAULT 0"), ("orders", "fee_final", "INTEGER"),
              ("orders", "credit", "INTEGER NOT NULL DEFAULT 0"), ("orders", "addons", "INTEGER NOT NULL DEFAULT 0"),
              ("orders", "pay_method", "TEXT"), ("orders", "pay_ref", "TEXT"),
              ("trip_stops", "ord", "INTEGER NOT NULL DEFAULT 0")]


class ApiError(Exception):
    def __init__(self, status, code, msg):
        self.status, self.code, self.msg = status, code, msg


def db():
    c = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA journal_mode=WAL")
    return c


def init_db():
    c = db()
    try:
        c.executescript(SCHEMA)
        for table, col, ddl in MIGRATIONS:
            if col not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    finally:
        c.close()


@contextmanager
def txn(c):
    c.execute("BEGIN IMMEDIATE")              # serialises writers: no capacity/lock races
    try:
        yield
    except BaseException:
        c.execute("ROLLBACK")
        raise
    else:
        c.execute("COMMIT")


def need_int(v, name, lo, hi):
    if type(v) is not int or not lo <= v <= hi:
        raise ApiError(422, "invalid_field", f"{name} must be a whole number between {lo} and {hi}")
    return v


def need_str(v, name, maxlen, rx=None, hint=None):
    if not isinstance(v, str) or not 1 <= len(v.strip()) <= maxlen or (rx and not rx.fullmatch(v.strip())):
        raise ApiError(422, "invalid_field", hint or f"{name} is required (max {maxlen} characters)")
    return v.strip()


def need_pw(v):
    if not isinstance(v, str) or not 8 <= len(v) <= 72:
        raise ApiError(422, "weak_password", "Password must be 8 to 72 characters.")
    return v


def mlog(c, u, tool, args, data, wave_id=None, dedupe=0):
    """Record a SIMULATED Swiggy MCP / Campus Nights tool call (see mcp_sim.py)."""
    mcp_sim.log_call(c, now(), u, tool, args, data, wave_id, dedupe)


# ---- passwords, sessions, throttling ----
def hash_pw(pw):
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, PBKDF2_ITERS)
    return f"pbkdf2${PBKDF2_ITERS}${salt.hex()}${h.hex()}"


def check_pw(pw, stored):
    try:
        _, it, salt, h = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(it))
    except ValueError:
        return False
    return hmac.compare_digest(calc.hex(), h)


_dummy = []


def dummy_hash():                                  # so unknown users cost the same time as wrong passwords
    if not _dummy:
        _dummy.append(hash_pw("not-a-real-password"))
    return _dummy[0]


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def new_session(c, uid):
    tok = secrets.token_urlsafe(32)
    c.execute("DELETE FROM sessions WHERE expires<?", (now(),))
    c.execute("INSERT INTO sessions VALUES(?,?,?)", (sha(tok), uid, now() + SESSION_TTL))
    return tok


def user_json(u):
    return {"id": u["id"], "username": u["username"], "name": u["name"], "role": u["role"], "hostel": u["hostel"]}


def throttle_check(key):
    f = FAILS.get(key)
    if f and f[1] > now():
        raise ApiError(429, "too_many_attempts", "Too many wrong attempts. Please wait a minute and try again.")


def throttle_fail(key):
    if len(FAILS) > 10000:
        FAILS.clear()
    f = FAILS.setdefault(key, [0, 0])
    f[0] += 1
    if f[0] >= LOGIN_MAX_FAILS:
        f[0], f[1] = 0, now() + LOGIN_LOCK_SECS


# ---- waves ----
def get_wave(c, wid):
    w = c.execute("SELECT * FROM waves WHERE id=?", (wid,)).fetchone()
    if not w:
        raise ApiError(404, "not_found", "slot not found")
    return w


def live_orders(c, wid):
    return c.execute("SELECT COUNT(*) FROM orders WHERE wave_id=? AND status!='cancelled'", (wid,)).fetchone()[0]


def wave_json(c, w):
    n, done = c.execute("SELECT COUNT(*), COALESCE(SUM(status='handed_out'),0) FROM orders "
                        "WHERE wave_id=? AND status!='cancelled'", (w["id"],)).fetchone()
    return {"id": w["id"], "hostel": w["hostel"], "cutoff": w["cutoff"], "drop_at": w["drop_at"] or w["cutoff"],
            "capacity": w["capacity"], "status": w["status"], "kind": w["kind"], "orders": n, "handed_out": done,
            "seats_left": max(0, w["capacity"] - n), "min_orders": econ.MIN_WAVE_ORDERS,
            "fee_now_paise": econ.wave_fee(n), "fee_if_join_paise": econ.wave_fee(n + 1),
            "next_tier": econ.next_tier(n), "tiers": [{"at": a, "fee_paise": f} for a, f in econ.FEE_TIERS]}


def lock_wave(c, wid):
    """Idempotent. Below the minimum size the wave is cancelled and refunded. Otherwise it freezes the fee for
    everyone, builds ONE rider loop across every kitchen and syncs kitchen start times."""
    with txn(c):
        w = get_wave(c, wid)
        if w["status"] == "open":
            at = min(now(), w["cutoff"])                  # an auto-lock after the cut-off counts from the cut-off
            n = live_orders(c, wid)
            if 0 < n < econ.MIN_WAVE_ORDERS:
                c.execute("UPDATE orders SET status='cancelled', fee_final=0 WHERE wave_id=?", (wid,))
                c.execute("UPDATE waves SET status='cancelled', locked_at=? WHERE id=?", (at, wid))
                mlog(c, None, "wave.fallback", {"wave_id": wid, "orders": n, "minimum": econ.MIN_WAVE_ORDERS},
                     {"action": "cancelled", "refund": "full", "riders_sent": 0}, wid)
            else:
                fee = econ.wave_fee(n)
                c.execute("UPDATE orders SET fee_final=? WHERE wave_id=? AND status!='cancelled'", (fee, wid))
                c.execute("UPDATE waves SET status='locked', locked_at=? WHERE id=?", (at, wid))
                mlog(c, None, "wave.lock", {"wave_id": wid}, {"orders": n, "final_fee_paise": fee}, wid)
                if n:
                    build_trip(c, wid, n, fee)
    return get_wave(c, wid)


def build_trip(c, wid, n, fee):
    stops = c.execute("SELECT k.id, k.name, k.market, k.prep_minutes, SUM(i.qty) items, SUM(i.price*i.qty) food "
                      "FROM order_items i JOIN orders o ON o.id=i.order_id JOIN kitchens k ON k.id=i.kitchen_id "
                      "WHERE o.wave_id=? AND o.status!='cancelled' GROUP BY k.id", (wid,)).fetchall()
    stops = sorted(stops, key=lambda s: (econ.market_km(s["market"]), s["market"], s["name"]))
    markets, order = {}, []
    for s in stops:
        markets[s["market"]] = markets.get(s["market"], 0) + 1
        if s["market"] not in order:
            order.append(s["market"])
    tid = c.execute("INSERT INTO trips(wave_id, market) VALUES(?,?)", (wid, " → ".join(order))).lastrowid
    c.executemany("INSERT INTO trip_stops(trip_id, kitchen_id, item_count, ord) VALUES(?,?,?,?)",
                  [(tid, s["id"], s["items"], i) for i, s in enumerate(stops)])
    loop, riders = econ.route_km(markets), econ.riders_needed(n)
    mlog(c, None, "trip.bundle", {"wave_id": wid, "kitchens": [s["name"] for s in stops]},
         {"riders": riders, "route": order, "loop_km": loop}, wid)
    mx = max(s["prep_minutes"] for s in stops)
    mlog(c, None, "prep.sync", {"wave_id": wid, "prep_minutes": {s["name"]: s["prep_minutes"] for s in stops}},
         {"all_ready_after_min": mx, "start_offsets_min": {s["name"]: mx - s["prep_minutes"] for s in stops}}, wid)
    low = {s["name"]: max(0, econ.KITCHEN_GUARANTEE - s["food"]) for s in stops if s["food"] < econ.KITCHEN_GUARANTEE}
    if low:
        mlog(c, None, "kitchen.guarantee", {"wave_id": wid, "guarantee_paise": econ.KITCHEN_GUARANTEE},
             {"topup_paise": low}, wid)
    for s in stops:                                        # one consolidated order per kitchen, like real Swiggy carts
        qty = c.execute("SELECT SUM(qty) FROM order_items i JOIN orders o ON o.id=i.order_id "
                        "WHERE o.wave_id=? AND i.kitchen_id=? AND o.status!='cancelled'", (wid, s["id"])).fetchone()[0]
        mlog(c, None, "place_food_order", {"restaurantId": s["id"], "paymentMethod": "COD", "note": f"Campus Nights wave {wid}"},
             {"status": "SIMULATED, not sent to Swiggy", "items": qty, "food_paise": s["food"]}, wid)
    if c.execute("SELECT 1 FROM order_addons a JOIN orders o ON o.id=a.order_id WHERE o.wave_id=? AND o.status!='cancelled'",
                 (wid,)).fetchone():
        mlog(c, None, "checkout", {"wave_id": wid}, {"status": "SIMULATED Instamart checkout for Birthday Drop add-ons"}, wid)


def settle(c, wid):
    """Lazy auto-lock once cutoff passes (no background thread to leak)."""
    w = get_wave(c, wid)
    return lock_wave(c, wid) if w["status"] == "open" and now() >= w["cutoff"] else w


def settle_all(c):
    for r in c.execute("SELECT id FROM waves WHERE status='open' AND cutoff<=?", (now(),)).fetchall():
        lock_wave(c, r["id"])


def wave_sync(c, w):
    """(all-ready time, {kitchen_id: prep_minutes}) for a locked wave, or (None, {})."""
    rows = c.execute("SELECT k.id, k.prep_minutes FROM trip_stops s JOIN trips t ON t.id=s.trip_id "
                     "JOIN kitchens k ON k.id=s.kitchen_id WHERE t.wave_id=?", (w["id"],)).fetchall()
    if not rows:
        return None, {}
    return (w["locked_at"] or w["cutoff"]) + max(r["prep_minutes"] for r in rows) * 60, {r["id"]: r["prep_minutes"] for r in rows}


def wave_stats(c, wid):
    rows = c.execute("SELECT o.id oid, i.kitchen_id kid, k.market, SUM(i.price*i.qty) food FROM order_items i "
                     "JOIN orders o ON o.id=i.order_id JOIN kitchens k ON k.id=i.kitchen_id "
                     "WHERE o.wave_id=? AND o.status!='cancelled' GROUP BY o.id, i.kitchen_id", (wid,)).fetchall()
    kitchens, per = {}, {}
    for r in rows:
        m, f = kitchens.get(r["kid"], (r["market"], 0))
        kitchens[r["kid"]] = (m, f + r["food"])
        d = per.setdefault(r["oid"], {})
        d[r["market"]] = d.get(r["market"], 0) + 1
    n, gmv, ff, cr = c.execute("SELECT COUNT(*), COALESCE(SUM(total),0), SUM(fee_final), COALESCE(SUM(credit),0) "
                               "FROM orders WHERE wave_id=? AND status!='cancelled'", (wid,)).fetchone()
    fees = ff if ff is not None else n * econ.wave_fee(n)
    return n, gmv, fees, cr, kitchens, list(per.values())


# ---- handlers: fn(conn, body, user, *path_groups) -> (status, json) ----
def signup(c, b, u):
    name = need_str(b.get("name"), "name", 60, hint="Please enter your name.")
    un = need_str(b.get("username"), "username", 40, USERNAME,
                  "Student ID must be 3 to 40 letters, digits, dots, dashes or underscores.").lower()
    hostel = need_str(b.get("hostel"), "hostel", 60, hint="Please enter your hostel.")
    pw = need_pw(b.get("password"))
    try:
        cur = c.execute("INSERT INTO users(username,name,role,hostel,pw_hash,created) VALUES(?,?,?,?,?,?)",
                        (un, name, "student", hostel, hash_pw(pw), now()))
    except sqlite3.IntegrityError:
        raise ApiError(409, "username_taken", "That Student ID is already registered. Try logging in.")
    row = c.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
    return 201, {"token": new_session(c, row["id"]), "user": user_json(row)}


def login(c, b, u):
    un, pw = b.get("username"), b.get("password")
    if not isinstance(un, str) or not isinstance(pw, str) or not un.strip() or not pw:
        raise ApiError(422, "invalid_field", "Enter your ID and password.")
    un, key = un.strip().lower(), (b.get("_ip"), un.strip().lower())
    throttle_check(key)
    row = c.execute("SELECT * FROM users WHERE username=?", (un,)).fetchone()
    ok = check_pw(pw, row["pw_hash"] if row else dummy_hash())
    if not row or not ok:
        throttle_fail(key)
        raise ApiError(401, "bad_login", "Wrong ID or password.")
    FAILS.pop(key, None)
    return 200, {"token": new_session(c, row["id"]), "user": user_json(row)}


def logout(c, b, u):
    c.execute("DELETE FROM sessions WHERE token_hash=?", (u["token_hash"],))
    return 200, {"ok": True}


def me(c, b, u):
    return 200, {"user": user_json(u)}


def hostels(c, b, u):
    rows = c.execute("SELECT hostel FROM waves UNION SELECT hostel FROM users WHERE hostel IS NOT NULL "
                     "ORDER BY 1 LIMIT 100").fetchall()
    return 200, {"hostels": [r[0] for r in rows]}


def create_captain(c, b, u):
    name = need_str(b.get("name"), "name", 60, hint="Enter the captain's name.")
    un = need_str(b.get("username"), "username", 40, USERNAME,
                  "Username must be 3 to 40 letters, digits, dots, dashes or underscores.").lower()
    pw = need_pw(b.get("password"))
    try:
        cur = c.execute("INSERT INTO users(username,name,role,hostel,pw_hash,created) VALUES(?,?,?,?,?,?)",
                        (un, name, "captain", None, hash_pw(pw), now()))
    except sqlite3.IntegrityError:
        raise ApiError(409, "username_taken", "That username is taken.")
    return 201, {"id": cur.lastrowid, "username": un, "name": name, "role": "captain"}


def list_staff(c, b, u):
    rows = c.execute("SELECT id, username, name, role FROM users WHERE role!='student' ORDER BY role, id").fetchall()
    n = c.execute("SELECT COUNT(*) FROM users WHERE role='student'").fetchone()[0]
    return 200, {"staff": [dict(r) for r in rows], "students": n}


def create_kitchen(c, b, u):
    name, market = need_str(b.get("name"), "name", 80), need_str(b.get("market"), "market", 60)
    prep = need_int(b.get("prep_minutes", 15), "prep time", 1, 120)
    cur = c.execute("INSERT INTO kitchens(name, market, prep_minutes) VALUES(?,?,?)", (name, market, prep))
    return 201, {"id": cur.lastrowid, "name": name, "market": market, "prep_minutes": prep, "items": []}


def add_item(c, b, u, kid):
    if not c.execute("SELECT 1 FROM kitchens WHERE id=?", (int(kid),)).fetchone():
        raise ApiError(404, "not_found", "kitchen not found")
    name = need_str(b.get("name"), "name", 80, hint="Enter the item name.")
    price = need_int(b.get("price_paise"), "price", 1, 500000)
    beta = 1 if b.get("beta") is True else 0
    cur = c.execute("INSERT INTO menu_items(kitchen_id, name, price, beta) VALUES(?,?,?,?)", (int(kid), name, price, beta))
    return 201, {"id": cur.lastrowid, "name": name, "price_paise": price, "beta": bool(beta)}


def remove_item(c, b, u, iid):
    cur = c.execute("UPDATE menu_items SET active=0 WHERE id=?", (int(iid),))
    if not cur.rowcount:
        raise ApiError(404, "not_found", "item not found")
    return 200, {"ok": True}


def menu(c, b, u):
    out = []
    for k in c.execute("SELECT * FROM kitchens ORDER BY market, name").fetchall():
        items = [{"id": i["id"], "name": i["name"], "price_paise": i["price"], "beta": bool(i["beta"])} for i in
                 c.execute("SELECT * FROM menu_items WHERE kitchen_id=? AND active=1 ORDER BY id", (k["id"],))]
        if items or u["role"] == "admin":          # students never see an empty kitchen
            out.append({"id": k["id"], "name": k["name"], "market": k["market"], "prep_minutes": k["prep_minutes"],
                        "items": items})
    if u["role"] == "student":
        mlog(c, u, "get_addresses", {}, {"addresses": [{"addressId": "gate-" + (u["hostel"] or "hostel"), "label": "Hostel gate"}]},
             dedupe=30)
        mlog(c, u, "search_restaurants", {"addressId": "gate-" + (u["hostel"] or "hostel"), "query": ""},
             {"restaurants": [{"id": k["id"], "name": k["name"]} for k in out]}, dedupe=30)
        mlog(c, u, "get_restaurant_menu", {"restaurantId": [k["id"] for k in out]},
             {"kitchens": len(out), "items": sum(len(k["items"]) for k in out)}, dedupe=30)
    return 200, {"kitchens": out}


def create_wave(c, b, u):
    hostel = need_str(b.get("hostel"), "hostel", 60, hint="Enter the hostel name.")
    cutoff, drop = b.get("cutoff"), b.get("drop_at")
    if type(cutoff) not in (int, float) or not now() < cutoff <= now() + 7 * 86400:
        raise ApiError(422, "invalid_field", "Order-by time must be in the future and within 7 days.")
    if drop is None:
        drop = cutoff + econ.LOCK_MIN * 60
    if type(drop) not in (int, float) or not cutoff + MIN_DROP_GAP <= drop <= cutoff + 12 * 3600:
        raise ApiError(422, "invalid_field", "Delivery must be at least 10 minutes after the order-by time (and within 12 hours). "
                                             "Kitchens need that time to cook and the rider needs it to travel.")
    cap = need_int(b.get("capacity"), "seats", 1, 500)
    kind = b.get("kind", "regular")
    if kind not in WAVE_KINDS:
        raise ApiError(422, "invalid_field", "Slot type must be regular or birthday.")
    cur = c.execute("INSERT INTO waves(hostel, cutoff, capacity, drop_at, kind) VALUES(?,?,?,?,?)",
                    (hostel, cutoff, cap, drop, kind))
    return 201, wave_json(c, get_wave(c, cur.lastrowid))


def list_waves(c, b, u):
    settle_all(c)
    student = u["role"] == "student"
    rows = c.execute("SELECT * FROM waves WHERE status='open' ORDER BY cutoff").fetchall() if student else \
        c.execute("SELECT * FROM waves ORDER BY id DESC LIMIT 50").fetchall()
    out = []
    for w in rows:
        j = wave_json(c, w)
        if student:
            m = c.execute("SELECT id FROM orders WHERE wave_id=? AND student_id=? AND status!='cancelled'",
                          (w["id"], u["username"])).fetchone()
            j["my_order_id"] = m["id"] if m else None
        out.append(j)
    return 200, {"waves": out}


def read_wave(c, b, u, wid):
    return 200, wave_json(c, settle(c, int(wid)))


def do_lock(c, b, u, wid):
    return 200, wave_json(c, lock_wave(c, int(wid)))


# ---- ordering ----
def parse_items(b):
    items = b.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 40 or not all(isinstance(i, dict) for i in items):
        raise ApiError(422, "invalid_field", "Add at least one item to your order.")
    want = {}
    for i in items:
        iid = need_int(i.get("item_id"), "item_id", 1, 2**31 - 1)
        want[iid] = want.get(iid, 0) + need_int(i.get("qty"), "qty", 1, 20)
    if len(want) > 20 or any(q > 20 for q in want.values()):
        raise ApiError(422, "invalid_field", "Max 20 different items, and 20 of each.")
    return sorted(want.items())


def load_lines(c, lines):
    ids = [i for i, _ in lines]
    rows = c.execute(f"SELECT * FROM menu_items WHERE active=1 AND id IN ({','.join('?' * len(ids))})", ids).fetchall()
    if len(rows) != len(ids):
        raise ApiError(422, "item_unavailable", "Some items are no longer available. Please refresh the menu.")
    by = {r["id"]: r for r in rows}
    kids = {r["kitchen_id"] for r in rows}
    if len(kids) > econ.MAX_KITCHENS:
        raise ApiError(422, "too_many_kitchens", f"You can order from up to {econ.MAX_KITCHENS} kitchens. That is what one rider loop covers.")
    return by, sum(by[i]["price"] * q for i, q in lines), kids       # prices always come from the menu, never the client


def parse_birthday(w, b):
    """Optional Birthday Drop: Instamart add-ons + a split-payment plan. Only valid in a birthday slot."""
    bd = b.get("birthday")
    if bd is None:
        return None, [], 0
    if w["kind"] != "birthday":
        raise ApiError(422, "not_birthday_slot", "Birthday Drop is only available in the Birthday Drop slot.")
    if not isinstance(bd, dict):
        raise ApiError(422, "invalid_field", "Birthday details are invalid.")
    who = need_str(bd.get("celebrant"), "celebrant", 40, hint="Who is the birthday for?")
    msg = bd.get("message") if isinstance(bd.get("message"), str) else ""
    split = need_int(bd.get("split", 1), "split", 1, 6)
    adds = {}
    for a in bd.get("addons") or []:
        if not isinstance(a, dict) or a.get("sku") not in mcp_sim.INSTAMART_BY_SKU:
            raise ApiError(422, "invalid_field", "One of the add-ons is not available.")
        adds[a["sku"]] = adds.get(a["sku"], 0) + need_int(a.get("qty"), "add-on quantity", 1, 5)
    if len(adds) > 8:
        raise ApiError(422, "invalid_field", "Too many add-ons.")
    lines = [(mcp_sim.INSTAMART_BY_SKU[s], q) for s, q in sorted(adds.items())]
    return {"celebrant": who, "message": msg.strip()[:120], "split": split}, lines, sum(p["price_paise"] * q for p, q in lines)


def wave_markets(c, wid, extra_kids):
    ks = {r[0] for r in c.execute("SELECT DISTINCT i.kitchen_id FROM order_items i JOIN orders o ON o.id=i.order_id "
                                  "WHERE o.wave_id=? AND o.status!='cancelled'", (wid,))} | set(extra_kids)
    out = {}
    for r in c.execute(f"SELECT market FROM kitchens WHERE id IN ({','.join('?' * len(ks))})", list(ks)):
        out[r[0]] = out.get(r[0], 0) + 1
    return out


def quote(c, b, u, wid):
    """Fee breakdown + what bundling saves. Nothing is saved or charged here."""
    wid = int(wid)
    lines = parse_items(b)
    w = settle(c, wid)
    if w["status"] != "open":
        raise ApiError(409, "wave_closed", "This slot has closed.")
    by, food, kids = load_lines(c, lines)
    bd, _, addons = parse_birthday(w, b)
    n = live_orders(c, wid)
    fee = econ.wave_fee(n + 1)
    ks = c.execute(f"SELECT id, name, market, prep_minutes FROM kitchens WHERE id IN ({','.join('?' * len(kids))}) ORDER BY name",
                   list(kids)).fetchall()
    mine = {}
    for k in ks:
        mine[k["market"]] = mine.get(k["market"], 0) + 1
    solo = econ.route_km(mine)
    loop = econ.route_km(wave_markets(c, wid, kids))
    joiners = n + 1
    share = round(loop * econ.riders_needed(joiners) / joiners, 1)
    saved_rider = max(0, econ.rider_cost(solo) - round(econ.rider_cost(loop) * econ.riders_needed(joiners) / joiners))
    data = {"food_paise": food, "addons_paise": addons, "fee_paise": fee, "payable_paise": food + addons + fee,
            "orders": n, "joining_as": joiners, "next_tier": econ.next_tier(n + 1), "min_orders": econ.MIN_WAVE_ORDERS,
            "tiers": [{"at": a, "fee_paise": f} for a, f in econ.FEE_TIERS],
            "kitchens": [{"id": k["id"], "name": k["name"], "market": k["market"], "prep_minutes": k["prep_minutes"]} for k in ks],
            "trip": {"solo_km": solo, "loop_km": loop, "your_share_km": share, "km_saved": max(0, round(solo - share, 1)),
                     "km_saved_pct": round(100 * (solo - share) / solo) if solo and solo > share else 0,
                     "rider_cost_saved_paise": saved_rider, "riders": econ.riders_needed(joiners)},
            "status_quo_fee_paise": econ.STATUS_QUO_FEE, "fee_saved_paise": max(0, econ.STATUS_QUO_FEE - fee),
            "simulated_payment": True}
    mlog(c, u, "wave.fee_quote", {"wave_id": wid, "kitchens": len(kids)},
         {"fee_paise": fee, "payable_paise": data["payable_paise"], "joining_as": joiners}, wid, dedupe=8)
    return 200, data


def order_out(o, wid, replay=False):
    pay = o["total"] + o["addons"] + o["fee"]
    return {"order_id": o["id"], "code": o["code"], "total_paise": o["total"], "addons_paise": o["addons"],
            "fee_paise": o["fee"], "payable_paise": pay, "status": o["status"], "wave_id": wid,
            "pay_method": o["pay_method"], "pay_ref": o["pay_ref"], "simulated_payment": True}


def place_order(c, b, u, wid):
    wid = int(wid)
    lines = parse_items(b)
    pay = b.get("payment")
    method = pay.get("method", "upi") if isinstance(pay, dict) else "upi"
    if method not in PAY_METHODS:
        raise ApiError(422, "invalid_field", "Choose UPI or Wallet.")
    with txn(c):
        w = get_wave(c, wid)
        bd, addon_lines, addon_total = parse_birthday(w, b)
        h = hashlib.sha256(json.dumps([u["id"], lines, bd, [(p["sku"], q) for p, q in addon_lines]]).encode()).hexdigest()
        if w["status"] != "open" or now() >= w["cutoff"]:
            raise ApiError(409, "wave_closed", "This slot has closed.")
        ex = c.execute("SELECT * FROM orders WHERE wave_id=? AND student_id=?", (wid, u["username"])).fetchone()
        if ex:                                   # idempotent replay vs. second order
            if ex["req_hash"] == h:
                return 200, order_out(ex, wid, True)
            raise ApiError(409, "already_ordered", "You already have an order in this slot.")
        n = live_orders(c, wid)
        if n >= w["capacity"]:
            raise ApiError(409, "wave_full", "This slot is full.")
        by, total, kids = load_lines(c, lines)
        fee = econ.wave_fee(n + 1)               # you pay today's fee; at lock everyone is settled at the final (lower) fee
        while True:
            code = secrets.token_hex(3)
            if not c.execute("SELECT 1 FROM orders WHERE wave_id=? AND code=?", (wid, code)).fetchone():
                break
        ref = "SIM-" + secrets.token_hex(4).upper()
        cur = c.execute("INSERT INTO orders(wave_id, student_id, req_hash, total, code, fee, addons, pay_method, pay_ref) "
                        "VALUES(?,?,?,?,?,?,?,?,?)", (wid, u["username"], h, total, code, fee, addon_total, method, ref))
        oid = cur.lastrowid
        c.executemany("INSERT INTO order_items VALUES(?,?,?,?,?)",
                      [(oid, by[i]["kitchen_id"], by[i]["name"], by[i]["price"], q) for i, q in lines])
        if bd:
            c.execute("INSERT INTO birthday_drops VALUES(?,?,?,?)", (oid, bd["celebrant"], bd["message"], bd["split"]))
            c.executemany("INSERT INTO order_addons VALUES(?,?,?,?,?)", [(oid, p["sku"], p["name"], p["price_paise"], q) for p, q in addon_lines])
            c.executemany("INSERT INTO split_shares VALUES(?,?,?)", [(oid, i, 1 if i == 0 else 0) for i in range(bd["split"])])
        row = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    for kid in sorted(kids):                      # what a real integration would stage: one Swiggy cart per kitchen
        mlog(c, u, "update_food_cart", {"restaurantId": kid, "cartItems": [{"menu_item_id": i, "quantity": q} for i, q in lines
                                                                           if by[i]["kitchen_id"] == kid]},
             {"status": "staged (simulated), placed when the wave locks"}, wid)
    mlog(c, u, "get_payment_options", {}, {"availablePaymentMethods": ["UPI (simulated)", "Wallet (simulated)"],
                                           "note": "real Builders Club v1 is cash-on-delivery only"}, wid)
    if addon_lines:
        mlog(c, u, "update_cart", {"items": [{"sku": p["sku"], "quantity": q} for p, q in addon_lines]},
             {"status": "Instamart basket staged (simulated)", "total_paise": addon_total}, wid)
    mlog(c, u, "wave.join", {"wave_id": wid, "student": u["username"]},
         {"order_id": oid, "joined_as": n + 1, "fee_paid_paise": fee, "pay_ref": ref}, wid)
    return 201, order_out(row, wid)


def stage_of(o, w, ready):
    if o["status"] == "cancelled":
        return "cancelled"
    if o["status"] == "handed_out":
        return "delivered"
    if w["status"] == "open":
        return "placed"
    return "cooking" if ready and now() < ready else "on_the_way"


def my_orders(c, b, u):
    settle_all(c)
    out = []
    rows = c.execute("SELECT o.*, w.hostel, w.cutoff, w.drop_at, w.status wstatus, w.kind, w.locked_at, w.id wid FROM orders o "
                     "JOIN waves w ON w.id=o.wave_id WHERE o.student_id=? ORDER BY o.id DESC LIMIT 30", (u["username"],)).fetchall()
    for o in rows:
        w = get_wave(c, o["wid"])
        ready, preps = wave_sync(c, w)
        kit = {}
        for i in c.execute("SELECT i.*, k.name kname, k.market, k.prep_minutes FROM order_items i JOIN kitchens k ON k.id=i.kitchen_id "
                           "WHERE i.order_id=? ORDER BY k.name, i.name", (o["id"],)):
            k = kit.setdefault(i["kitchen_id"], {"kitchen_id": i["kitchen_id"], "name": i["kname"], "market": i["market"],
                                                 "prep_minutes": i["prep_minutes"], "items": []})
            k["items"].append({"name": i["name"], "qty": i["qty"], "price_paise": i["price"]})
        for k in kit.values():
            if ready:
                fire = ready - preps.get(k["kitchen_id"], k["prep_minutes"]) * 60
                k.update(fire_at=fire, ready_at=ready, state="ready" if now() >= ready else "cooking" if now() >= fire else "waiting")
        rated = {r["kitchen_id"]: {"stars": r["stars"], "comment": r["comment"]} for r in
                 c.execute("SELECT * FROM ratings WHERE order_id=?", (o["id"],))}
        final = o["fee_final"] if o["fee_final"] is not None else None
        j = {"order_id": o["id"], "code": o["code"], "total_paise": o["total"], "addons_paise": o["addons"], "status": o["status"],
             "stage": stage_of(o, w, ready), "fee_paid_paise": o["fee"], "fee_final_paise": final,
             "fee_now_paise": econ.wave_fee(live_orders(c, w["id"])) if o["wstatus"] == "open" else final,
             "refund_paise": (o["fee"] - final) if final is not None and o["status"] != "cancelled" else 0,
             "credit_paise": o["credit"], "pay_ref": o["pay_ref"], "pay_method": o["pay_method"],
             "payable_paise": o["total"] + o["addons"] + o["fee"],
             "cancelled_refund_paise": (o["total"] + o["addons"] + o["fee"]) if o["status"] == "cancelled" else 0,
             "wave": {"id": o["wid"], "hostel": o["hostel"], "cutoff": o["cutoff"], "drop_at": o["drop_at"] or o["cutoff"],
                      "status": o["wstatus"], "kind": o["kind"], "min_orders": econ.MIN_WAVE_ORDERS, "ready_at": ready},
             "kitchens": list(kit.values()), "rated": rated}
        bd = c.execute("SELECT * FROM birthday_drops WHERE order_id=?", (o["id"],)).fetchone()
        if bd:
            pay = o["total"] + o["addons"] + o["fee"]
            j["birthday"] = {"celebrant": bd["celebrant"], "message": bd["message"], "split_n": bd["split_n"],
                             "share_paise": -(-pay // bd["split_n"]),
                             "shares": [{"idx": s["idx"], "paid": bool(s["paid"])} for s in
                                        c.execute("SELECT * FROM split_shares WHERE order_id=? ORDER BY idx", (o["id"],))],
                             "addons": [{"name": a["name"], "qty": a["qty"], "price_paise": a["price"]} for a in
                                        c.execute("SELECT * FROM order_addons WHERE order_id=?", (o["id"],))]}
        out.append(j)
    if out and any(x["wave"]["status"] == "locked" and x["status"] == "placed" for x in out):
        mlog(c, u, "track_food_order", {"orderId": [x["order_id"] for x in out][:3]},
             {"stages": {x["order_id"]: x["stage"] for x in out[:3]}}, dedupe=30)
    return 200, {"orders": out}


def rate_order(c, b, u, oid):
    """Menu Beta: after delivery the student can rate each kitchen 1 to 5."""
    o = c.execute("SELECT * FROM orders WHERE id=? AND student_id=?", (int(oid), u["username"])).fetchone()
    if not o:
        raise ApiError(404, "not_found", "order not found")
    if o["status"] != "handed_out":
        raise ApiError(409, "not_delivered", "You can rate once your order is delivered.")
    rs = b.get("ratings")
    if not isinstance(rs, list) or not 1 <= len(rs) <= 5 or not all(isinstance(r, dict) for r in rs):
        raise ApiError(422, "invalid_field", "Pick a star rating.")
    mine = {r[0] for r in c.execute("SELECT DISTINCT kitchen_id FROM order_items WHERE order_id=?", (o["id"],))}
    for r in rs:
        kid, stars = need_int(r.get("kitchen_id"), "kitchen", 1, 2**31 - 1), need_int(r.get("stars"), "stars", 1, 5)
        if kid not in mine:
            raise ApiError(422, "invalid_field", "That kitchen is not part of your order.")
        com = r.get("comment") if isinstance(r.get("comment"), str) else ""
        c.execute("INSERT OR REPLACE INTO ratings VALUES(?,?,?,?,?)", (o["id"], kid, stars, com.strip()[:200], now()))
    mlog(c, u, "menu.beta_rate", {"order_id": o["id"], "ratings": rs[:5]}, {"saved": len(rs)}, o["wave_id"])
    return 200, {"ok": True, "saved": len(rs)}


def split_pay(c, b, u, oid, idx):
    """Demo toggle for the Birthday Drop split: marks a friend's share as paid."""
    o = c.execute("SELECT * FROM orders WHERE id=? AND student_id=?", (int(oid), u["username"])).fetchone()
    if not o:
        raise ApiError(404, "not_found", "order not found")
    cur = c.execute("UPDATE split_shares SET paid=1 WHERE order_id=? AND idx=?", (o["id"], int(idx)))
    if not cur.rowcount:
        raise ApiError(404, "not_found", "share not found")
    done, total = c.execute("SELECT SUM(paid), COUNT(*) FROM split_shares WHERE order_id=?", (o["id"],)).fetchone()
    mlog(c, u, "split.pay", {"order_id": o["id"], "share": int(idx)}, {"paid": done, "of": total, "simulated": True}, o["wave_id"])
    return 200, {"paid": done, "total": total}


# ---- captain / admin ----
def wave_orders(c, b, u, wid):
    w = settle(c, int(wid))
    rows = c.execute(
        "SELECT o.id, o.student_id, o.total, o.status, o.credit, COALESCE(us.name, o.student_id) name, "
        "(SELECT COUNT(DISTINCT kitchen_id) FROM order_items WHERE order_id=o.id) kitchens, "
        "(SELECT COALESCE(SUM(qty),0) FROM order_items WHERE order_id=o.id) items, "
        "(SELECT celebrant FROM birthday_drops WHERE order_id=o.id) celebrant "
        "FROM orders o LEFT JOIN users us ON us.username=o.student_id WHERE o.wave_id=? AND o.status!='cancelled' ORDER BY o.id",
        (w["id"],)).fetchall()
    orders = [{"order_id": r["id"], "student_id": r["student_id"], "name": r["name"], "status": r["status"],
               "total_paise": r["total"], "kitchens": r["kitchens"], "items": r["items"], "credit_paise": r["credit"],
               "birthday_for": r["celebrant"]} for r in rows]
    return 200, {"wave": wave_json(c, w), "orders": orders,
                 "handed_out": sum(1 for o in orders if o["status"] == "handed_out")}


def read_trips(c, b, u, wid):
    """ONE rider loop for the whole wave, kitchens in driving order, with staggered kitchen start times."""
    w = settle(c, int(wid))
    out = []
    t = c.execute("SELECT * FROM trips WHERE wave_id=?", (w["id"],)).fetchone()
    if t:
        n, gmv, fees, cr, kit, per = wave_stats(c, w["id"])
        e = econ.wave_econ(n, gmv, fees, cr, kit, per)
        ready, _ = wave_sync(c, w)
        stops = []
        for s in c.execute("SELECT k.id kitchen_id, k.name, k.market, k.prep_minutes, s.item_count, s.ord FROM trip_stops s "
                           "JOIN kitchens k ON k.id=s.kitchen_id WHERE s.trip_id=? ORDER BY s.ord", (t["id"],)):
            food = kit.get(s["kitchen_id"], (None, 0))[1]
            stops.append({"kitchen_id": s["kitchen_id"], "name": s["name"], "market": s["market"], "item_count": s["item_count"],
                          "prep_minutes": s["prep_minutes"], "fire_at": ready - s["prep_minutes"] * 60 if ready else None,
                          "ready_at": ready, "food_paise": food,
                          "guarantee_topup_paise": max(0, econ.KITCHEN_GUARANTEE - food)})
        out.append({"trip_id": t["id"], "market": t["market"], "route": t["market"].split(" → "), "rider_count": e["riders"],
                    "orders": n, "loop_km": e["loop_km"], "stops": stops, "ready_at": ready,
                    "km": {"bundled": e["bundled_km"], "status_quo": e["status_quo"]["km"], "saved": e["km_saved"],
                           "saved_pct": e["km_saved_pct"]},
                    "rider_cost_paise": e["delivery_cost_paise"], "status_quo_rider_cost_paise": e["status_quo"]["rider_cost_paise"]})
    return 200, {"wave_id": w["id"], "status": w["status"], "kind": w["kind"], "trips": out}


def handover(c, b, u, wid):
    """Captain types only the pickup code; the order is found inside the chosen slot."""
    code = need_str(b.get("code"), "code", 12, hint="Enter the 6-character pickup code.").lower()
    late = b.get("late") is True
    w = settle(c, int(wid))
    if w["status"] == "open":
        raise ApiError(409, "wave_not_locked", "This slot is still taking orders. Handover starts once it is locked.")
    if w["status"] == "cancelled":
        raise ApiError(409, "wave_cancelled", "This slot was cancelled because it didn't reach the minimum number of orders.")
    match = None
    for o in c.execute("SELECT o.*, COALESCE(us.name, o.student_id) name FROM orders o "
                       "LEFT JOIN users us ON us.username=o.student_id WHERE o.wave_id=? AND o.status!='cancelled'", (w["id"],)).fetchall():
        if hmac.compare_digest(code.encode(), o["code"].encode()):   # no early exit
            match = o
    if not match:
        raise ApiError(403, "bad_code", "That code doesn't match any order in this slot. Do not hand anything over.")
    already = match["status"] == "handed_out"
    c.execute("UPDATE orders SET status='handed_out' WHERE id=?", (match["id"],))   # idempotent
    credit = match["credit"]
    if late and not credit:
        credit = econ.QUALITY_CREDIT
        c.execute("UPDATE orders SET credit=? WHERE id=?", (credit, match["id"]))
        mlog(c, u, "quality.credit", {"order_id": match["id"], "reason": "late or cold"}, {"credit_paise": credit}, w["id"])
    done, total = c.execute("SELECT COALESCE(SUM(status='handed_out'),0), COUNT(*) FROM orders "
                            "WHERE wave_id=? AND status!='cancelled'", (w["id"],)).fetchone()
    bd = c.execute("SELECT celebrant, message FROM birthday_drops WHERE order_id=?", (match["id"],)).fetchone()
    if not already:
        mlog(c, u, "gate.handover", {"wave_id": w["id"], "order_id": match["id"]}, {"handed_out": done, "of": total}, w["id"])
    return 200, {"order_id": match["id"], "student_id": match["student_id"], "name": match["name"],
                 "status": "handed_out", "already": already, "handed_out": done, "total": total, "credit_paise": credit,
                 "birthday": {"celebrant": bd["celebrant"], "message": bd["message"]} if bd else None}


def economics(c, b, u, wid):
    w = get_wave(c, int(wid))
    n, gmv, fees, cr, kit, per = wave_stats(c, w["id"])
    e = econ.wave_econ(n, gmv, fees, cr, kit, per)
    cancelled = c.execute("SELECT COUNT(*) FROM orders WHERE wave_id=? AND status='cancelled'", (w["id"],)).fetchone()[0]
    e.update(trips=1 if n else 0, wave_status=w["status"], fee_each_paise=econ.wave_fee(n), min_wave_orders=econ.MIN_WAVE_ORDERS,
             below_min=0 < n < econ.MIN_WAVE_ORDERS, cancelled_orders=cancelled, assumptions=econ.assumptions())
    return 200, e


def simulate(c, b, u):
    n = need_int(b.get("orders"), "orders", 0, 200)
    aov = need_int(b.get("aov_paise"), "average order", 5000, 100000)
    kpo = need_int(b.get("kitchens_per_order"), "kitchens per order", 1, econ.MAX_KITCHENS)
    mk = need_int(b.get("markets"), "markets", 1, 2)
    mw = need_int(b.get("min_wave", econ.MIN_WAVE_ORDERS), "minimum wave", 0, 50)
    r = econ.simulate(n, aov, kpo, mk, mw)
    r["assumptions"] = econ.assumptions()
    return 200, r


def scorecard(c, b, u):
    """Brand view for Menu Beta: ratings per kitchen and how the beta items sell."""
    ks, tot = [], 0
    for k in c.execute("SELECT * FROM kitchens ORDER BY name").fetchall():
        n, avg = c.execute("SELECT COUNT(*), AVG(stars) FROM ratings WHERE kitchen_id=?", (k["id"],)).fetchone()
        beta = [{"name": i["name"], "price_paise": i["price"], "sold": c.execute(
            "SELECT COALESCE(SUM(i.qty),0) FROM order_items i JOIN orders o ON o.id=i.order_id "
            "WHERE i.kitchen_id=? AND i.name=? AND o.status!='cancelled'", (k["id"], i["name"])).fetchone()[0]}
            for i in c.execute("SELECT * FROM menu_items WHERE kitchen_id=? AND beta=1 AND active=1", (k["id"],))]
        com = [r[0] for r in c.execute("SELECT comment FROM ratings WHERE kitchen_id=? AND comment!='' ORDER BY created DESC LIMIT 3", (k["id"],))]
        delivered = c.execute("SELECT COUNT(DISTINCT o.id) FROM orders o JOIN order_items i ON i.order_id=o.id "
                              "WHERE i.kitchen_id=? AND o.status='handed_out'", (k["id"],)).fetchone()[0]
        tot += n
        ks.append({"kitchen_id": k["id"], "name": k["name"], "market": k["market"], "ratings": n,
                   "avg_stars": round(avg, 2) if avg else None, "delivered_orders": delivered, "beta_items": beta, "comments": com})
    return 200, {"kitchens": ks, "total_ratings": tot}


# ---- simulated Swiggy MCP: catalogue, log and the Instamart / Dineout helpers ----
def mcp_tools(c, b, u):
    return 200, {"tools": mcp_sim.catalogue(), "simulated": True,
                 "note": "Nothing is sent to mcp.swiggy.com. EXISTING = a real Swiggy tool name, simulated here. "
                         "PROPOSED = a Campus Nights idea Swiggy MCP does not offer today."}


def mcp_log(c, b, u):
    return 200, {"calls": mcp_sim.recent(c, u, 40), "simulated": True}


def clean_q(b):
    q = b.get("query")
    return q.strip()[:60] if isinstance(q, str) else ""


def im_search(c, b, u):
    q = clean_q(b)
    hits = mcp_sim.search_products(q)
    mlog(c, u, "search_products", {"query": q}, {"products": [h["sku"] for h in hits]})
    return 200, {"products": hits, "simulated": True}


def do_search(c, b, u):
    q = clean_q(b)
    hits = mcp_sim.search_dineout(q)
    mlog(c, u, "search_restaurants_dineout", {"query": q}, {"restaurants": [h["id"] for h in hits]})
    return 200, {"venues": hits, "simulated": True}


def valid_day(v):
    if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        raise ApiError(422, "invalid_field", "Pick a valid date.")
    try:
        datetime.strptime(v, "%Y-%m-%d")
    except ValueError:
        raise ApiError(422, "invalid_field", "Pick a valid date.")
    return v


def do_slots(c, b, u):
    vid = b.get("venue_id")
    if vid not in mcp_sim.DINEOUT_BY_ID:
        raise ApiError(404, "not_found", "venue not found")
    day = valid_day(b.get("date"))
    slots = mcp_sim.available_slots(vid, day)
    mlog(c, u, "get_available_slots", {"restaurantId": vid, "date": day}, {"slots": slots})
    return 200, {"venue_id": vid, "date": day, "slots": slots, "simulated": True}


def event_json(e):
    sub = e["per_head"] * e["party"]
    cgst = sgst = sub * 25 // 1000                       # GST 5% split into CGST 2.5% + SGST 2.5%
    return {"id": e["id"], "invoice_no": f"CN-EV-{e['id']:05d}", "club": e["club"], "venue": e["venue"], "day": e["day"],
            "slot": e["slot"], "party": e["party"], "per_head_paise": e["per_head"], "subtotal_paise": sub,
            "cgst_paise": cgst, "sgst_paise": sgst, "total_paise": sub + cgst + sgst, "booking_ref": e["booking_ref"],
            "gstin": "29AAAAA0000A1Z5 (placeholder)", "created": e["created"],
            "notice": "SAMPLE INVOICE. The booking is simulated, so this is not a tax document."}


def book_event(c, b, u):
    club = need_str(b.get("club"), "club", 60, hint="Enter your club name.")
    v = mcp_sim.DINEOUT_BY_ID.get(b.get("venue_id"))
    if not v:
        raise ApiError(422, "invalid_field", "Pick a venue.")
    day = valid_day(b.get("day"))
    if b.get("slot") not in mcp_sim.SLOT_TIMES:
        raise ApiError(422, "invalid_field", "Pick a time slot.")
    party = need_int(b.get("party"), "guests", 2, 200)
    if party > mcp_sim.seats_for(v["id"], day, b["slot"]):
        raise ApiError(409, "slot_full", "That slot doesn't have room for your group. Try another time.")
    ref = "SIM-DO-" + secrets.token_hex(3).upper()
    cur = c.execute("INSERT INTO events(owner, club, venue_id, venue, day, slot, party, per_head, booking_ref, created) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)", (u["username"], club, v["id"], v["name"], day, b["slot"], party,
                                                    v["per_head_paise"], ref, now()))
    e = c.execute("SELECT * FROM events WHERE id=?", (cur.lastrowid,)).fetchone()
    mlog(c, u, "book_table", {"restaurantId": v["id"], "date": day, "time": b["slot"], "guests": party},
         {"status": "CONFIRMED (simulated)", "booking_ref": ref})
    mlog(c, u, "org.invoice", {"event_id": e["id"]}, {"invoice_no": f"CN-EV-{e['id']:05d}"})
    return 201, event_json(e)


def list_events(c, b, u):
    rows = c.execute("SELECT * FROM events WHERE owner=? ORDER BY id DESC LIMIT 20", (u["username"],)).fetchall()
    return 200, {"events": [event_json(e) for e in rows]}


def read_event(c, b, u, eid):
    e = c.execute("SELECT * FROM events WHERE id=?", (int(eid),)).fetchone()
    if not e or (u["role"] != "admin" and e["owner"] != u["username"]):
        raise ApiError(404, "not_found", "event not found")
    return 200, event_json(e)


A, C, S = "admin", "captain", "student"
ANY = {A, C, S}
ROUTES = [(m, re.compile(p), r, f) for m, p, r, f in [
    ("POST", r"/auth/signup", None, signup), ("POST", r"/auth/login", None, login),
    ("POST", r"/auth/logout", ANY, logout), ("GET", r"/me", ANY, me), ("GET", r"/hostels", None, hostels),
    ("GET", r"/staff", {A}, list_staff), ("POST", r"/staff", {A}, create_captain),
    ("GET", r"/menu", ANY, menu), ("POST", r"/kitchens", {A}, create_kitchen),
    ("POST", r"/kitchens/(\d{1,9})/items", {A}, add_item), ("POST", r"/items/(\d{1,9})/remove", {A}, remove_item),
    ("GET", r"/waves", ANY, list_waves), ("POST", r"/waves", {A}, create_wave),
    ("GET", r"/waves/(\d{1,9})", ANY, read_wave), ("POST", r"/waves/(\d{1,9})/lock", {A}, do_lock),
    ("POST", r"/waves/(\d{1,9})/quote", {S}, quote),
    ("POST", r"/waves/(\d{1,9})/orders", {S}, place_order), ("GET", r"/waves/(\d{1,9})/orders", {A, C}, wave_orders),
    ("GET", r"/waves/(\d{1,9})/trips", {A, C}, read_trips), ("GET", r"/waves/(\d{1,9})/economics", {A}, economics),
    ("POST", r"/waves/(\d{1,9})/handover", {C, A}, handover), ("GET", r"/my/orders", {S}, my_orders),
    ("POST", r"/my/orders/(\d{1,9})/rate", {S}, rate_order),
    ("POST", r"/my/orders/(\d{1,9})/split/(\d{1,2})/pay", {S}, split_pay),
    ("POST", r"/simulate", {A}, simulate), ("GET", r"/brand/scorecard", {A}, scorecard),
    ("GET", r"/mcp/tools", ANY, mcp_tools), ("GET", r"/mcp/log", ANY, mcp_log),
    ("POST", r"/mcp/instamart/search_products", {S}, im_search),
    ("POST", r"/mcp/dineout/search_restaurants_dineout", {S}, do_search),
    ("POST", r"/mcp/dineout/get_available_slots", {S}, do_slots),
    ("POST", r"/events", {S}, book_event), ("GET", r"/events", {S}, list_events), ("GET", r"/events/(\d{1,9})", {S, A}, read_event)]]

LANDING = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Campus Nights API</title>
<style>body{font:16px/1.5 system-ui,sans-serif;max-width:820px;margin:2rem auto;padding:0 1rem;color:#1c1c1c}
h1{color:#a84300;margin-bottom:0}table{border-collapse:collapse;width:100%;display:block;overflow-x:auto}
td,th{border-bottom:1px solid #ddd;padding:.4rem .6rem;text-align:left;white-space:nowrap}code{background:#eee;padding:.1rem .3rem;border-radius:4px}
.sim{background:#fff3e8;border:1px solid #fc8019;border-radius:8px;padding:.6rem .8rem}</style></head>
<body><h1>Campus Nights API</h1>
<p class="sim"><b>Simulated prototype.</b> No real orders and no real payments. Swiggy MCP calls are mocked locally.</p>
<p>The app lives at <a href="/">/</a>. Log in with <code>POST /auth/login</code>, then send
<code>Authorization: Bearer &lt;token&gt;</code>.</p>
<table><tr><th>Method</th><th>Path</th><th>Who</th></tr>
<tr><td>POST</td><td>/auth/signup, /auth/login</td><td>public</td></tr>
<tr><td>GET</td><td>/hostels</td><td>public</td></tr>
<tr><td>POST</td><td>/auth/logout, GET /me</td><td>any</td></tr>
<tr><td>GET</td><td>/waves, /waves/{id}, /menu, /mcp/tools, /mcp/log</td><td>any</td></tr>
<tr><td>POST</td><td>/waves/{id}/quote, /waves/{id}/orders</td><td>student</td></tr>
<tr><td>GET</td><td>/my/orders</td><td>student</td></tr>
<tr><td>POST</td><td>/my/orders/{id}/rate, /my/orders/{id}/split/{n}/pay</td><td>student</td></tr>
<tr><td>POST</td><td>/mcp/instamart/search_products, /mcp/dineout/search_restaurants_dineout, /mcp/dineout/get_available_slots</td><td>student</td></tr>
<tr><td>POST</td><td>/events, GET /events</td><td>student</td></tr>
<tr><td>GET</td><td>/events/{id}</td><td>student (own), admin</td></tr>
<tr><td>GET</td><td>/waves/{id}/orders, /waves/{id}/trips</td><td>captain, admin</td></tr>
<tr><td>POST</td><td>/waves/{id}/handover</td><td>captain, admin</td></tr>
<tr><td>POST</td><td>/kitchens, /kitchens/{id}/items, /items/{id}/remove, /waves, /waves/{id}/lock, /staff, /simulate</td><td>admin</td></tr>
<tr><td>GET</td><td>/waves/{id}/economics, /staff, /brand/scorecard</td><td>admin</td></tr></table>
<p>Money is in paise. Times are epoch seconds.</p></body></html>"""

APP_CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"
LANDING_CSP = "default-src 'none'; style-src 'unsafe-inline'"
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}


class H(BaseHTTPRequestHandler):
    timeout = 10                                  # no hanging / slow-loris connections
    server_version = "CampusNights"

    def log_message(self, fmt, *a):
        log.info(fmt, *a)

    def _cors(self):
        if CORS_ORIGIN:
            self.send_header("Access-Control-Allow-Origin", CORS_ORIGIN)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def send_json(self, status, obj):
        b = json.dumps(obj).encode()
        self.send_response(status)
        for k, v in (("Content-Type", "application/json"), ("Content-Length", str(len(b))),
                     ("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")):
            self.send_header(k, v)
        self._cors()
        self.end_headers()
        self.wfile.write(b)

    def send_static(self, status, ctype, data=b"", csp=APP_CSP):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        if data:
            self.wfile.write(data)

    def serve_static(self, path):
        if path in ("/doc", "/docs"):
            return self.send_static(200, MIME[".html"], LANDING.encode(), LANDING_CSP)
        if path == "/favicon.ico":                  # the page links an inline icon; this just keeps the console clean
            return self.send_static(204, MIME[".ico"])
        f = (WEB_DIR / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        if WEB_DIR.resolve() not in f.parents or not f.is_file() or f.suffix not in MIME:
            raise ApiError(404, "not_found", "no such page")
        self.send_static(200, MIME[f.suffix], f.read_bytes())

    def auth(self, allowed):
        if allowed is None:
            return None
        h = self.headers.get("Authorization") or ""
        if not h.startswith("Bearer ") or len(h) > 200:
            raise ApiError(401, "unauthorized", "Please log in.")
        th, c = sha(h[7:].strip()), db()
        try:
            u = c.execute("SELECT u.*, s.token_hash FROM sessions s JOIN users u ON u.id=s.user_id "
                          "WHERE s.token_hash=? AND s.expires>?", (th, now())).fetchone()
        finally:
            c.close()
        if not u:
            raise ApiError(401, "unauthorized", "Your session expired. Please log in again.")
        if u["role"] not in allowed:
            raise ApiError(403, "forbidden", "Your account can't do that.")
        return u

    def body(self):
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise ApiError(411, "length_required", "Content-Length required")
        if not 0 <= n <= MAX_BODY:
            raise ApiError(413, "too_large", f"body must be <= {MAX_BODY} bytes")
        try:
            d = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "bad_json", "body is not valid JSON")
        if not isinstance(d, dict):
            raise ApiError(400, "bad_json", "body must be a JSON object")
        d["_ip"] = self.client_address[0]
        return d

    def handle_any(self, method):
        try:
            path, hit, seen = urlparse(self.path).path, None, False
            for m, rx, roles, fn in ROUTES:
                mt = rx.fullmatch(path)
                if mt:
                    seen = True
                    if m == method:
                        hit = (roles, fn, mt)
            if not seen:
                if method == "GET":
                    return self.serve_static(path)
                raise ApiError(404, "not_found", "no such route")
            if not hit:
                raise ApiError(405, "method_not_allowed", "method not allowed")
            roles, fn, mt = hit
            u = self.auth(roles)
            b = self.body() if method == "POST" else {}
            c = db()
            try:
                status, obj = fn(c, b, u, *mt.groups())
            finally:
                c.close()
        except ApiError as e:
            status, obj = e.status, {"error": {"code": e.code, "message": e.msg}}
        except TimeoutError:
            status, obj = 408, {"error": {"code": "timeout", "message": "request timed out"}}
        except sqlite3.OperationalError:
            log.exception("db busy")
            status, obj = 503, {"error": {"code": "busy", "message": "try again"}}
        except Exception:
            log.exception("unhandled")             # details stay in logs, never in the response
            status, obj = 500, {"error": {"code": "internal", "message": "internal error"}}
        self.send_json(status, obj)

    do_GET = lambda s: s.handle_any("GET")
    do_POST = lambda s: s.handle_any("POST")
    do_PUT = lambda s: s.handle_any("PUT")
    do_DELETE = lambda s: s.handle_any("DELETE")
    do_PATCH = lambda s: s.handle_any("PATCH")


def add_user(c, username, name, role, password, hostel=None):
    c.execute("INSERT INTO users(username,name,role,hostel,pw_hash,created) VALUES(?,?,?,?,?,?)",
              (username, name, role, hostel, hash_pw(password) if password else "!", now()))


# ---- demo data (CN_DEMO=1): looks alive the moment the server starts ----
SEED_STUDENTS = ["Aarav", "Diya", "Kabir", "Meera", "Rohan", "Ananya", "Vikram", "Ishita", "Arjun", "Sneha", "Rahul",
                 "Priya", "Karan", "Neha", "Aditya", "Tanvi"]
COMMENTS = ["Piping hot, came together.", "Paneer roll was great!", "Biryani a bit salty but good.", "Chai arrived warm.",
            "Loved the new item.", "Quick and easy, will order again."]


def next_local(hour, minute, after):
    """Next wall-clock time (default IST, CN_TZ_OFFSET_MIN to change) strictly after `after`."""
    tz = timezone(timedelta(minutes=int(os.environ.get("CN_TZ_OFFSET_MIN", "330"))))
    d = datetime.fromtimestamp(after, tz).replace(hour=hour, minute=minute, second=0, microsecond=0)
    if d.timestamp() <= after:
        d += timedelta(days=1)
    return d.timestamp()


def seed_orders(c, wid, rng, count, birthday=False):
    kit = {r["id"]: c.execute("SELECT * FROM menu_items WHERE kitchen_id=? AND active=1 AND beta=0", (r["id"],)).fetchall()
           for r in c.execute("SELECT id FROM kitchens ORDER BY id")}
    for pos in range(1, count + 1):
        name = SEED_STUDENTS[(pos - 1) % len(SEED_STUDENTS)]
        un = "demo_" + name.lower()
        c.execute("INSERT OR IGNORE INTO users(username,name,role,hostel,pw_hash,created) VALUES(?,?,?,?,?,?)",
                  (un, name, "student", "H1", "!", now()))        # "!" can never match a password: seed students can't log in
        lines = []
        for kid in rng.sample(sorted(kit), rng.choice([2, 3, 3, 3, 3])):     # mostly the 3-kitchen basket this product is about
            lines.append((kid, rng.choice(kit[kid]), rng.choice([1, 1, 1, 2])))
        total = sum(it["price"] * q for _, it, q in lines)
        while True:
            code = secrets.token_hex(3)
            if not c.execute("SELECT 1 FROM orders WHERE wave_id=? AND code=?", (wid, code)).fetchone():
                break
        cur = c.execute("INSERT INTO orders(wave_id, student_id, req_hash, total, code, fee, pay_method, pay_ref) VALUES(?,?,?,?,?,?,?,?)",
                        (wid, un, "seed", total, code, econ.wave_fee(pos), "upi", "SIM-SEED"))
        c.executemany("INSERT INTO order_items VALUES(?,?,?,?,?)", [(cur.lastrowid, kid, it["name"], it["price"], q) for kid, it, q in lines])
        if birthday and pos <= 3:
            who = ["Aarav", "Meera", "Rohan"][pos - 1]
            c.execute("INSERT INTO birthday_drops VALUES(?,?,?,?)", (cur.lastrowid, who, "Happy birthday! 🎂", 4))
            adds = [mcp_sim.INSTAMART[0], mcp_sim.INSTAMART[2]]
            c.executemany("INSERT INTO order_addons VALUES(?,?,?,?,?)", [(cur.lastrowid, p["sku"], p["name"], p["price_paise"], 1) for p in adds])
            c.execute("UPDATE orders SET addons=? WHERE id=?", (sum(p["price_paise"] for p in adds), cur.lastrowid))
            c.executemany("INSERT INTO split_shares VALUES(?,?,?)", [(cur.lastrowid, i, 1 if i < 2 else 0) for i in range(4)])


def seed_demo(c):
    rng = random.Random(7)
    data = [("Sharma Rolls", "Gate 2 Market", 12, [("Egg Roll", 8000, 0), ("Paneer Roll", 10000, 0), ("Cold Coffee", 6000, 0),
                                                   ("Peri-Peri Paneer Roll", 11000, 1)]),
            ("Chai Point", "Gate 2 Market", 6, [("Masala Chai", 2000, 0), ("Maggi", 5000, 0), ("Bun Maska", 3500, 0)]),
            ("Biryani Box", "Main Market", 28, [("Chicken Biryani", 18000, 0), ("Veg Biryani", 14000, 0), ("Raita", 3000, 0),
                                                ("Hyderabadi Dum Biryani", 21000, 1)])]
    for name, market, prep, items in data:
        kid = c.execute("INSERT INTO kitchens(name, market, prep_minutes) VALUES(?,?,?)", (name, market, prep)).lastrowid
        c.executemany("INSERT INTO menu_items(kitchen_id, name, price, beta) VALUES(?,?,?,?)", [(kid, n, p, b) for n, p, b in items])
    add_user(c, "captain", "Demo Captain", C, "captain123")
    add_user(c, "student", "Demo Student", S, "student123", "H1")
    t = now()
    # yesterday's delivered Birthday Drop: gives the Brand scorecard and the economics real history
    cut = t - 20 * 3600
    hist = c.execute("INSERT INTO waves(hostel, cutoff, capacity, drop_at, kind) VALUES('H1', ?, 50, ?, 'birthday')",
                     (cut, cut + econ.LOCK_MIN * 60)).lastrowid
    seed_orders(c, hist, rng, 10, birthday=True)
    lock_wave(c, hist)
    c.execute("UPDATE orders SET status='handed_out' WHERE wave_id=?", (hist,))
    first = c.execute("SELECT id FROM orders WHERE wave_id=? ORDER BY id LIMIT 1", (hist,)).fetchone()[0]
    c.execute("UPDATE orders SET credit=? WHERE id=?", (econ.QUALITY_CREDIT, first))
    for o in c.execute("SELECT id FROM orders WHERE wave_id=?", (hist,)).fetchall():
        for k in {r[0] for r in c.execute("SELECT kitchen_id FROM order_items WHERE order_id=?", (o["id"],))}:
            c.execute("INSERT INTO ratings VALUES(?,?,?,?,?)", (o["id"], k, rng.choice([5, 5, 4, 4, 4, 3]),
                                                                rng.choice(COMMENTS) if rng.random() < .5 else "", t - 3600))
    # tonight's three slots, each locking 40 minutes before the food reaches the gate
    plan = [(22, 30, "regular", 9, 50), (23, 45, "birthday", 8, 40), (1, 15, "regular", 5, 50)]
    for h, m, kind, n, cap in plan:
        drop = next_local(h, m, t + (econ.LOCK_MIN + 1) * 60)
        wid = c.execute("INSERT INTO waves(hostel, cutoff, capacity, drop_at, kind) VALUES('H1', ?, ?, ?, ?)",
                        (drop - econ.LOCK_MIN * 60, cap, drop, kind)).lastrowid
        seed_orders(c, wid, rng, n, birthday=kind == "birthday")
    c.execute("DELETE FROM mcp_log")                      # start the demo with an empty tool-call log
    print("  Demo data loaded. Three night slots for H1 (10:30 PM, 11:45 PM Birthday Drop, 1:15 AM) are open with orders in them.\n"
          "  Logins: captain / captain123   student / student123   (admin password printed above)\n")


def bootstrap(c):
    """First run: make an admin account. Password comes from ADMIN_PASSWORD or is generated and printed once."""
    if not c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        un, pw = os.environ.get("ADMIN_USER", "admin").lower(), os.environ.get("ADMIN_PASSWORD", "")
        if pw:
            need_pw(pw)
        else:
            pw = secrets.token_urlsafe(9)
            print(f"\n  Admin account created.  username: {un}   password: {pw}\n  (shown once, change nothing: just save it)\n")
        add_user(c, un, "Admin", A, pw)
    if os.environ.get("CN_DEMO") == "1" and not c.execute("SELECT 1 FROM kitchens").fetchone():
        seed_demo(c)


def main():
    logging.basicConfig(level=logging.INFO)
    init_db()
    c = db()
    try:
        bootstrap(c)
    finally:
        c.close()
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8080"))
    srv = ThreadingHTTPServer((host, port), H)
    srv.daemon_threads = True
    print(f"  Campus Nights running at http://{host}:{port}/   (SIMULATED: no real orders, no real payments)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
