"""Shared price lookups and recipe cost math.

The web terminal (/api/crafts, /api/ticker, /api/enchants) and the addon
export (Data.lua) both use this module, so the website and in-game tooltips
always show the same craft cost and profit for an item.

Price chain for any item (first positive value wins):
    live AH (latest p5, or min when use_min=True) -> TSM realm -> TSM region
A reagent that an NPC vendor sells uses whichever is cheaper: vendor or market,
except where the vendor's stock is unlimited (thread, dye, vials, flux, spices:
see vendor_staples.py). Those cannot run out, so the vendor price is a ceiling
and the market never beats it.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

from vendor_staples import UNLIMITED_VENDOR_STAPLES

AH_CUT = 0.05
PROFIT_THRESHOLD_C = 10000  # 1g net profit = "PROFIT", below that "TIGHT"
SLOW_SOLD_PER_DAY = 1.0     # region-wide TSM sales/day below this = "SLOW" (profit on paper, rarely sells)
DEPOSIT_RATE_2H = 0.05      # WoW Forever 2h listing deposit = 5% of the item's vendor sell price (refunded on sale)

SRC_LIVE = "AH"
SRC_TSM_REALM = "TSM Realm"
SRC_TSM_REGION = "TSM Region"
SRC_VENDOR = "Vendor"                       # seen at a vendor in WoW Forever (opt-in logging)
SRC_VENDOR_UNVERIFIED = "Vendor (unverified)"  # old name list; not yet seen at a Forever vendor


def house_region(house_id: int) -> str:
    return {0: "us", 1: "eu", 2: "kr", 3: "tw"}.get(int(house_id) // 10000, "us")


def table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def latest_ticks(conn: sqlite3.Connection, house_id: int) -> dict[int, tuple[int, int, int, int]]:
    """item_id -> (p5_copper, min_copper, total_qty, ts) for each item's newest tick.

    Uses the collector-maintained `latest_ticks` table when it has rows for the
    house; otherwise falls back to scanning hourly_ticks (slow on big DBs).
    """
    if table_exists(conn, "latest_ticks"):
        rows = conn.execute(
            "SELECT item_id, p5_copper, min_copper, total_qty, ts FROM latest_ticks WHERE house_id = ?",
            (house_id,),
        ).fetchall()
        if rows:
            return {int(r[0]): (int(r[1] or 0), int(r[2] or 0), int(r[3] or 0), int(r[4] or 0)) for r in rows}
    if not table_exists(conn, "hourly_ticks"):
        return {}
    rows = conn.execute(
        """
        SELECT t.item_id, t.p5_copper, t.min_copper, t.total_qty, t.ts
        FROM hourly_ticks t
        INNER JOIN (
            SELECT item_id, MAX(ts) AS max_ts
            FROM hourly_ticks WHERE house_id = ?
            GROUP BY item_id
        ) m ON t.item_id = m.item_id AND t.ts = m.max_ts
        WHERE t.house_id = ?
        """,
        (house_id, house_id),
    ).fetchall()
    return {int(r[0]): (int(r[1] or 0), int(r[2] or 0), int(r[3] or 0), int(r[4] or 0)) for r in rows}


@dataclass
class PriceBook:
    live: dict[int, int] = field(default_factory=dict)
    realm: dict[int, int] = field(default_factory=dict)
    region: dict[int, int] = field(default_factory=dict)
    vendors: dict[str, int] = field(default_factory=dict)  # lower(name) -> copper (old list, unverified)
    vendor_ids: dict[int, int] = field(default_factory=dict)  # item_id -> copper, seen at Forever vendors
    name_to_id: dict[str, int] = field(default_factory=dict)  # lower(name) -> item_id
    unlimited: set[int] = field(default_factory=set)  # item_ids a vendor never runs out of

    def is_unlimited(self, item_id: int, name: str | None) -> bool:
        """True if a vendor stocks this reagent without limit, so the AH can't undercut it."""
        if item_id and item_id in self.unlimited:
            return True
        return (name or "").strip().lower() in UNLIMITED_VENDOR_STAPLES

    def resolve_id(self, item_id, name: str | None) -> int:
        try:
            iid = int(item_id or 0)
        except (TypeError, ValueError):
            iid = 0
        if iid > 0:
            return iid
        return int(self.name_to_id.get((name or "").strip().lower(), 0) or 0)

    def market(self, item_id: int) -> tuple[int, str]:
        """Best market price for one unit, and where it came from."""
        if item_id:
            for table, src in ((self.live, SRC_LIVE), (self.realm, SRC_TSM_REALM), (self.region, SRC_TSM_REGION)):
                v = int(table.get(item_id) or 0)
                if v > 0:
                    return v, src
        return 0, ""

    def reagent_unit(self, item_id: int, name: str | None) -> tuple[int, str]:
        """Cheapest way to get one unit of a reagent: vendor or market.

        An unlimited vendor staple skips the comparison. Its stock never runs
        out, so the vendor price is what the material costs however the auction
        house is priced on the day — a handful of Red Dye listed a copper under
        vendor doesn't make 46 of them an auction-house purchase.
        """
        vendor_c, vsrc = int(self.vendor_ids.get(item_id) or 0), SRC_VENDOR
        if vendor_c <= 0:
            vendor_c, vsrc = int(self.vendors.get((name or "").strip().lower()) or 0), SRC_VENDOR_UNVERIFIED
        if vendor_c > 0 and self.is_unlimited(item_id, name):
            return vendor_c, vsrc
        mkt_c, mkt_src = self.market(item_id)
        if vendor_c > 0 and (mkt_c <= 0 or vendor_c <= mkt_c):
            return vendor_c, vsrc
        return mkt_c, mkt_src


