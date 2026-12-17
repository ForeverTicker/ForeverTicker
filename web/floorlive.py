"""The Floor's live layer: players' full AH scans give prices fresher than Blizzard's hourly
snapshot. Layered on top, never instead: averages, trends and craft costs stay on Blizzard's
data (AGENTS.md rules 6 and 7); live rows only say what the cheapest and typical listing are
right now, until Blizzard's next snapshot replaces them.

Rules (all here, pure, so they're tested without a database):
- A scan counts only if it is a FULL scan (covers most of what Blizzard lists on the realm) and
  agrees with Blizzard on the items that didn't move (most items don't, within an hour).
- An install must not be blocked and must keep enough trust; trust follows how close its scans
  turn out to Blizzard's next snapshot (grade()).
- A live price within 50% of Blizzard's needs one trusted scan. A bigger move, or an item
  Blizzard doesn't list, needs a second install's scan within 45 minutes agreeing within 20%.
- Live rows count only while newer than Blizzard's latest snapshot, and for 90 minutes at most.
"""
from __future__ import annotations

import math

MIN_COVERAGE = 0.5          # share of the realm's items a scan must include to be a full scan
MIN_OVERLAP = 30            # items a scan and Blizzard must share to judge agreement
AGREE_WITHIN = 0.25         # an item "agrees" when within 25% of Blizzard's typical price
MIN_AGREE = 0.6             # share of shared items that must agree
MIN_TRUST = 0.35            # crowd.install.trust (starts at 0.5)
ONE_SCAN_MOVE = math.log(1.5)   # within 50% of Blizzard: one trusted scan is enough
CONFIRM_WITHIN = 0.2        # a second install's scan agrees when within 20%
CONFIRM_WINDOW_S = 45 * 60
LIVE_MAX_AGE_S = 90 * 60
GRADE_WITHIN = 0.1          # graded "right" when within 10% of Blizzard's next snapshot
GRADE_MIN_ITEMS = 10        # moved items needed before a grade changes trust
TRUST_STEP = 0.2            # trust = (1 - step) * trust + step * score


def check_scan(rows: list[tuple], latest: dict[int, tuple], realm_items: int) -> dict:
    """rows: (at, item, min_c, p5_c, qty) for one upload; latest: Blizzard's {item: (min, p5, qty)}.
    Returns items, coverage, agree (None when too little overlap) and trusted."""
    items = {r[1]: r for r in rows}
    coverage = len(items) / realm_items if realm_items else 0.0
    shared = [(r[3], latest[i][1]) for i, r in items.items() if i in latest and latest[i][1] > 0 and r[3] > 0]
    agree = None
    if len(shared) >= MIN_OVERLAP:
        agree = sum(1 for mine, blz in shared if abs(mine / blz - 1) <= AGREE_WITHIN) / len(shared)
    trusted = coverage >= MIN_COVERAGE and agree is not None and agree >= MIN_AGREE
    return {"items": len(items), "coverage": round(coverage, 4),
            "agree": None if agree is None else round(agree, 4), "trusted": trusted}


def live_backing(p5_c: int, blizz_p5_c: int | None, others: list[int]) -> int:
    """How many installs back this live price: 1, 2, or 0 (not shown).
    others: typical prices other trusted installs scanned for the item in the last 45 minutes."""
    confirmed = any(o > 0 and abs(p5_c / o - 1) <= CONFIRM_WITHIN for o in others)
    if blizz_p5_c and blizz_p5_c > 0 and p5_c > 0:
        if abs(math.log(p5_c / blizz_p5_c)) <= ONE_SCAN_MOVE:
            return 2 if confirmed else 1
    return 2 if confirmed else 0


def grade(rows: list[tuple], latest: dict[int, int]) -> dict:
    """Grade a scan against Blizzard's next snapshot. rows: (item, scan_p5, blizz_p5_then);
    latest: Blizzard's typical price now {item: p5}. Only items whose Blizzard price moved count:
    did the scan see the move (within 10% of the new price), and was it closer than Blizzard was?"""
    graded = within = closer = 0
    for item, mine, then in rows:
        now = latest.get(item)
        if not now or not then or now == then or mine <= 0:
            continue
        graded += 1
        if abs(mine / now - 1) <= GRADE_WITHIN:
            within += 1
        if abs(mine - now) < abs(then - now):
            closer += 1
    return {"graded": graded, "within10": within, "closer": closer,
            "score": (within / graded) if graded >= GRADE_MIN_ITEMS else None}


def next_trust(trust: float, score: float | None) -> float:
    if score is None:
        return trust
    return round((1 - TRUST_STEP) * trust + TRUST_STEP * score, 4)


def live_lua(house_id: int, realm: str, updated: int, base_at: int, rows: list[tuple]) -> str:
    """ForeverTicker_Data/Live.lua: rows (item, min_c, p5_c, qty, seen_unix, installs).
    The addon uses these only for 'right now' prices, and only while newer than its Data.lua."""
    out = ["-- ForeverTicker live prices from the Floor (players' AH scans), newer than Blizzard's last snapshot.",
           "-- Written by the ForeverTicker app every 2 minutes. https://foreverticker.com/legal#floor",
           "ForeverTickerLive = {",
           f"  format = 1, house = {int(house_id)}, realm = {_lua_str(realm)}, updated = {int(updated)}, base = {int(base_at)},",
           "  fields = { \"min\", \"p5\", \"qty\", \"at\", \"installs\" },",
           "  items = {"]
    for item, mn, p5, qty, at, n in rows:
        out.append(f"    [{int(item)}] = {{ {int(mn)}, {int(p5)}, {int(qty)}, {int(at)}, {int(n)} }},")
    out += ["  },", "}", ""]
    return "\n".join(out)


def _lua_str(s: str) -> str:
    return '"' + "".join(c for c in str(s) if c.isprintable() and c not in '"\\') + '"'
