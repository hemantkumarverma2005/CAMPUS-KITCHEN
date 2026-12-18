"""Swiggy Campus Nights prototype: Waves, One Trip Many Kitchens, Wave Captain handover.
Stdlib only. Run: ADMIN_KEY=... CAPTAIN_KEY=... STUDENT_KEY=... python server.py   (keys >= 16 chars)
Money is integer paise. Auth: X-API-Key header, one key per role (admin / captain / student)."""
import hashlib, hmac, json, logging, os, re, secrets, sqlite3
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

DB_PATH = os.environ.get("CN_DB", "campus.db")
MAX_BODY, MAX_KITCHENS = 65536, 5            # 5 = Swiggy multi-restaurant cap
COMMISSION_BP, WAVE_FEE, TRIP_COST = 2000, 1000, 15000   # ASSUMPTIONS: replace with real data
SID = re.compile(r"[A-Za-z0-9_-]{1,40}")
KEYS = {}
now = time.time                               # patched in tests
log = logging.getLogger("campus")

SCHEMA = """
CREATE TABLE IF NOT EXISTS kitchens(id INTEGER PRIMARY KEY, name TEXT NOT NULL, market TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS waves(id INTEGER PRIMARY KEY, hostel TEXT NOT NULL, cutoff REAL NOT NULL,
  capacity INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open');
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, wave_id INTEGER NOT NULL REFERENCES waves(id),
  student_id TEXT NOT NULL, req_hash TEXT NOT NULL, total INTEGER NOT NULL, code TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'placed', UNIQUE(wave_id, student_id));
CREATE TABLE IF NOT EXISTS order_items(order_id INTEGER NOT NULL REFERENCES orders(id),
  kitchen_id INTEGER NOT NULL REFERENCES kitchens(id), name TEXT NOT NULL, price INTEGER NOT NULL, qty INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS trips(id INTEGER PRIMARY KEY, wave_id INTEGER NOT NULL REFERENCES waves(id),
  market TEXT NOT NULL, UNIQUE(wave_id, market));
CREATE TABLE IF NOT EXISTS trip_stops(trip_id INTEGER NOT NULL REFERENCES trips(id),
  kitchen_id INTEGER NOT NULL, item_count INTEGER NOT NULL, PRIMARY KEY(trip_id, kitchen_id));
"""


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
        raise ApiError(422, "invalid_field", f"{name} must be an integer in [{lo}, {hi}]")
    return v


def need_str(v, name, maxlen, rx=None):
    if not isinstance(v, str) or not 1 <= len(v.strip()) <= maxlen or (rx and not rx.fullmatch(v)):
        raise ApiError(422, "invalid_field", f"{name} must be a valid string (max {maxlen} chars)")
    return v.strip()


def get_wave(c, wid):
    w = c.execute("SELECT * FROM waves WHERE id=?", (wid,)).fetchone()
    if not w:
        raise ApiError(404, "not_found", "wave not found")
    return w


def wave_json(c, w):
    n = c.execute("SELECT COUNT(*) FROM orders WHERE wave_id=?", (w["id"],)).fetchone()[0]
    return {"id": w["id"], "hostel": w["hostel"], "cutoff": w["cutoff"], "capacity": w["capacity"],
            "status": w["status"], "orders": n}


def lock_wave(c, wid):
    """Idempotent. Builds one trip per market: one rider, many kitchens."""
    with txn(c):
        w = get_wave(c, wid)
        if w["status"] == "open":
            c.execute("UPDATE waves SET status='locked' WHERE id=?", (wid,))
            c.execute("INSERT INTO trips(wave_id, market) SELECT DISTINCT ?, k.market FROM order_items i "
                      "JOIN orders o ON o.id=i.order_id JOIN kitchens k ON k.id=i.kitchen_id "
                      "WHERE o.wave_id=?", (wid, wid))
            c.execute("INSERT INTO trip_stops SELECT t.id, i.kitchen_id, SUM(i.qty) FROM trips t "
                      "JOIN kitchens k ON k.market=t.market JOIN order_items i ON i.kitchen_id=k.id "
                      "JOIN orders o ON o.id=i.order_id AND o.wave_id=t.wave_id "
                      "WHERE t.wave_id=? GROUP BY t.id, i.kitchen_id", (wid,))
    return get_wave(c, wid)


