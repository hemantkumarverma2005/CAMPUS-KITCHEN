# Changes since the audit (`edd08b8`)

Maps every finding in `REVIEW.md` to what changed. **I could not re-run your audit**: the score below is my own estimate, and the real one needs a re-audit.

## Corrections to the review itself
- **Swiggy tool counts are wrong.** Official docs say Food 14, Instamart 13, Dineout 8 (35 total), not 20 / 16 / 11.
- **`MAX_KITCHENS = 5  # Swiggy multi-restaurant cap` was false.** A real Swiggy Food cart holds one restaurant. The multi-kitchen bundle is a Campus Nights feature. Cap is now 3 (one rider loop) and it is not attributed to Swiggy.
- Tool names used in the mock are only ones I confirmed in Swiggy's docs. (Your review's other claims, e.g. free localhost prototyping and Dineout `create_cart`, are consistent with the docs.)

## Blockers
| Finding | Fix |
|---|---|
| False "One rider" vs 2 trips | One trip per wave (`build_trip`), route nearest-market-first, rider count = ceil(orders / 20). Copy now says "one rider loop". |
| Uncollected ₹10 fee counted as revenue | The fee is really charged at checkout, settled at the final tier at lock, and only collected fees count as revenue. |
| Zero Swiggy MCP | `mcp_sim.py` + live MCP log drawer, real tool names, `EXISTING` vs `PROPOSED` tags, "simulated" everywhere, tool map, persistent ribbon. |

## Differentiators / journey
Dynamic fee ladder ₹30→₹10 with refund-to-final-fee; checkout breakdown + simulated UPI/wallet; km and ₹ saved (student, captain, admin); prep-time sync with start times; volume-guarantee top-up; minimum-wave cancel + refund; quality credit; 4-step tracker with per-kitchen cooking state; status-quo comparison; Economics lab (sliders incl. minimum wave); nightly demo slots (10:30 PM, 11:45 PM, 1:15 AM) with 40-min lock; seeded orders + a delivered history slot.

## Extra layers
Birthday Drop (Instamart add-ons, split payment status), Menu Beta (badge, ratings, Brand scorecard tab), Campus Org (Dineout search/slots/book, printable sample GST invoice). All simulated and labelled.

## Bugs
Stale `Orders (n)` tab · `₹-234` → `-₹234` · cart wiped on tab switch / unrelated slot closing (per-slot carts, countdown events carry which slot closed) · obsolete `demo.html` deleted · favicon 404 · `1 orders` / `1 items` · header wrap at 390px · orphan 7th stat card (8 cards) · Place order below the fold (now in the sticky bar) · stale toast across logins · captain placeholder styling · `/docs` lists `/hostels` · inline error box for item add · `trip_stops` foreign keys · remove-item needs a second tap · `cutoff == drop` rejected (≥10 min gap) · lock window default 40 min · white-on-orange contrast (dark ink on orange, 6.7:1) · label `for`/`id` and tab roles · amber text contrast.

## Verification actually run
- `python -B -m unittest`: 23 tests pass (old 7 plus fee ladder, fallback, quote, loop, prep sync, credit, birthday, rating, events, MCP log scoping, simulator, old-DB upgrade, demo seed).
- Scripted UI walk in jsdom against a live server (student → admin → captain → student, birthday, rating, club event, invoice): 42 checks, 0 runtime errors.
- **Not done:** real browser, screenshots, mobile visual check, real Swiggy calls.

## Known weak spots (read before you demo)
1. **The "89% less riding" number is assumption-driven.** The baseline is "every order gets its own rider". Present it as a model, not a finding.
2. **Pooled kitchen orders vs Swiggy's ₹1000 cart cap.** At lock the app places one consolidated order per kitchen. A big wave exceeds ₹1000 per kitchen, which the real MCP would refuse. Needs splitting or a partner agreement.
3. **Real v1 is COD only**, so the simulated UPI step has no real-MCP equivalent yet.
4. **The 5-order minimum is a policy choice, not derived.** With the placeholder numbers the lab shows a wave turning profitable from about 3 orders. An earlier ₹600 guarantee pushed break-even to 6, so the result is sensitive to these placeholders.
