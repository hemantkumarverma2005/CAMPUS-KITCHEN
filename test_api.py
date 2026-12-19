import json, os, sqlite3, tempfile, threading, time, unittest, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer

os.environ["CN_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
import server, econ, mcp_sim

server.PBKDF2_ITERS = 1000          # fast hashing for tests
server.init_db()
os.environ["ADMIN_PASSWORD"] = "admin-pass-123"
_c = server.db(); server.bootstrap(_c); _c.close()
SRV = ThreadingHTTPServer(("127.0.0.1", 0), server.H); SRV.daemon_threads = True
threading.Thread(target=SRV.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{SRV.server_address[1]}"


def call(method, path, body=None, tok=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None)
    if body is not None: req.add_header("Content-Type", "application/json")
    if tok: req.add_header("Authorization", "Bearer " + tok)
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, (json.loads(raw) if raw else {})


def signup(un, hostel="H1"):
    s, d = call("POST", "/auth/signup", {"name": un.title(), "username": un, "hostel": hostel, "password": "password1"})
    assert s == 201, d
    return d["token"]


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        econ.MIN_WAVE_ORDERS = 1    # most tests lock tiny waves; the fallback test raises it on purpose
        cls.admin = call("POST", "/auth/login", {"username": "admin", "password": "admin-pass-123"})[1]["token"]
        mk = lambda n, m, p: call("POST", "/kitchens", {"name": n, "market": m, "prep_minutes": p}, cls.admin)[1]["id"]
        cls.k1, cls.k2 = mk("Rolls", "Gate 2 Market", 10), mk("Chai", "Main Market", 5)
        cls.k3, cls.k4 = mk("Biryani", "Main Market", 30), mk("Extra", "Gate 2 Market", 8)
        item = lambda k, n, p, **kw: call("POST", f"/kitchens/{k}/items", {"name": n, "price_paise": p, **kw}, cls.admin)[1]["id"]
        cls.i1, cls.i2, cls.i3, cls.i4 = item(cls.k1, "Roll", 8000), item(cls.k2, "Chai", 2000), item(cls.k3, "Biryani", 18000, beta=True), item(cls.k4, "Extra", 5000)
        call("POST", "/staff", {"name": "Cap", "username": "cap1", "password": "captain-pw1"}, cls.admin)
        cls.cap = call("POST", "/auth/login", {"username": "cap1", "password": "captain-pw1"})[1]["token"]

    @classmethod
    def tearDownClass(cls):
        econ.MIN_WAVE_ORDERS = 5

    def wave(self, cap=10, ttl=3600, kind="regular"):
        return call("POST", "/waves", {"hostel": "H1", "capacity": cap, "cutoff": time.time() + ttl, "kind": kind}, self.admin)[1]["id"]

    def order(self, tok, w, items=None, **extra):
        items = items or [{"item_id": self.i1, "qty": 1}]
        return call("POST", f"/waves/{w}/orders", {"items": items, **extra}, tok)

    # ---------- unchanged behaviour ----------
    def test_auth_and_roles(self):
        self.assertEqual(call("GET", "/waves")[0], 401)
        stu = signup("auth_s1")
        self.assertEqual(call("POST", "/kitchens", {"name": "x", "market": "y"}, stu)[0], 403)
        self.assertEqual(call("GET", "/waves/1/orders", None, stu)[0], 403)
        self.assertEqual(call("POST", "/auth/signup", {"name": "A", "username": "auth_s1", "hostel": "H", "password": "password1"})[0], 409)
        self.assertEqual(call("POST", "/auth/signup", {"name": "A", "username": "short1", "hostel": "H", "password": "123"})[0], 422)
        self.assertEqual(call("GET", "/me", None, stu)[1]["user"]["role"], "student")
        call("POST", "/auth/logout", {}, stu)
        self.assertEqual(call("GET", "/me", None, stu)[0], 401)

    def test_login_throttle(self):
        for _ in range(5): s, _d = call("POST", "/auth/login", {"username": "nobody1", "password": "bad"})
        self.assertEqual(s, 401)
        self.assertEqual(call("POST", "/auth/login", {"username": "nobody1", "password": "bad"})[0], 429)

    def test_full_flow(self):
        w = self.wave()
        stu = signup("flow_s1")
        waves = call("GET", "/waves", None, stu)[1]["waves"]
        self.assertTrue(any(x["id"] == w and x["my_order_id"] is None for x in waves))
        body = {"items": [{"item_id": self.i1, "qty": 2}, {"item_id": self.i2, "qty": 1}]}
        s, o = call("POST", f"/waves/{w}/orders", body, stu)
        self.assertEqual((s, o["total_paise"], o["fee_paise"], o["payable_paise"]), (201, 18000, 3000, 21000))
        self.assertEqual(call("POST", f"/waves/{w}/orders", body, stu)[0], 200)          # idempotent replay
        self.assertEqual(call("POST", f"/waves/{w}/orders", {"items": [{"item_id": self.i1, "qty": 1}]}, stu)[1]["error"]["code"], "already_ordered")
        mine = call("GET", "/my/orders", None, stu)[1]["orders"][0]
        self.assertEqual((mine["code"], len(mine["kitchens"]), mine["stage"]), (o["code"], 2, "placed"))
        self.assertEqual(call("POST", f"/waves/{w}/handover", {"code": o["code"]}, self.cap)[1]["error"]["code"], "wave_not_locked")
        call("POST", f"/waves/{w}/lock", {}, self.admin); call("POST", f"/waves/{w}/lock", {}, self.admin)
        trips = call("GET", f"/waves/{w}/trips", None, self.cap)[1]["trips"]
        self.assertEqual((len(trips), trips[0]["rider_count"], len(trips[0]["stops"])), (1, 1, 2))   # ONE rider loop, two markets
        listing = call("GET", f"/waves/{w}/orders", None, self.cap)[1]
        self.assertNotIn("code", listing["orders"][0])                                       # captain can't read codes
        self.assertEqual(call("POST", f"/waves/{w}/handover", {"code": "zzzzzz"}, self.cap)[1]["error"]["code"], "bad_code")
        s, h = call("POST", f"/waves/{w}/handover", {"code": o["code"].upper()}, self.cap)
        self.assertEqual((s, h["name"], h["already"], h["handed_out"]), (200, "Flow_S1", False, 1))
        self.assertTrue(call("POST", f"/waves/{w}/handover", {"code": o["code"]}, self.cap)[1]["already"])
        self.assertEqual(call("GET", "/my/orders", None, stu)[1]["orders"][0]["status"], "handed_out")
        e = call("GET", f"/waves/{w}/economics", None, self.admin)[1]
        # 20% commission on Rs180 food + the Rs30 fee that was really charged (the old build counted a fee nobody paid)
        self.assertEqual((e["orders"], e["gmv_paise"], e["trips"], e["revenue_paise"]), (1, 18000, 1, 3600 + 3000))

    def test_menu_prices_and_validation(self):
        stu = signup("val_s1"); w = self.wave()
        self.assertEqual(call("POST", f"/waves/{w}/orders", {"items": [{"item_id": 99999, "qty": 1}]}, stu)[1]["error"]["code"], "item_unavailable")
        self.assertEqual(call("POST", f"/waves/{w}/orders", {"items": []}, stu)[0], 422)
        self.assertEqual(call("POST", f"/waves/{w}/orders", {"items": [{"item_id": self.i1, "qty": 1}], "payment": {"method": "cash"}}, stu)[0], 422)
        menu = call("GET", "/menu", None, stu)[1]["kitchens"]
        self.assertTrue(all(k["items"] for k in menu))
        self.assertTrue(all("prep_minutes" in k for k in menu))

    def test_capacity_race(self):
        w = self.wave(cap=3)
        toks = [signup(f"race_{i}") for i in range(10)]
        with ThreadPoolExecutor(10) as ex:
            res = list(ex.map(lambda t: self.order(t, w)[0], toks))
        self.assertEqual(sorted(res), [201] * 3 + [409] * 7)

    def test_autolock_after_cutoff(self):
        w = self.wave(); stu = signup("late_s1")
        real = server.now
        server.now = lambda: real() + 7200
        try:
            self.assertEqual(call("GET", f"/waves/{w}", None, stu)[1]["status"], "locked")
            self.assertEqual(self.order(stu, w)[1]["error"]["code"], "wave_closed")
        finally:
            server.now = real

    def test_static_and_traversal(self):
        for p in ("/", "/css/app.css", "/js/app.js", "/js/mcp.js", "/js/layers.js", "/docs"):
            try: urllib.request.urlopen(BASE + p).read()
            except urllib.error.HTTPError as e: self.fail(f"{p}: {e.code}")
        self.assertEqual(call("GET", "/../server.py")[0], 404)
        self.assertEqual(call("GET", "/demo.html")[0], 404)
        self.assertEqual(urllib.request.urlopen(BASE + "/favicon.ico").status, 204)      # no more console 404

    # ---------- wave pricing ----------
    def test_fee_ladder_and_final_fee_refund(self):
        w = self.wave(cap=20); toks = [signup(f"lad_{i}") for i in range(10)]
        paid = [self.order(t, w)[1]["fee_paise"] for t in toks]
        self.assertEqual(paid, [3000, 3000, 2500, 2500, 2000, 2000, 2000, 1500, 1500, 1000])   # falls as the wave fills
        info = call("GET", f"/waves/{w}", None, toks[0])[1]
        self.assertEqual((info["fee_now_paise"], info["next_tier"]), (1000, None))
        call("POST", f"/waves/{w}/lock", {}, self.admin)
        first = call("GET", "/my/orders", None, toks[0])[1]["orders"][0]
        self.assertEqual((first["fee_paid_paise"], first["fee_final_paise"], first["refund_paise"]), (3000, 1000, 2000))
        last = call("GET", "/my/orders", None, toks[9])[1]["orders"][0]
        self.assertEqual(last["refund_paise"], 0)
        e = call("GET", f"/waves/{w}/economics", None, self.admin)[1]
        self.assertEqual(e["wave_fees_paise"], 10 * 1000)                                      # everyone settles at the final fee

    def test_minimum_wave_fallback(self):
        econ.MIN_WAVE_ORDERS = 5
        try:
            w = self.wave(); a, b = signup("min_a"), signup("min_b")
            self.order(a, w); self.order(b, w)
            self.assertTrue(call("GET", f"/waves/{w}/economics", None, self.admin)[1]["below_min"])
            self.assertEqual(call("POST", f"/waves/{w}/lock", {}, self.admin)[1]["status"], "cancelled")
            self.assertEqual(call("GET", f"/waves/{w}/trips", None, self.cap)[1]["trips"], [])       # no rider sent
            self.assertEqual(call("POST", f"/waves/{w}/handover", {"code": "abcdef"}, self.cap)[1]["error"]["code"], "wave_cancelled")
            o = call("GET", "/my/orders", None, a)[1]["orders"][0]
            self.assertEqual((o["stage"], o["cancelled_refund_paise"]), ("cancelled", 8000 + 3000))
            self.assertEqual(call("GET", f"/waves/{w}/economics", None, self.admin)[1]["net_paise"], 0)
            self.assertEqual(self.order(signup("min_c"), w)[1]["error"]["code"], "wave_closed")
        finally:
            econ.MIN_WAVE_ORDERS = 1

    def test_quote_matches_order_and_has_no_side_effects(self):
        w = self.wave(); stu = signup("quote_s1")
        for i in range(3):                                   # a lone student shares nothing, so give the wave some company
            self.order(signup(f"quote_x{i}"), w, [{"item_id": self.i1, "qty": 1}, {"item_id": self.i2, "qty": 1}])
        items = [{"item_id": self.i1, "qty": 1}, {"item_id": self.i2, "qty": 1}, {"item_id": self.i3, "qty": 1}]
        s, q = call("POST", f"/waves/{w}/quote", {"items": items}, stu)
        self.assertEqual(s, 200)
        self.assertEqual(call("GET", "/my/orders", None, stu)[1]["orders"], [])
        self.assertEqual(call("GET", f"/waves/{w}", None, stu)[1]["orders"], 3)
        self.assertEqual((q["food_paise"], q["fee_paise"], q["payable_paise"]), (28000, 2500, 30500))   # would be the 4th joiner
        self.assertEqual(len(q["kitchens"]), 3)
        self.assertGreater(q["trip"]["km_saved"], 0)                                           # bundling visibly saves km
        self.assertGreater(q["trip"]["solo_km"], q["trip"]["your_share_km"])
        s, o = self.order(stu, w, items)
        self.assertEqual(o["payable_paise"], q["payable_paise"])

    def test_max_three_kitchens(self):
        w = self.wave(); stu = signup("four_s1")
        four = [{"item_id": i, "qty": 1} for i in (self.i1, self.i2, self.i3, self.i4)]
        self.assertEqual(self.order(stu, w, four)[1]["error"]["code"], "too_many_kitchens")
        self.assertEqual(call("POST", f"/waves/{w}/quote", {"items": four}, stu)[1]["error"]["code"], "too_many_kitchens")

    def test_one_rider_loop_and_prep_sync(self):
        w = self.wave(); stu = signup("loop_s1")
        self.order(stu, w, [{"item_id": self.i1, "qty": 1}, {"item_id": self.i2, "qty": 1}, {"item_id": self.i3, "qty": 1}])
        for i in range(2):
            self.order(signup(f"loop_x{i}"), w, [{"item_id": self.i1, "qty": 1}, {"item_id": self.i3, "qty": 1}])
        call("POST", f"/waves/{w}/lock", {}, self.admin)
        t = call("GET", f"/waves/{w}/trips", None, self.admin)[1]["trips"]
        self.assertEqual(len(t), 1)
        t = t[0]
        self.assertEqual(t["rider_count"], 1)
        self.assertEqual(t["route"], ["Gate 2 Market", "Main Market"])                         # nearest market first, then the far one
        self.assertEqual([s["name"] for s in t["stops"]], ["Rolls", "Biryani", "Chai"])
        by = {s["name"]: s for s in t["stops"]}
        self.assertEqual(by["Biryani"]["fire_at"], t["ready_at"] - 30 * 60)                    # slowest kitchen starts first
        self.assertEqual(by["Chai"]["fire_at"], t["ready_at"] - 5 * 60)                        # quick kitchen waits, so all finish together
        self.assertEqual({s["ready_at"] for s in t["stops"]}, {t["ready_at"]})
        self.assertGreater(t["km"]["status_quo"], t["km"]["bundled"])
        o = call("GET", "/my/orders", None, stu)[1]["orders"][0]
        self.assertEqual(o["stage"], "cooking")
        self.assertEqual({k["name"]: k["state"] for k in o["kitchens"]}["Biryani"], "cooking")

    def test_quality_credit_hits_economics(self):
        w = self.wave(); stu = signup("late_c1"); o = self.order(stu, w)[1]
        call("POST", f"/waves/{w}/lock", {}, self.admin)
        h = call("POST", f"/waves/{w}/handover", {"code": o["code"], "late": True}, self.cap)[1]
        self.assertEqual(h["credit_paise"], econ.QUALITY_CREDIT)
        self.assertEqual(call("POST", f"/waves/{w}/handover", {"code": o["code"], "late": True}, self.cap)[1]["credit_paise"], econ.QUALITY_CREDIT)   # only once
        e = call("GET", f"/waves/{w}/economics", None, self.admin)[1]
        self.assertEqual(e["quality_credits_paise"], econ.QUALITY_CREDIT)
        self.assertEqual(call("GET", "/my/orders", None, stu)[1]["orders"][0]["credit_paise"], econ.QUALITY_CREDIT)

    def test_status_quo_comparison_and_volume_guarantee(self):
        w = self.wave(cap=20); toks = [signup(f"eco_{i}") for i in range(10)]
        for t in toks:
            self.order(t, w, [{"item_id": self.i1, "qty": 2}, {"item_id": self.i2, "qty": 1}, {"item_id": self.i3, "qty": 1}])
        call("POST", f"/waves/{w}/lock", {}, self.admin)
        e = call("GET", f"/waves/{w}/economics", None, self.admin)[1]
        self.assertGreater(e["net_per_order_paise"], e["status_quo"]["net_per_order_paise"])   # pooling beats going solo
        self.assertGreater(e["km_saved_pct"], 50)
        self.assertEqual(e["guarantee_topup_paise"], max(0, econ.KITCHEN_GUARANTEE - 10 * 1 * 2000))   # Chai kitchen sold Rs200 -> topped up to its guarantee
        self.assertGreater(e["guarantee_topup_paise"], 0)
        self.assertIn("rider_cost_saved_paise", e)

    # ---------- admin validation ----------
    def test_slot_needs_a_prep_buffer(self):
        c = time.time() + 3600
        self.assertEqual(call("POST", "/waves", {"hostel": "H1", "capacity": 5, "cutoff": c, "drop_at": c}, self.admin)[0], 422)
        self.assertEqual(call("POST", "/waves", {"hostel": "H1", "capacity": 5, "cutoff": c, "drop_at": c + 600}, self.admin)[0], 201)
        d = call("POST", "/waves", {"hostel": "H1", "capacity": 5, "cutoff": c}, self.admin)[1]
        self.assertEqual(d["drop_at"] - c, 40 * 60)                                            # 40 minute default lock window
        self.assertEqual(call("POST", "/waves", {"hostel": "H1", "capacity": 5, "cutoff": c, "kind": "nope"}, self.admin)[0], 422)

    # ---------- layers ----------
    def test_birthday_drop(self):
        reg, bday = self.wave(), self.wave(kind="birthday"); stu = signup("bd_s1")
        bd = {"celebrant": "Riya", "message": "Happy bday!", "split": 4, "addons": [{"sku": "IM-CAKE-CHOC", "qty": 1}, {"sku": "IM-CNDL-10", "qty": 1}]}
        self.assertEqual(self.order(stu, reg, birthday=bd)[1]["error"]["code"], "not_birthday_slot")
        self.assertEqual(self.order(stu, bday, birthday={**bd, "addons": [{"sku": "FAKE", "qty": 1}]})[1]["error"]["code"], "invalid_field")
        s, o = self.order(stu, bday, birthday=bd)
        self.assertEqual((s, o["addons_paise"], o["payable_paise"]), (201, 45000 + 4900, 8000 + 49900 + 3000))
        mine = call("GET", "/my/orders", None, stu)[1]["orders"][0]["birthday"]
        self.assertEqual((mine["celebrant"], mine["split_n"], len(mine["addons"])), ("Riya", 4, 2))
        self.assertEqual([s["paid"] for s in mine["shares"]], [True, False, False, False])
        self.assertEqual(mine["share_paise"], -(-o["payable_paise"] // 4))
        self.assertEqual(call("POST", f"/my/orders/{o['order_id']}/split/1/pay", {}, stu)[1], {"paid": 2, "total": 4})
        self.assertEqual(call("POST", f"/my/orders/{o['order_id']}/split/9/pay", {}, stu)[0], 404)
        call("POST", f"/waves/{bday}/lock", {}, self.admin)
        h = call("POST", f"/waves/{bday}/handover", {"code": o["code"]}, self.cap)[1]
        self.assertEqual(h["birthday"]["celebrant"], "Riya")                                   # captain knows there is a cake
        im = call("POST", "/mcp/instamart/search_products", {"query": "cake"}, stu)[1]
        self.assertTrue(im["simulated"] and im["products"][0]["cat"] == "cake")

    def test_menu_beta_rating_and_scorecard(self):
        w = self.wave(); stu = signup("rate_s1"); o = self.order(stu, w, [{"item_id": self.i3, "qty": 2}])[1]
        self.assertEqual(call("POST", f"/my/orders/{o['order_id']}/rate", {"ratings": [{"kitchen_id": self.k3, "stars": 5}]}, stu)[1]["error"]["code"], "not_delivered")
        call("POST", f"/waves/{w}/lock", {}, self.admin)
        call("POST", f"/waves/{w}/handover", {"code": o["code"]}, self.cap)
        bad = call("POST", f"/my/orders/{o['order_id']}/rate", {"ratings": [{"kitchen_id": self.k1, "stars": 5}]}, stu)
        self.assertEqual(bad[0], 422)                                                           # not a kitchen in this order
        self.assertEqual(call("POST", f"/my/orders/{o['order_id']}/rate", {"ratings": [{"kitchen_id": self.k3, "stars": 9}]}, stu)[0], 422)
        self.assertEqual(call("POST", f"/my/orders/{o['order_id']}/rate", {"ratings": [{"kitchen_id": self.k3, "stars": 4, "comment": "good"}]}, stu)[0], 200)
        self.assertEqual(call("GET", "/my/orders", None, stu)[1]["orders"][0]["rated"][str(self.k3)]["stars"], 4)
        self.assertEqual(call("GET", "/brand/scorecard", None, stu)[0], 403)
        sc = {k["name"]: k for k in call("GET", "/brand/scorecard", None, self.admin)[1]["kitchens"]}["Biryani"]
        self.assertEqual((sc["ratings"], sc["avg_stars"]), (1, 4.0))
        self.assertEqual(sc["beta_items"][0]["name"], "Biryani")
        self.assertGreaterEqual(sc["beta_items"][0]["sold"], 2)

    def test_campus_org_events_and_invoice(self):
        stu, other = signup("org_s1"), signup("org_s2")
        v = call("POST", "/mcp/dineout/search_restaurants_dineout", {"query": "biryani"}, stu)[1]["venues"][0]
        self.assertTrue(v["id"].startswith("DO-"))
        sl = call("POST", "/mcp/dineout/get_available_slots", {"venue_id": v["id"], "date": "2026-12-25"}, stu)[1]["slots"]
        self.assertEqual(len(sl), 3)
        self.assertEqual(call("POST", "/mcp/dineout/get_available_slots", {"venue_id": v["id"], "date": "25-12-2026"}, stu)[0], 422)
        s, e = call("POST", "/events", {"club": "Robotics Club", "venue_id": v["id"], "day": "2026-12-25", "slot": sl[0]["time"], "party": 10}, stu)
        self.assertEqual(s, 201)
        sub = v["per_head_paise"] * 10
        self.assertEqual((e["subtotal_paise"], e["cgst_paise"], e["sgst_paise"]), (sub, sub * 25 // 1000, sub * 25 // 1000))
        self.assertEqual(e["total_paise"], sub + 2 * (sub * 25 // 1000))
        self.assertIn("SAMPLE", e["notice"])
        self.assertEqual(call("GET", f"/events/{e['id']}", None, stu)[0], 200)
        self.assertEqual(call("GET", f"/events/{e['id']}", None, other)[0], 404)              # someone else's invoice
        self.assertEqual(call("GET", f"/events/{e['id']}", None, self.admin)[0], 200)
        self.assertEqual(call("POST", "/events", {"club": "X", "venue_id": v["id"], "day": "2026-12-25", "slot": sl[0]["time"], "party": 500}, stu)[0], 422)
        self.assertEqual(len(call("GET", "/events", None, stu)[1]["events"]), 1)

    # ---------- simulated Swiggy MCP ----------
    def test_mcp_log_is_honest_and_scoped(self):
        w = self.wave(); a, b = signup("mcp_a"), signup("mcp_b")
        call("GET", "/menu", None, a)
        call("POST", f"/waves/{w}/quote", {"items": [{"item_id": self.i1, "qty": 1}]}, a)
        self.order(a, w, [{"item_id": self.i1, "qty": 1}, {"item_id": self.i2, "qty": 1}])
        log = call("GET", "/mcp/log", None, a)[1]
        self.assertTrue(log["simulated"])
        tools = {c["tool"]: c for c in log["calls"]}
        for t in ("get_addresses", "search_restaurants", "get_restaurant_menu", "update_food_cart", "get_payment_options", "wave.fee_quote", "wave.join"):
            self.assertIn(t, tools, t)
        self.assertEqual(tools["update_food_cart"]["tag"], "existing")                          # a real Swiggy tool name
        self.assertEqual(tools["wave.join"]["tag"], "proposed")                                 # our own idea, labelled as such
        self.assertEqual(tools["wave.join"]["server"], "campus")
        self.assertTrue(all(c["user"] == "mcp_a" for c in log["calls"]))                        # students see only their own calls
        self.assertEqual(call("GET", "/mcp/log", None, b)[1]["calls"], [])
        call("POST", f"/waves/{w}/lock", {}, self.admin)
        sys_calls = {c["tool"] for c in call("GET", "/mcp/log", None, self.admin)[1]["calls"] if c["user"] == "system"}
        for t in ("wave.lock", "trip.bundle", "prep.sync", "place_food_order"):
            self.assertIn(t, sys_calls, t)
        cat = call("GET", "/mcp/tools", None, a)[1]
        self.assertTrue(cat["simulated"])
        tags = {t["tool"]: t["tag"] for t in cat["tools"]}
        self.assertEqual((tags["place_food_order"], tags["trip.bundle"], tags["prep.sync"]), ("existing", "proposed", "proposed"))
        self.assertTrue(all(t["server"] == "campus" for t in cat["tools"] if t["tag"] == "proposed"))

    def test_simulator(self):
        self.assertTrue(call("POST", "/simulate", {"orders": 2, "aov_paise": 28000, "kitchens_per_order": 3, "markets": 2, "min_wave": 5}, self.admin)[1]["cancelled"])
        r = call("POST", "/simulate", {"orders": 10, "aov_paise": 28000, "kitchens_per_order": 3, "markets": 2, "min_wave": 5}, self.admin)[1]
        self.assertFalse(r["cancelled"])
        self.assertEqual(r["fee_each_paise"], 1000)
        self.assertGreater(r["net_per_order_paise"], r["status_quo"]["net_per_order_paise"])
        small = call("POST", "/simulate", {"orders": 2, "aov_paise": 28000, "kitchens_per_order": 3, "markets": 2, "min_wave": 1}, self.admin)[1]
        self.assertFalse(small["cancelled"])                                                    # the slider changes the outcome
        self.assertEqual(call("POST", "/simulate", {"orders": 10, "aov_paise": 28000, "kitchens_per_order": 9, "markets": 2}, self.admin)[0], 422)
        self.assertEqual(call("POST", "/simulate", {"orders": 10, "aov_paise": 28000, "kitchens_per_order": 3, "markets": 2}, self.cap)[0], 403)

    # ---------- econ model ----------
    def test_econ_pure_functions(self):
        self.assertEqual([econ.wave_fee(n) for n in (0, 1, 2, 3, 5, 8, 9, 10, 40)], [3000, 3000, 3000, 2500, 2000, 1500, 1500, 1000, 1000])
        self.assertEqual(econ.next_tier(9), {"at": 10, "fee_paise": 1000, "more": 1})
        self.assertIsNone(econ.next_tier(10))
        self.assertEqual(econ.route_km({}), 0)
        self.assertLess(econ.route_km({"Gate 2 Market": 2, "Main Market": 1}), 2 * 4.0 * 2 + 2 * 8.0)   # a loop beats 3 separate rides
        self.assertEqual(econ.riders_needed(1), 1)
        self.assertEqual(econ.riders_needed(21), 2)


class DbTests(unittest.TestCase):
    def setUp(self):
        self.old = server.DB_PATH
        server.DB_PATH = os.path.join(tempfile.mkdtemp(), "x.db")

    def tearDown(self):
        server.DB_PATH = self.old

    def test_old_database_is_upgraded(self):
        c = sqlite3.connect(server.DB_PATH)       # the schema from the first release
        c.executescript("""CREATE TABLE waves(id INTEGER PRIMARY KEY, hostel TEXT NOT NULL, cutoff REAL NOT NULL, capacity INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open');
        CREATE TABLE orders(id INTEGER PRIMARY KEY, wave_id INTEGER, student_id TEXT, req_hash TEXT, total INTEGER, code TEXT, status TEXT DEFAULT 'placed');
        CREATE TABLE kitchens(id INTEGER PRIMARY KEY, name TEXT, market TEXT);
        INSERT INTO kitchens VALUES(1,'Old','M');""")
        c.commit(); c.close()
        server.init_db()
        c = server.db()
        cols = lambda t: {r["name"] for r in c.execute(f"PRAGMA table_info({t})")}
        self.assertTrue({"drop_at", "locked_at", "kind"} <= cols("waves"))
        self.assertTrue({"fee", "fee_final", "credit", "addons", "pay_ref"} <= cols("orders"))
        self.assertEqual(c.execute("SELECT prep_minutes FROM kitchens").fetchone()[0], 15)
        c.close()
        server.init_db()                           # running it twice is harmless

    def test_demo_seed_is_alive_and_safe(self):
        server.init_db()
        os.environ["CN_DEMO"] = "1"
        try:
            c = server.db(); server.bootstrap(c)
            waves = c.execute("SELECT * FROM waves WHERE status='open' ORDER BY cutoff").fetchall()
            self.assertEqual(len(waves), 3)
            self.assertEqual(sorted(w["kind"] for w in waves), ["birthday", "regular", "regular"])
            for w in waves:                         # nightly drops, each locking 40 minutes earlier
                self.assertEqual(w["drop_at"] - w["cutoff"], 40 * 60)
                self.assertGreater(w["cutoff"], time.time())
            counts = sorted(server.wave_json(c, w)["orders"] for w in waves)
            self.assertEqual(counts, [5, 8, 9])
            self.assertTrue(all(server.wave_json(c, w)["orders"] >= 5 for w in waves))        # none starts below the minimum
            hist = c.execute("SELECT * FROM waves WHERE status='locked'").fetchone()
            self.assertEqual(server.economics(c, {}, None, hist["id"])[1]["orders"], 10)
            self.assertGreater(server.economics(c, {}, None, hist["id"])[1]["net_paise"], 0)  # positive on launch
            self.assertEqual(c.execute("SELECT COUNT(*) FROM mcp_log").fetchone()[0], 0)       # demo starts with a clean log
            self.assertGreater(c.execute("SELECT COUNT(*) FROM ratings").fetchone()[0], 5)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM menu_items WHERE beta=1").fetchone()[0], 2)
            self.assertFalse(server.check_pw("", "!") or server.check_pw("!", "!"))             # seeded students can't be logged into
            self.assertIsNotNone(c.execute("SELECT 1 FROM users WHERE username='student'").fetchone())
            c.close()
        finally:
            os.environ.pop("CN_DEMO", None)


if __name__ == "__main__":
    unittest.main()