def settle(c, wid):
    """Lazy auto-lock once cutoff passes (no background thread to leak)."""
    w = get_wave(c, wid)
    return lock_wave(c, wid) if w["status"] == "open" and now() >= w["cutoff"] else w


# ---- handlers: fn(conn, body, *path_groups) -> (status, json) ----
def create_kitchen(c, b):
    name, market = need_str(b.get("name"), "name", 80), need_str(b.get("market"), "market", 60)
    cur = c.execute("INSERT INTO kitchens(name, market) VALUES(?,?)", (name, market))
    return 201, {"id": cur.lastrowid, "name": name, "market": market}


def create_wave(c, b):
    hostel = need_str(b.get("hostel"), "hostel", 60)
    cutoff = b.get("cutoff")
    if type(cutoff) not in (int, float) or not now() < cutoff <= now() + 7 * 86400:
        raise ApiError(422, "invalid_field", "cutoff must be an epoch time within the next 7 days")
    cap = need_int(b.get("capacity"), "capacity", 1, 500)
    cur = c.execute("INSERT INTO waves(hostel, cutoff, capacity) VALUES(?,?,?)", (hostel, cutoff, cap))
    return 201, wave_json(c, get_wave(c, cur.lastrowid))


def read_wave(c, b, wid):
    return 200, wave_json(c, settle(c, int(wid)))


def do_lock(c, b, wid):
    return 200, wave_json(c, lock_wave(c, int(wid)))


def place_order(c, b, wid):
    wid = int(wid)
    sid = need_str(b.get("student_id"), "student_id", 40, SID)
    items = b.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 20 or not all(isinstance(i, dict) for i in items):
        raise ApiError(422, "invalid_field", "items must be a list of 1-20 objects")
    lines = sorted((need_int(i.get("kitchen_id"), "kitchen_id", 1, 2**31 - 1), need_str(i.get("name"), "name", 80),
                    need_int(i.get("price_paise"), "price_paise", 1, 500000), need_int(i.get("qty"), "qty", 1, 20))
                   for i in items)
    kids = sorted({l[0] for l in lines})
    if len(kids) > MAX_KITCHENS:
        raise ApiError(422, "too_many_kitchens", f"max {MAX_KITCHENS} kitchens per order")
    h = hashlib.sha256(json.dumps([sid, lines]).encode()).hexdigest()
    with txn(c):
        w = get_wave(c, wid)
        if w["status"] != "open" or now() >= w["cutoff"]:
            raise ApiError(409, "wave_closed", "cutoff has passed")
        ex = c.execute("SELECT * FROM orders WHERE wave_id=? AND student_id=?", (wid, sid)).fetchone()
        if ex:                                   # idempotent replay vs. second order
            if ex["req_hash"] == h:
                return 200, {"order_id": ex["id"], "code": ex["code"], "total_paise": ex["total"], "status": ex["status"]}
            raise ApiError(409, "already_ordered", "one order per student per wave")
        if c.execute("SELECT COUNT(*) FROM orders WHERE wave_id=?", (wid,)).fetchone()[0] >= w["capacity"]:
            raise ApiError(409, "wave_full", "wave is at capacity")
        found = c.execute(f"SELECT COUNT(*) FROM kitchens WHERE id IN ({','.join('?' * len(kids))})", kids).fetchone()[0]
        if found != len(kids):
            raise ApiError(422, "unknown_kitchen", "one or more kitchens do not exist")
        total, code = sum(l[2] * l[3] for l in lines), secrets.token_hex(3)
        cur = c.execute("INSERT INTO orders(wave_id, student_id, req_hash, total, code) VALUES(?,?,?,?,?)",
                        (wid, sid, h, total, code))
        c.executemany("INSERT INTO order_items VALUES(?,?,?,?,?)", [(cur.lastrowid, k, n, p, q) for k, n, p, q in lines])
    return 201, {"order_id": cur.lastrowid, "code": code, "total_paise": total, "status": "placed"}