def load_price_book(conn: sqlite3.Connection, house_id: int, use_min: bool = False) -> PriceBook:
    book = PriceBook()
    for iid, (p5, mn, _qty, _ts) in latest_ticks(conn, house_id).items():
        v = (mn or p5) if use_min else (p5 or mn)
        if v > 0:
            book.live[iid] = v
    if table_exists(conn, "tsm_realm"):
        for r in conn.execute(
            "SELECT item_id, market_value, historical FROM tsm_realm WHERE house_id = ?", (house_id,)
        ):
            v = int(r[1] or r[2] or 0)
            if v > 0:
                book.realm[int(r[0])] = v
    if table_exists(conn, "tsm_region"):
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tsm_region)")}
        if "region" in cols:
            q = "SELECT item_id, market_value, avg_sale_price, historical FROM tsm_region WHERE region = ?"
            args: tuple = (house_region(house_id),)
        else:
            q = "SELECT item_id, market_value, avg_sale_price, historical FROM tsm_region"
            args = ()
        for r in conn.execute(q, args):
            v = int(r[1] or r[2] or r[3] or 0)
            if v > 0 and r[0]:
                book.region[int(r[0])] = v
    if table_exists(conn, "vendor_prices"):
        for r in conn.execute("SELECT name, price_copper FROM vendor_prices WHERE price_copper > 0"):
            if r[0]:
                book.vendors[str(r[0]).strip().lower()] = int(r[1])
    if table_exists(conn, "forever_vendor_items"):
        for iid, price in conn.execute("SELECT item_id, unit_price_c FROM forever_vendor_items WHERE limited = 0"):
            book.vendor_ids[int(iid)] = int(price)
            book.unlimited.add(int(iid))  # a Forever player saw it in stock with no limit
    if table_exists(conn, "items"):
        for r in conn.execute("SELECT item_id, name FROM items WHERE name IS NOT NULL"):
            lname = str(r[1]).strip().lower()
            book.name_to_id.setdefault(lname, int(r[0]))
            if lname in UNLIMITED_VENDOR_STAPLES:
                book.unlimited.add(int(r[0]))
    return book


