"""SIMULATED Swiggy MCP layer + an honest tool-call log.

Nothing in this file talks to mcp.swiggy.com. No OAuth, no tokens, no real orders can happen.
It records what Campus Nights WOULD send to Swiggy's MCP servers, using the real tool names, so the demo is
realistic and honestly labelled:

  EXISTING = a tool that really exists in Swiggy's Builders Club MCP (names checked against mcp.swiggy.com/builders/docs).
             Here it is only simulated.
  PROPOSED = a Campus Nights idea that Swiggy MCP does not offer today (waves, bundled trips, prep sync...).

Facts about the real servers that shape this design (from Swiggy's docs):
  - A real Food cart belongs to ONE restaurant. Campus Nights is what bundles several kitchens into one wave.
  - Builders Club v1 supports cash-on-delivery only and caps a cart at Rs1000. Online payment is on their roadmap.
  - Cancelling an order is not a tool call. Swiggy tells users to call customer care.
"""
import json, zlib

E, P = "existing", "proposed"
TOOLS = {
    # ---- Swiggy Food (mcp.swiggy.com/food) ----
    "get_addresses": ("food", E, "Saved delivery addresses (here: the hostel gate)"),
    "search_restaurants": ("food", E, "Find kitchens near the gate"),
    "get_restaurant_menu": ("food", E, "Menu, variants and add-ons for one restaurant"),
    "update_food_cart": ("food", E, "Stage a cart. Real carts hold ONE restaurant, so we stage one per kitchen"),
    "get_payment_options": ("food", E, "Payment methods. Real v1 = cash on delivery only"),
    "place_food_order": ("food", E, "Place the consolidated order for one kitchen when the wave locks (real cap: Rs1000)"),
    "track_food_order": ("food", E, "Order status and ETA"),
    # ---- Swiggy Instamart (mcp.swiggy.com/im) ----
    "search_products": ("instamart", E, "Find cake, candles, snacks for a Birthday Drop"),
    "update_cart": ("instamart", E, "Stage the Instamart basket"),
    "checkout": ("instamart", E, "Place the Instamart order when the wave locks"),
    # ---- Swiggy Dineout (mcp.swiggy.com/dineout) ----
    "search_restaurants_dineout": ("dineout", E, "Find venues for a club dinner"),
    "get_available_slots": ("dineout", E, "Table slots for 7 days"),
    "book_table": ("dineout", E, "Reserve the table (not idempotent in the real server)"),
    # ---- Campus Nights primitives (NOT in Swiggy MCP today) ----
    "wave.fee_quote": ("campus", P, "Price a cart: wave fee tier, savings, payable total"),
    "wave.join": ("campus", P, "Add a student to a delivery wave; the fee ladder moves"),
    "wave.lock": ("campus", P, "Close the wave at cut-off and freeze the fee for everyone"),
    "wave.fallback": ("campus", P, "Below the minimum size: cancel the wave and refund everyone"),
    "trip.bundle": ("campus", P, "Turn many kitchen pickups into ONE rider loop"),
    "prep.sync": ("campus", P, "Stagger kitchen start times so every bag is ready together"),
    "kitchen.guarantee": ("campus", P, "Top up a kitchen to its guaranteed minimum volume"),
    "gate.handover": ("campus", P, "Captain verifies the pickup code at the hostel gate"),
    "quality.credit": ("campus", P, "Credit a student when food arrives late or cold"),
    "menu.beta_rate": ("campus", P, "Student rating for a Menu Beta item"),
    "split.pay": ("campus", P, "Friend pays their share of a Birthday Drop"),
    "org.invoice": ("campus", P, "Printable GST invoice stub for a club event"),
}

MCP_SCHEMA = """
CREATE TABLE IF NOT EXISTS mcp_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, username TEXT NOT NULL,
  role TEXT NOT NULL, server TEXT NOT NULL, tool TEXT NOT NULL, tag TEXT NOT NULL, wave_id INTEGER,
  req TEXT NOT NULL, res TEXT NOT NULL);
"""


def catalogue():
    return [{"tool": t, "server": s, "tag": g, "about": d} for t, (s, g, d) in TOOLS.items()]


def _short(o, n=900):
    s = json.dumps(o, separators=(",", ":"), default=str)
    return s if len(s) <= n else s[:n - 3] + "..."