def read_trips(c, b, wid):
    w = settle(c, int(wid))
    out = []
    for t in c.execute("SELECT * FROM trips WHERE wave_id=? ORDER BY id", (w["id"],)):
        stops = c.execute("SELECT k.id kitchen_id, k.name, s.item_count FROM trip_stops s "
                          "JOIN kitchens k ON k.id=s.kitchen_id WHERE s.trip_id=? ORDER BY k.id", (t["id"],))
        out.append({"trip_id": t["id"], "market": t["market"], "rider_count": 1, "stops": [dict(s) for s in stops]})
    return 200, {"wave_id": w["id"], "status": w["status"], "trips": out}


def handover(c, b, oid):
    code = need_str(b.get("code"), "code", 12)
    o = c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone()
    if not o:
        raise ApiError(404, "not_found", "order not found")
    if settle(c, o["wave_id"])["status"] == "open":
        raise ApiError(409, "wave_not_locked", "wave has not been dispatched")
    if not hmac.compare_digest(code.encode(), o["code"].encode()):
        raise ApiError(403, "bad_code", "pickup code does not match")
    c.execute("UPDATE orders SET status='handed_out' WHERE id=?", (o["id"],))   # idempotent
    return 200, {"order_id": o["id"], "status": "handed_out"}


def economics(c, b, wid):
    w = get_wave(c, int(wid))
    n, gmv = c.execute("SELECT COUNT(*), COALESCE(SUM(total),0) FROM orders WHERE wave_id=?", (w["id"],)).fetchone()
    trips = c.execute("SELECT COUNT(DISTINCT k.market) FROM order_items i JOIN orders o ON o.id=i.order_id "
                      "JOIN kitchens k ON k.id=i.kitchen_id WHERE o.wave_id=?", (w["id"],)).fetchone()[0]
    rev, cost = gmv * COMMISSION_BP // 10000 + n * WAVE_FEE, trips * TRIP_COST
    return 200, {"orders": n, "gmv_paise": gmv, "revenue_paise": rev, "delivery_cost_paise": cost, "trips": trips,
                 "net_paise": rev - cost, "net_per_order_paise": (rev - cost) // n if n else 0,
                 "assumptions": {"commission_bp": COMMISSION_BP, "wave_fee_paise": WAVE_FEE, "trip_cost_paise": TRIP_COST}}


A, C, S = "admin", "captain", "student"
ROUTES = [(m, re.compile(p), r, f) for m, p, r, f in [
    ("POST", r"/kitchens", {A}, create_kitchen), ("POST", r"/waves", {A}, create_wave),
    ("GET", r"/waves/(\d{1,9})", {A, C, S}, read_wave), ("POST", r"/waves/(\d{1,9})/lock", {A}, do_lock),
    ("POST", r"/waves/(\d{1,9})/orders", {S, A}, place_order), ("GET", r"/waves/(\d{1,9})/trips", {A, C}, read_trips),
    ("GET", r"/waves/(\d{1,9})/economics", {A}, economics), ("POST", r"/orders/(\d{1,9})/handover", {C, A}, handover)]]