def apply_liquidity(ev: dict, sold_per_day: float, sale_rate: float, vendor_sell_c: int | None) -> dict:
    """Add sales-speed context to a cost_recipe() result.

    - deposit_c: 2h listing deposit per unit (lost only if the listing doesn't sell); None if unknown
    - expected_profit_c: per listing, = sale_rate * net_profit - (1 - sale_rate) * deposit
    - status PROFIT/TIGHT becomes SLOW when the item sells less than SLOW_SOLD_PER_DAY a day
    """
    deposit = int(round(vendor_sell_c * DEPOSIT_RATE_2H)) if vendor_sell_c else None
    ev["deposit_c"] = deposit
    sr = max(0.0, min(1.0, float(sale_rate or 0.0)))
    if ev["status"] in ("NO DATA",) or sr <= 0:
        ev["expected_profit_c"] = None
    else:
        ev["expected_profit_c"] = int(round(sr * ev["net_profit_c"] - (1 - sr) * (deposit or 0)))
    if ev["status"] in ("PROFIT", "TIGHT") and float(sold_per_day or 0.0) < SLOW_SOLD_PER_DAY:
        ev["status"] = "SLOW"
    return ev


# Craft lists: real opportunities first (PROFIT, TIGHT), then paper profits that rarely sell (SLOW),
# then losses, then recipes we can't price. Within a group, highest net profit first.
STATUS_RANK = {"PROFIT": 0, "TIGHT": 1, "SLOW": 2, "LOSS": 3, "NO DATA": 4}


def craft_sort_key(ev: dict):
    return (STATUS_RANK.get(ev.get("status"), 5), -(ev.get("net_profit_c") or 0))


def cost_reagents(reagents: list[dict], book: PriceBook) -> tuple[int, bool, list[dict]]:
    """Total copper for one craft, whether any reagent had no price, and a breakdown."""
    total = 0
    missing = False
    breakdown = []
    for reg in reagents:
        rname = str(reg.get("name") or "")
        qty = max(1, int(reg.get("qty") or 1))
        rid = book.resolve_id(reg.get("item_id"), rname)
        unit_c, src = book.reagent_unit(rid, rname)
        if unit_c <= 0:
            missing = True
            unit_c, src = 0, ""
        sub = unit_c * qty
        total += sub
        breakdown.append({
            "name": rname, "qty": qty, "item_id": rid or None,
            "unit_copper": unit_c, "subtotal_copper": sub, "source": src or "No price",
        })
    return total, missing, breakdown


def cost_recipe(rec, book: PriceBook) -> dict:
    """Evaluate one row of the `recipes` table (sqlite3.Row or dict).

    craft_cost_c / sell_price_c / net_profit_c are PER UNIT of output;
    batch_cost_c / batch_profit_c are per craft (yield_qty units).
    """
    rec = dict(rec)
    regs = rec.get("reagents_json")
    regs = json.loads(regs) if isinstance(regs, str) else (regs or [])
    yld = max(1, int(rec.get("yield_qty") or 1))
    out_id = book.resolve_id(rec.get("item_id"), rec.get("name"))

    batch_cost, missing, breakdown = cost_reagents(regs, book)
    unit_cost = int(round(batch_cost / yld))
    sell_c, sell_src = book.market(out_id)
    has_data = sell_c > 0 and not missing
    net_after_cut = int(round(sell_c * (1 - AH_CUT)))
    net_profit = (net_after_cut - unit_cost) if has_data else 0
    batch_profit = (int(round(sell_c * yld * (1 - AH_CUT))) - batch_cost) if has_data else None
    roi = round(net_profit / unit_cost * 100, 1) if (has_data and unit_cost > 0) else 0.0

    if not has_data:
        status = "NO DATA"
    elif net_profit >= PROFIT_THRESHOLD_C:
        status = "PROFIT"
    elif net_profit > 0:
        status = "TIGHT"
    else:
        status = "LOSS"

    return {
        "name": rec.get("name"),
        "profession": rec.get("profession"),
        "category": rec.get("category"),
        "skill": rec.get("skill"),
        "item_id": out_id or None,
        "yield_qty": yld,
        "role_note": rec.get("role_note"),
        "craft_cost_c": unit_cost,
        "sell_price_c": sell_c,
        "sell_source": sell_src or "No price",
        "net_profit_c": net_profit,
        "roi_pct": roi,
        "status": status,
        "missing_price": missing,
        "batch_cost_c": batch_cost,
        "batch_profit_c": batch_profit,
        "breakdown": breakdown,
    }