def log_call(c, ts, u, tool, args, data, wave_id=None, dedupe=0):
    """Record one simulated tool call. u=None means the system itself (lock job)."""
    server, tag, _ = TOOLS[tool]
    name, role = (u["username"], u["role"]) if u else ("system", "system")
    if dedupe and c.execute("SELECT 1 FROM mcp_log WHERE username=? AND tool=? AND ts>?", (name, tool, ts - dedupe)).fetchone():
        return
    req = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": tool, "arguments": args}}
    res = {"result": {"success": True, "simulated": True, "data": data}}
    c.execute("INSERT INTO mcp_log(ts,username,role,server,tool,tag,wave_id,req,res) VALUES(?,?,?,?,?,?,?,?,?)",
              (ts, name, role, server, tool, tag, wave_id, _short(req), _short(res)))
    c.execute("DELETE FROM mcp_log WHERE id < (SELECT MAX(id) - 400 FROM mcp_log)")


def recent(c, u, limit=40):
    """Students only see their own calls. Captains and admins see everything."""
    if u["role"] == "student":
        rows = c.execute("SELECT * FROM mcp_log WHERE username=? ORDER BY id DESC LIMIT ?", (u["username"], limit)).fetchall()
    else:
        rows = c.execute("SELECT * FROM mcp_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        try:
            args = json.loads(r["req"])["params"]["arguments"]
            data = json.loads(r["res"])["result"]["data"]
        except (ValueError, KeyError):
            args, data = {}, {}
        out.append({"id": r["id"], "ts": r["ts"], "user": r["username"], "server": r["server"], "tool": r["tool"],
                    "tag": r["tag"], "wave_id": r["wave_id"], "args": args, "data": data})
    return out


# ---- Instamart catalogue (SIMULATED data, prices are made up) ----
INSTAMART = [
    {"sku": "IM-CAKE-CHOC", "name": "Chocolate truffle cake, 500 g", "price_paise": 45000, "cat": "cake"},
    {"sku": "IM-CAKE-PINE", "name": "Pineapple cake, 500 g", "price_paise": 39900, "cat": "cake"},
    {"sku": "IM-CNDL-10", "name": "Birthday candles, pack of 10", "price_paise": 4900, "cat": "candles"},
    {"sku": "IM-BLN-25", "name": "Balloons, pack of 25", "price_paise": 9900, "cat": "decor"},
    {"sku": "IM-POP-6", "name": "Party poppers, pack of 6", "price_paise": 12900, "cat": "decor"},
    {"sku": "IM-CHIP-PARTY", "name": "Chips party pack", "price_paise": 6000, "cat": "snacks"},
    {"sku": "IM-COLA-2L", "name": "Cold drink, 2 litre", "price_paise": 9500, "cat": "drinks"},
    {"sku": "IM-PLATE-25", "name": "Paper plates, pack of 25", "price_paise": 5500, "cat": "snacks"},
]
INSTAMART_BY_SKU = {p["sku"]: p for p in INSTAMART}


def search_products(q):
    q = (q or "").strip().lower()
    words = q.split()
    hits = [p for p in INSTAMART if not words or any(w in p["name"].lower() or w in p["cat"] for w in words)]
    return hits or INSTAMART[:3]


# ---- Dineout venues (SIMULATED, fictional) ----
DINEOUT = [
    {"id": "DO-101", "name": "Terrace Grill (sample)", "cuisine": "North Indian, Grill", "area": "Civil Lines",
     "per_head_paise": 59900},
    {"id": "DO-102", "name": "Lotus Kitchen (sample)", "cuisine": "Chinese, Asian", "area": "Mall Road",
     "per_head_paise": 49900},
    {"id": "DO-103", "name": "Bella Pizzeria (sample)", "cuisine": "Italian, Pizza", "area": "Swaroop Nagar",
     "per_head_paise": 44900},
    {"id": "DO-104", "name": "Dastarkhwan (sample)", "cuisine": "Mughlai, Biryani", "area": "Old City",
     "per_head_paise": 39900},
]
DINEOUT_BY_ID = {v["id"]: v for v in DINEOUT}
SLOT_TIMES = ["19:00", "20:30", "21:30"]


def search_dineout(q):
    q = (q or "").strip().lower()
    words = q.split()
    hits = [v for v in DINEOUT if not words or any(w in (v["name"] + " " + v["cuisine"]).lower() for w in words)]
    return hits or DINEOUT


def seats_for(venue_id, date, time):
    """Deterministic fake availability so a demo is repeatable: 12 to 60 seats."""
    return 12 + zlib.crc32(f"{venue_id}|{date}|{time}".encode()) % 49


def available_slots(venue_id, date):
    return [{"time": t, "seats": seats_for(venue_id, date, t)} for t in SLOT_TIMES]