LANDING = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Swiggy Campus Nights API</title>
<style>:root{color-scheme:light dark;--bg:#fff;--fg:#1c1c1c;--mut:#666;--line:#ddd;--acc:#fc8019}
@media(prefers-color-scheme:dark){:root{--bg:#161616;--fg:#eee;--mut:#aaa;--line:#333}}
body{background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem}
h1{color:var(--acc);margin-bottom:0}p.s{color:var(--mut);margin-top:.2rem}
table{border-collapse:collapse;width:100%;display:block;overflow-x:auto}
td,th{border-bottom:1px solid var(--line);padding:.4rem .6rem;text-align:left;white-space:nowrap}
code,pre{background:rgba(128,128,128,.15);border-radius:4px;padding:.1rem .3rem}pre{padding:.7rem;overflow-x:auto}</style></head>
<body><h1>Campus Nights API</h1><p class="s">Scheduled hostel Waves. One rider, many kitchens. Server is running.</p>
<h2>Endpoints</h2><p>Send your role key in the <code>X-API-Key</code> header.</p>
<table><tr><th>Method</th><th>Path</th><th>Role</th></tr>
<tr><td>POST</td><td>/kitchens</td><td>admin</td></tr>
<tr><td>POST</td><td>/waves</td><td>admin</td></tr>
<tr><td>GET</td><td>/waves/{id}</td><td>any</td></tr>
<tr><td>POST</td><td>/waves/{id}/orders</td><td>student</td></tr>
<tr><td>POST</td><td>/waves/{id}/lock</td><td>admin</td></tr>
<tr><td>GET</td><td>/waves/{id}/trips</td><td>admin, captain</td></tr>
<tr><td>POST</td><td>/orders/{id}/handover</td><td>captain</td></tr>
<tr><td>GET</td><td>/waves/{id}/economics</td><td>admin</td></tr></table>
<h2>Try it</h2><pre>curl -X POST http://127.0.0.1:8080/kitchens \\
  -H "X-API-Key: YOUR_ADMIN_KEY" -H "Content-Type: application/json" \\
  -d '{"name":"Sharma Rolls","market":"Gate 2 Market"}'</pre>
<p class="s">Money is in paise. Cutoff is an epoch time in seconds.</p></body></html>"""


class H(BaseHTTPRequestHandler):
    timeout = 10                                  # no hanging / slow-loris connections
    server_version = "CampusNights"

    def log_message(self, fmt, *a):
        log.info(fmt, *a)

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key")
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

    def send_static(self, status, ctype, data=b""):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        self.end_headers()
        if data:
            self.wfile.write(data)

    def role(self, allowed):
        sent, found = (self.headers.get("X-API-Key") or "").encode(), None
        for r, k in KEYS.items():
            if hmac.compare_digest(sent, k.encode()):
                found = r
        if not found:
            raise ApiError(401, "unauthorized", "missing or invalid API key")
        if found not in allowed:
            raise ApiError(403, "forbidden", "role not permitted")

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
        return d

    def handle_any(self, method):
        try:
            path, hit, seen = urlparse(self.path).path, None, False
            if method == "GET" and path in ("/", "/doc", "/docs"):
                return self.send_static(200, "text/html; charset=utf-8", LANDING.encode())
            if method == "GET" and path == "/favicon.ico":
                return self.send_static(204, "image/x-icon")
            for m, rx, roles, fn in ROUTES:
                mt = rx.fullmatch(path)
                if mt:
                    seen = True
                    if m == method:
                        hit = (roles, fn, mt)
            if not seen:
                raise ApiError(404, "not_found", "no such route")
            if not hit:
                raise ApiError(405, "method_not_allowed", "method not allowed")
            roles, fn, mt = hit
            self.role(roles)
            b = self.body() if method == "POST" else {}
            c = db()
            try:
                status, obj = fn(c, b, *mt.groups())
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


def main():
    logging.basicConfig(level=logging.INFO)
    for r in (A, C, S):
        k = os.environ.get(r.upper() + "_KEY", "")
        if len(k) < 16:
            raise SystemExit(f"{r.upper()}_KEY env var required (>= 16 chars)")
        KEYS[r] = k
    init_db()
    srv = ThreadingHTTPServer((os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8080"))), H)
    srv.daemon_threads = True
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()