"""Campus Nights pricing, route and unit-economics model. Pure functions, no database.

EVERY NUMBER IN THIS FILE IS A PLACEHOLDER ASSUMPTION for the prototype.
Replace them with real data before you quote any result. The UI labels them PLACEHOLDER.
Money is integer paise. Distances are kilometres.
"""
import math

# ---- wave pricing: the fee falls as more students join the same wave ----
FEE_TIERS = [(0, 3000), (3, 2500), (5, 2000), (8, 1500), (10, 1000)]   # (orders in wave >= n, fee paise): Rs30 -> Rs10
MIN_WAVE_ORDERS = 5          # below this a wave is cancelled and everyone is refunded
MAX_KITCHENS = 3             # kitchens one student can mix in a single order (one rider loop)
LOCK_MIN = 40                # minutes between order cut-off and gate delivery
RIDER_CAPACITY = 20          # orders one rider can carry in one loop

# ---- money assumptions ----
COMMISSION_BP = 2000         # 20% of food sales
LEAKAGE_BP = 200             # 2% of food sales lost to wastage / refunds
QUALITY_CREDIT = 2000        # Rs20 credit when food arrives late or cold
KITCHEN_GUARANTEE = 30000    # we guarantee each kitchen at least Rs300 of food sales per wave it serves (a Rs20-chai kitchen can't reach more)
RIDER_BASE, RIDER_PER_KM = 4000, 600     # Rs40 per rider run + Rs6 per km
STATUS_QUO_FEE = 4900        # what a solo late-night delivery fee looks like today (Rs49)

# ---- distances (km from the hostel gate) ----
MARKET_KM = {"gate 2 market": 4.0, "main market": 8.0}
DEFAULT_MARKET_KM, INTER_MARKET_HOP, KITCHEN_HOP = 5.0, 1.0, 0.3


def assumptions():
    return {"commission_bp": COMMISSION_BP, "leakage_bp": LEAKAGE_BP, "quality_credit_paise": QUALITY_CREDIT,
            "kitchen_guarantee_paise": KITCHEN_GUARANTEE, "rider_base_paise": RIDER_BASE,
            "rider_per_km_paise": RIDER_PER_KM, "status_quo_fee_paise": STATUS_QUO_FEE,
            "rider_capacity": RIDER_CAPACITY, "min_wave_orders": MIN_WAVE_ORDERS,
            "fee_tiers": [{"at": a, "fee_paise": f} for a, f in FEE_TIERS]}


def wave_fee(n):
    """Fee each student pays when the wave holds n orders."""
    fee = FEE_TIERS[0][1]
    for at, f in FEE_TIERS:
        if n >= at:
            fee = f
    return fee


def next_tier(n):
    for at, f in FEE_TIERS:
        if at > n:
            return {"at": at, "fee_paise": f, "more": at - n}
    return None


def market_km(m):
    return MARKET_KM.get((m or "").strip().lower(), DEFAULT_MARKET_KM)


def route_km(markets):
    """One rider loop: gate -> nearest market -> ... -> farthest market -> gate.
    markets: {market_name: kitchen_count}."""
    if not markets:
        return 0.0
    order = sorted(markets, key=lambda m: (market_km(m), m))
    km = market_km(order[0])
    for a, b in zip(order, order[1:]):
        km += abs(market_km(b) - market_km(a)) + INTER_MARKET_HOP
    km += market_km(order[-1])
    km += sum(max(0, k - 1) for k in markets.values()) * KITCHEN_HOP
    return round(km, 1)


def rider_cost(km):
    return RIDER_BASE + round(km * RIDER_PER_KM)


def riders_needed(n):
    return math.ceil(n / RIDER_CAPACITY) if n > 0 else 0


def wave_econ(n, gmv, fees, credits, kitchens, per_order):
    """Unit economics of one wave vs the status quo.
    kitchens: {kitchen_id: (market, food_paise)}   per_order: [{market: kitchens_in_that_order}, ...]"""
    commission = gmv * COMMISSION_BP // 10000
    leakage = gmv * LEAKAGE_BP // 10000
    markets = {}
    for m, _ in kitchens.values():
        markets[m] = markets.get(m, 0) + 1
    loop = route_km(markets)
    riders = riders_needed(n)
    km = round(loop * riders, 1)
    rider = rider_cost(loop) * riders
    topup = sum(max(0, KITCHEN_GUARANTEE - f) for _, f in kitchens.values())
    revenue = commission + fees
    net = revenue - rider - credits - leakage - topup
    # status quo: every order gets its own rider, its own loop and the usual flat delivery fee
    sq_km = round(sum(route_km(o) for o in per_order), 1)
    sq_rider = sum(rider_cost(route_km(o)) for o in per_order)
    sq_net = commission + n * STATUS_QUO_FEE - sq_rider - leakage
    saved = round(100 * (sq_km - km) / sq_km) if sq_km else 0
    return {"orders": n, "gmv_paise": gmv, "commission_paise": commission, "wave_fees_paise": fees,
            "revenue_paise": revenue, "riders": riders, "loop_km": loop, "bundled_km": km,
            "delivery_cost_paise": rider, "quality_credits_paise": credits, "leakage_paise": leakage,
            "guarantee_topup_paise": topup, "net_paise": net, "net_per_order_paise": net // n if n else 0,
            "status_quo": {"km": sq_km, "rider_cost_paise": sq_rider, "net_paise": sq_net,
                           "net_per_order_paise": sq_net // n if n else 0},
            "km_saved": round(sq_km - km, 1), "km_saved_pct": saved,
            "rider_cost_saved_paise": sq_rider - rider, "rides_avoided": max(0, n - riders)}


def simulate(n, aov, kitchens_per_order, markets, min_wave=None):
    """What-if for the admin 'Economics lab'. Same formulas as a real wave."""
    mw = MIN_WAVE_ORDERS if min_wave is None else min_wave
    if 0 < n < mw:
        return {"cancelled": True, "min_wave_orders": mw, "orders": n, "net_paise": 0, "net_per_order_paise": 0,
                "message": f"Only {n} order{'s' if n != 1 else ''}. The wave needs {mw}, so it is cancelled and refunded. "
                           f"No rider is sent and nobody is charged."}
    layout = ["gate 2 market"] * 3 if markets == 1 else ["gate 2 market", "main market", "gate 2 market"]
    names = {"gate 2 market": "Gate 2 Market", "main market": "Main Market"}
    kit = {i: (names[m], n * aov // 3) for i, m in enumerate(layout)}
    one = {}
    for m in layout[:kitchens_per_order]:
        one[names[m]] = one.get(names[m], 0) + 1
    r = wave_econ(n, n * aov, wave_fee(n) * n, 0, kit, [one] * n)
    r.update(cancelled=False, fee_each_paise=wave_fee(n), min_wave_orders=mw)
    return r
