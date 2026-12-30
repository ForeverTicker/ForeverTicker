#!/usr/bin/env python3
"""ForeverTicker v2 web API.

Read-only. Serves the site and JSON from the v2 database (calc / market / game).
Privacy: no IP addresses, no visit logs, no cookies, no third-party requests from
the browser (item icons are cached and served from this server).
"""
from __future__ import annotations

import math
import os
import re
import threading
import time
import datetime as dt
from contextlib import contextmanager

import psycopg
import requests
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

import leveling
import profits
import crafthistory
import consumes
import recipechange
import addondata
import floor
import floorlive
import disenchant as _disenchant

DSN = os.environ.get("FT_DSN", "dbname=forever")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
ICON_DIR = os.environ.get("FT_ICON_DIR", "/var/lib/foreverticker/icons")
ICON_SRC = "https://render.worldofwarcraft.com/us/icons/56/{}.jpg"
AH_CUT = 0.05
PROFIT_THRESHOLD_C = 10000      # 1g net per item = PROFIT, below that TIGHT
STATUS_RANK = {"PROFIT": 0, "TIGHT": 1, "LOSS": 3, "NO DATA": 4}
QUALITY = {0: "Poor", 1: "Common", 2: "Uncommon", 3: "Rare", 4: "Epic", 5: "Legendary"}
REGION_NAME = {0: "US", 1: "EU", 2: "KR", 3: "TW"}

HOUSES = {}
for _off, _reg in ((0, "US"), (10000, "EU"), (20000, "KR"), (30000, "TW")):
    for _n, _kind in ((113, "PvP • Horde"), (110, "PvP • Alliance"), (114, "PvE • Horde"), (111, "PvE • Alliance"),
                      (124, "RP-PvP • Horde"), (123, "RP-PvP • Alliance"), (120, "RP • Horde"), (119, "RP • Alliance")):
        if _reg in ("KR", "TW") and _n not in (110, 111, 113, 114):
            continue
        HOUSES[_off + _n] = f"{_reg} {_kind}"

app = FastAPI(title="ForeverTicker v2", docs_url=None, redoc_url=None, openapi_url=None)


@contextmanager
def db():
    # Local socket, peer auth: a connection costs a few milliseconds.
    with psycopg.connect(DSN, autocommit=True) as conn:
        yield conn


def rows(conn, sql, params=()):
    cur = conn.execute(sql, params)
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def check_house(house_id: int):
    if house_id not in HOUSES:
        raise HTTPException(404, "Unknown realm.")


def icon_url(icon: str | None) -> str | None:
    return f"/icons/{icon}.jpg" if icon else None


# Small time-boxed cache keyed by the engine's last run, so a page full of
# visitors costs one query per engine run, not one per visitor.
_cache: dict = {}
_cache_lock = threading.Lock()


def engine_version(conn) -> str:
    r = conn.execute("SELECT max(started_at) FROM ops.job_run WHERE job = 'price' AND status = 'ok'").fetchone()
    return str(r[0])


def cached(key, version, build):
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] == version:
            return hit[1]
    val = build()
    with _cache_lock:
        _cache[key] = (version, val)
        if len(_cache) > 200:
            _cache.pop(next(iter(_cache)))
    return val


# ---------------------------------------------------------------------------
# Pages and files
# ---------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"), headers={"Cache-Control": "no-cache"})


@app.get("/robots.txt", include_in_schema=False)
def robots():
    # Pages are welcome in search results; the JSON and price files are not worth crawling.
    return Response("User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /icons/\n",
                    media_type="text/plain", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(os.path.join(STATIC_DIR, "icon.svg"), media_type="image/svg+xml")


@app.get("/install", include_in_schema=False)     # step-by-step install guide (link it from Discord)
@app.get("/setup", include_in_schema=False)
def install_page():
    return FileResponse(os.path.join(STATIC_DIR, "install.html"), headers={"Cache-Control": "no-cache"})


@app.get("/transparency", include_in_schema=False)
@app.get("/legal", include_in_schema=False)       # the address the app, the addon and the release notes give
@app.get("/privacy", include_in_schema=False)
def transparency():
    return FileResponse(os.path.join(STATIC_DIR, "legal.html"), headers={"Cache-Control": "no-cache"})


_icon_ok = re.compile(r"^[a-z0-9_\-]{1,100}$")


@app.get("/icons/{name}.jpg", include_in_schema=False)
def icon(name: str):
    """Item icons, fetched from Blizzard once and served from here, so visitors'
    browsers never contact a third party."""
    name = name.lower()
    if not _icon_ok.match(name):
        raise HTTPException(404)
    path = os.path.join(ICON_DIR, name + ".jpg")
    if not os.path.exists(path):
        with db() as conn:     # only icons Blizzard named for an item we track
            if conn.execute("SELECT 1 FROM game.item WHERE icon = %s LIMIT 1", (name,)).fetchone() is None:
                raise HTTPException(404)
        r = requests.get(ICON_SRC.format(name), timeout=10)
        if r.status_code != 200 or not r.content.startswith(b"\xff\xd8"):
            raise HTTPException(404)
        os.makedirs(ICON_DIR, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(r.content)
        os.replace(tmp, path)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=2592000"})


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health():
    with db() as conn:
        r = conn.execute("""SELECT (SELECT max(seen_at) FROM market.price_latest WHERE source = 'blizzard'),
                                   (SELECT max(ended_at) FROM ops.job_run WHERE job = 'price' AND status = 'ok')""").fetchone()
    return {"ok": True, "latest_snapshot": r[0], "engine_ran": r[1]}


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@app.get("/api/search")
def search(q: str = Query(..., min_length=2, max_length=80), house_id: int = 110):
    check_house(house_id)
    with db() as conn:
        out = rows(conn, """
            SELECT i.item_id, i.name, i.icon, i.quality, p.p5_c AS p5_copper, p.qty AS total_qty
            FROM game.item i
            LEFT JOIN market.price_latest p ON p.house_id = %s AND p.item_id = i.item_id
            WHERE i.name ILIKE %s AND NOT coalesce((i.meta->>'missing')::boolean, false)
            ORDER BY (p.p5_c IS NULL), length(i.name), i.name
            LIMIT 16""", (house_id, _like(q.strip())))
    for d in out:
        d["icon_url"] = icon_url(d.pop("icon"))
    return out


def _craft_row(c: dict, sell_c: int | None, now: dict | None = None) -> dict:
    """calc.craft row -> the per-item shape the page uses."""
    avg_yield = float(c["mats"].get("avg_yield") or 1)
    unit_cost = int(round(c["cost_c"] / avg_yield))
    breakdown = [{"name": m.get("name") or f"Item {m['item_id']}", "qty": m["qty"], "item_id": m["item_id"],
                  "unit_copper": m["unit_c"] or 0, "subtotal_copper": (m["unit_c"] or 0) * m["qty"],
                  "source": {"buy": "AH", "vendor": "Vendor", "craft": "Crafted",
                             "farm": "Farm (soulbound)"}.get(m["how"], m["how"]),
                  "confidence": m.get("confidence"), "icon_url": icon_url(m.get("icon"))}
                 for m in c["mats"]["reagents"]]
    has = bool(sell_c) and c["value_c"] is not None
    net = int(math.floor(sell_c * (1 - AH_CUT))) - unit_cost if has else 0
    if not c["output_item_id"]:
        status = "ENCHANT"
    elif not has:
        status = "NO DATA"
    elif net >= PROFIT_THRESHOLD_C:
        status = "PROFIT"
    elif net > 0:
        status = "TIGHT"
    else:
        status = "LOSS"
    return {
        "recipe_id": c["recipe_id"], "name": c["recipe_name"], "profession": c["profession"],
        "category": c["category"], "skill": None, "item_id": c["output_item_id"],
        "icon_url": icon_url(c.get("out_icon")), "yield_qty": avg_yield,
        "craft_cost_c": unit_cost, "batch_cost_c": c["cost_c"],
        "sell_price_c": sell_c or 0, "sell_source": "AH" if has else "No price",
        "net_profit_c": net, "batch_profit_c": c["profit_c"],
        "roi_pct": round(net / unit_cost * 100, 1) if has and unit_cost > 0 else 0.0,
        "break_even_c": c["break_even_c"], "deposit_c": c["mats"].get("deposit_24h_c"),
        "status": status, "missing_price": False, "cooldown": bool(c["mats"].get("cooldown")),
        "cooldown_h": c.get("cooldown_h"), "sell_confidence": c.get("out_conf"),
        "expected_profit_c": None,
        "sold_per_day": float(c["out_sold"]) if c.get("out_sold") is not None else None,
        "sale_rate": float(c["out_rate"]) if c.get("out_rate") is not None else None,
        "breakdown": breakdown,
        "farm": [{"item_id": b["item_id"], "name": b["name"], "qty": b["qty"]}
                 for b, m in zip(breakdown, c["mats"]["reagents"]) if m["how"] == "farm"],
        **_now_fields(now, sell_c if has else None),
    }


CRAFT_SQL = """
    SELECT c.recipe_id, c.cost_c, c.value_c, c.profit_c, c.break_even_c, c.mats,
           r.name AS recipe_name, r.category, r.output_item_id, r.cooldown_h, p.name AS profession,
           r.skill_learn, r.skill_yellow,
           o.icon AS out_icon, v.market_c AS out_market, v.confidence AS out_conf,
           v.sold_per_day AS out_sold, v.sell_through AS out_rate
    FROM calc.craft c
    JOIN game.recipe r USING (recipe_id)
    JOIN game.profession p USING (profession_id)
    LEFT JOIN game.item o ON o.item_id = r.output_item_id
    LEFT JOIN calc.item_value v ON v.house_id = c.house_id AND v.item_id = r.output_item_id
    WHERE c.house_id = %s AND r.in_forever {extra}
"""


def _names_for(conn, crafts):
    ids = {m["item_id"] for c in crafts for m in c["mats"]["reagents"]}
    if not ids:
        return
    info = {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT item_id, name, icon FROM game.item WHERE item_id = ANY(%s)", (list(ids),))}
    for c in crafts:
        for m in c["mats"]["reagents"]:
            m["name"], m["icon"] = info.get(m["item_id"], (None, None))


@app.get("/api/crafts/{house_id}")
def crafts(house_id: int, profession: str = "All"):
    check_house(house_id)
    with db() as conn:
        def build():
            cs = rows(conn, CRAFT_SQL.format(extra=""), (house_id,))
            _names_for(conn, cs)
            now = _now_all(conn, house_id)
            out = [_craft_row(c, c["out_market"], now.get(c["recipe_id"])) for c in cs if c["output_item_id"]]
            out.sort(key=lambda e: (STATUS_RANK.get(e["status"], 5), -(e["net_profit_c"] or 0)))
            return out
        res = cached(("crafts", house_id), engine_version(conn), build)
    if profession and profession != "All":
        res = [r for r in res if r["profession"] == profession]
    return res


PROFITS_SQL = """
    SELECT c.recipe_id, c.cost_c, c.mats, r.name, r.category, r.output_item_id AS item_id, r.cooldown_h,
           p.name AS profession, o.icon,
           coalesce(o.meta->>'binding', '') = 'ON_ACQUIRE' AS bop,
           v.market_c, v.confidence, v.sell_through AS sell_rate, v.sold_per_day,
           coalesce(v.inputs->'flags' ? 'far_above_region', false) AS far_above_region,
           v.inputs->'sales' AS sales,
           l.p5_c AS latest_c, l.qty AS listed_qty
    FROM calc.craft c
    JOIN game.recipe r USING (recipe_id)
    JOIN game.profession p USING (profession_id)
    JOIN game.item o ON o.item_id = r.output_item_id
    LEFT JOIN calc.item_value v ON v.house_id = c.house_id AND v.item_id = r.output_item_id
    LEFT JOIN market.price_latest l ON l.house_id = c.house_id AND l.item_id = r.output_item_id
    WHERE c.house_id = %s AND r.output_item_id IS NOT NULL
"""


@app.get("/api/profits/{house_id}")
def top_profits(house_id: int):
    """Top crafts per profession: 50s+ on the first post, still positive after a
    second, and selling on most posts (see web/profits.py)."""
    check_house(house_id)
    with db() as conn:
        def build():
            cs = rows(conn, PROFITS_SQL, (house_id,))
            now = _now_all(conn, house_id)
            _names_for(conn, [c for c in cs if c["mats"].get("farm")])
            for c in cs:
                c["yield"] = float(c["mats"].get("avg_yield") or 1)
                c["deposit_c"] = c["mats"].get("deposit_24h_c")
                c["cooldown"] = bool(c["mats"].get("cooldown"))
                c["farm"] = [{"item_id": m["item_id"], "qty": m["qty"], "name": m.get("name") or f"Item {m['item_id']}"}
                             for m in c["mats"].get("reagents", []) if m["how"] == "farm"]
                c["icon_url"] = icon_url(c.pop("icon"))
                c.pop("mats")
                n = now.get(c["recipe_id"])
                c["now_cost_c"] = n["per_item"] if n else None
                c["now_complete"] = bool(n and n["complete"])
            ranked = profits.rank(cs)
            st = conn.execute("SELECT tracking_since, last_taken FROM market.listing_state WHERE house_id = %s",
                              (house_id,)).fetchone()
            days = round((st[1] - st[0]).total_seconds() / 86400, 1) if st else 0.0

            def slim(e):
                return {k: e.get(k) for k in (
                    "recipe_id", "name", "category", "item_id", "icon_url", "cooldown", "cooldown_h",
                    "unit_cost_c", "sell_c", "market_c", "profit_first_c", "profit_second_c", "deposit_c",
                    "sell_rate", "within_two_posts", "sold_per_day", "yield", "confidence", "farm",
                    "now_cost_c", "now_complete", "now_profit_first_c")}
            return {
                "rules": {"min_profit_c": profits.MIN_PROFIT_C, "min_sell_rate": profits.MIN_SELL_RATE,
                          "top_n": profits.TOP_N, "ah_cut": profits.AH_CUT},
                "sales_days_tracked": days,
                "professions": {prof: {"ranked": [slim(e) for e in p["ranked"]],
                                       "unmeasured": [slim(e) for e in p["unmeasured"]],
                                       "slow": p["slow"]}
                                for prof, p in sorted(ranked.items())},
            }
        return cached(("profits", house_id), engine_version(conn), build)


def _enchant_slot(name: str) -> str:
    m = re.match(r"Enchant (?:2H )?([A-Za-z ]+?) - ", name)
    return m.group(1).strip() if m else "Other"


@app.get("/api/enchants/{house_id}")
def enchants(house_id: int, raw: bool = False):
    check_house(house_id)
    with db() as conn:
        def build():
            cs = rows(conn, CRAFT_SQL.format(extra="AND r.output_item_id IS NULL AND p.name = 'Enchanting'"), (house_id,))
            now = _now_all(conn, house_id)
            _names_for(conn, cs)
            out = []
            for c in cs:
                e = _craft_row(c, None)
                out.append({"name": c["recipe_name"], "slot": _enchant_slot(c["recipe_name"]),
                            "skill": c.get("skill_learn") or c.get("skill_yellow"),
                            "note": None, "total_cost_c": c["cost_c"], "missing_price": False,
                            "now_cost_c": (now.get(c["recipe_id"]) or {}).get("cost"),
                            "now_complete": bool((now.get(c["recipe_id"]) or {}).get("complete")),
                            "breakdown": e["breakdown"], "bis": []})
            out.sort(key=lambda e: (e["slot"], e["name"]))
            return out
        return cached(("enchants", house_id), engine_version(conn), build)


def _best_recipe(made: list[dict]) -> dict:
    """The recipe the item page prices: anyone can repeat it, cheapest per item made."""
    return min(made, key=lambda c: (bool(c["mats"].get("cooldown")),
                                    c["cost_c"] / float(c["mats"].get("avg_yield") or 1)))


def _cheapest_recipes(conn, house_id: int, items) -> dict:
    """{item: calc.craft mats} for the cheapest recipe per item made, among recipes
    anyone can repeat (no cooldown) — the engine's own material choices."""
    found = {}
    for r in rows(conn, """
            SELECT r.output_item_id AS out, c.cost_c, c.mats FROM calc.craft c JOIN game.recipe r USING (recipe_id)
            WHERE c.house_id = %s AND r.output_item_id = ANY(%s)
              AND NOT coalesce((c.mats->>'cooldown')::boolean, false)""", (house_id, list(items))):
        per = r["cost_c"] / float(r["mats"].get("avg_yield") or 1)
        if r["out"] not in found or per < found[r["out"]][0]:
            found[r["out"]] = (per, r["mats"])
    return {i: mats for i, (_, mats) in found.items()}


def _makers_for(conn, house_id: int, start) -> dict:
    """{item: (reagents, avg_yield)} for crafted parts, following parts of parts."""
    makers, frontier, seen = {}, set(start), set()
    for _ in range(crafthistory.MAX_DEPTH):
        frontier -= seen
        if not frontier:
            break
        seen |= frontier
        found = _cheapest_recipes(conn, house_id, frontier)
        for iid, mats in found.items():
            makers[iid] = (mats["reagents"], mats.get("avg_yield") or 1)
        frontier = {m["item_id"] for mats in found.values() for m in mats["reagents"] if m["how"] == "craft"}
    return makers


def _craft_now(conn, house_id: int, best: dict) -> dict:
    """The recipe's cost with every material bought off the listings up right now
    (web/consumes.py now_cost), next to the engine's typical (3-day) cost."""
    mats = best["mats"]["reagents"]
    makers = _makers_for(conn, house_id, {m["item_id"] for m in mats if m["how"] == "craft"})
    involved = {m["item_id"] for m in mats} | {m["item_id"] for rec in makers.values() for m in rec[0]}
    depth = {iid: (list(p), list(q)) for iid, p, q in conn.execute(
        "SELECT item_id, prices, qtys FROM market.depth_latest WHERE house_id = %s AND item_id = ANY(%s)",
        (house_id, list(involved)))}
    out = consumes.now_cost(mats, best["mats"].get("avg_yield") or 1, makers, depth)
    if not any(x["how"] != "farm" for x in out["reagents"]):
        return None                      # nothing to buy: no right-now price to show
    out["seen_at"] = None
    snap = conn.execute("SELECT max(seen_at) FROM market.depth_latest WHERE house_id = %s", (house_id,)).fetchone()[0]
    out["snapshot_age_min"] = None if not snap else int((time.time() - snap.timestamp()) // 60)
    out["seen_at"] = snap.timestamp() if snap else None
    return out


def _now_all(conn, house_id: int) -> dict:
    """{recipe_id: now_cost} for every recipe on the house: the "right now (as of the
    last scan)" cost shown beside the engine's typical cost everywhere a craft cost
    appears. Worked out once per engine run (each scan) and cached."""
    def build():
        recs = rows(conn, "SELECT recipe_id, mats FROM calc.craft WHERE house_id = %s", (house_id,))
        makers = _makers_for(conn, house_id, {m["item_id"] for r in recs for m in r["mats"]["reagents"]
                                               if m["how"] == "craft"})
        involved = ({m["item_id"] for r in recs for m in r["mats"]["reagents"]} |
                    {m["item_id"] for rec in makers.values() for m in rec[0]})
        depth = {iid: (list(p), list(q)) for iid, p, q in conn.execute(
            "SELECT item_id, prices, qtys FROM market.depth_latest WHERE house_id = %s AND item_id = ANY(%s)",
            (house_id, list(involved)))}
        snap = conn.execute("SELECT max(seen_at) FROM market.depth_latest WHERE house_id = %s", (house_id,)).fetchone()[0]
        out = {}
        for r in recs:
            n = consumes.now_cost(r["mats"]["reagents"], r["mats"].get("avg_yield") or 1, makers, depth)
            if not any(x["how"] != "farm" for x in n["reagents"]):
                continue                 # nothing to buy: no right-now price to show
            n["seen_at"] = snap.timestamp() if snap else None
            out[r["recipe_id"]] = n
        return out
    return cached(("now", house_id), engine_version(conn), build)


def _now_fields(now: dict | None, sell_c: int | None) -> dict:
    """The right-now cost per item made, and the profit on it, for a craft row."""
    if not now:
        return {"now_cost_c": None, "now_complete": False, "now_net_profit_c": None, "now_age_min": None}
    return {"now_cost_c": now["per_item"], "now_complete": now["complete"],
            "now_net_profit_c": (int(math.floor(sell_c * (1 - AH_CUT))) - now["per_item"]
                                 if sell_c and now["complete"] else None),
            "now_age_min": int((time.time() - now["seen_at"]) // 60) if now.get("seen_at") else None}


# ---------------------------------------------------------------------------
# What changed: recipe changes once they are LIVE, and hotfixes announced but not
# live in our data yet (server/recipe_watch.py, web/recipechange.py)
# ---------------------------------------------------------------------------
def _changes(conn, days: int, recipe_id: int | None = None) -> dict:
    extra, args = ("AND c.recipe_id = %s", (days, recipe_id)) if recipe_id else ("", (days,))
    rows_ = rows(conn, f"""
        SELECT c.recipe_id, extract(epoch FROM c.changed_at)::bigint AS ts, c.source, c.old_reagents, c.new_reagents,
               c.old_yield, c.new_yield, r.name AS recipe, p.name AS profession, r.output_item_id AS item_id, o.icon,
               (SELECT installs FROM game.recipe_observed ob WHERE ob.recipe_id = c.recipe_id) AS installs
        FROM game.recipe_change c JOIN game.recipe r USING (recipe_id)
        JOIN game.profession p USING (profession_id) LEFT JOIN game.item o ON o.item_id = r.output_item_id
        WHERE c.changed_at > now() - make_interval(days => %s) {extra}
        ORDER BY c.changed_at DESC LIMIT 200""", args)
    ids = {i for c in rows_ for i, _ in (c["old_reagents"] or []) + (c["new_reagents"] or [])}
    names = {i: n for i, n in conn.execute("SELECT item_id, name FROM game.item WHERE item_id = ANY(%s)", (list(ids),))} \
        if ids else {}
    out = []
    for c in rows_:
        old, new = recipechange.as_dict(c["old_reagents"]), recipechange.as_dict(c["new_reagents"])
        text = recipechange.describe(old, new, names)
        if c["old_yield"] and c["new_yield"] and list(c["old_yield"]) != list(c["new_yield"]):
            text = ((text + "; ") if text else "") + f"makes {c['new_yield'][0]} (was {c['old_yield'][0]})"
        out.append({"recipe_id": c["recipe_id"], "recipe": c["recipe"], "profession": c["profession"],
                    "item_id": c["item_id"], "icon_url": icon_url(c["icon"]), "ts": c["ts"], "source": c["source"],
                    "installs": c["installs"], "text": text})
    extra2, args2 = ("AND recipe_id = %s", (days, recipe_id)) if recipe_id else ("", (days,))
    announced = rows(conn, f"""
        SELECT recipe_id, recipe_name AS recipe, hotfix_date::text AS date, text, status,
               extract(epoch FROM first_seen)::bigint AS seen_ts
        FROM game.hotfix_line WHERE status <> 'live' AND first_seen > now() - make_interval(days => %s) {extra2}
        ORDER BY hotfix_date DESC, line_id LIMIT 100""", args2)
    return {"changes": out, "announced": announced}


@app.get("/api/changes")
def recipe_changes(days: int = Query(14, ge=1, le=90)):
    """Recipe changes now live on the site, newest first, and announced ones still pending."""
    with db() as conn:
        return _changes(conn, days)


def _craft_history(conn, house_id: int, made: list[dict], hour_ts: list[int], day_list: list[str],
                   days: int) -> dict:
    """Craft cost of the item page's recipe at each hour and day on the chart
    (web/crafthistory.py): today's material choices, priced at that time."""
    out = {"hourly": [], "daily": []}
    if not made:
        return out
    best = _best_recipe(made)
    makers = _makers_for(conn, house_id, {m["item_id"] for m in best["mats"]["reagents"] if m["how"] == "craft"})
    flat = crafthistory.flatten(best["mats"]["reagents"], best["mats"].get("avg_yield") or 1, makers)
    if flat is None:
        return out
    ah, fixed = flat
    hp, dp = {i: [] for i in ah}, {i: [] for i in ah}
    if ah:
        for iid, ts, c in conn.execute("""
                SELECT item_id, extract(epoch FROM hour)::bigint, p5_c FROM market.price_hourly
                WHERE house_id = %s AND item_id = ANY(%s) AND hour > now() - make_interval(days => %s)
                ORDER BY hour""", (house_id, list(ah), days + 2)):
            hp[iid].append((ts, c))
        for iid, day, c in conn.execute("""
                SELECT item_id, day::text, close_c FROM market.price_daily
                WHERE house_id = %s AND item_id = ANY(%s) AND day > current_date - %s AND close_c > 0
                ORDER BY day""", (house_id, list(ah), days + 7)):
            dp[iid].append((day, c))
    out["hourly"] = [{"ts": t, "c": c} for t, c in crafthistory.series(ah, fixed, hp, hour_ts) if c]
    out["daily"] = [{"day": t, "c": c} for t, c in crafthistory.series(ah, fixed, dp, day_list) if c]
    return out


# ---------------------------------------------------------------------------
# The Floor's live layer (web/floorlive.py): prices from players' AH scans that are newer than
# Blizzard's latest snapshot. Only "right now" numbers; averages and craft costs stay on Blizzard's.
# ---------------------------------------------------------------------------
def live_prices(conn, house_id: int, item_ids=None) -> dict:
    extra, params = "", [house_id, house_id, floorlive.LIVE_MAX_AGE_S]
    if item_ids is not None:
        extra, params = "AND lp.item_id = ANY(%s)", params + [list(item_ids)]
    out = {}
    for item, mn, p5, qty, seen, n in conn.execute(f"""
            SELECT lp.item_id, lp.min_c, lp.p5_c, lp.qty, lp.seen_at, lp.installs FROM calc.live_price lp
            WHERE lp.house_id = %s
              AND lp.seen_at > coalesce((SELECT max(taken_at) FROM market.snapshot WHERE house_id = %s), '-infinity')
              AND lp.seen_at > now() - make_interval(secs => %s) {extra}""", params):
        out[item] = {"min_c": mn, "p5_c": p5, "qty": qty, "seen_ts": int(seen.timestamp()),
                     "age_min": int((time.time() - seen.timestamp()) // 60), "installs": n}
    return out


@app.get("/api/live/{house_id}.lua", include_in_schema=False)
def live_lua(house_id: int):
    """ForeverTicker_Data/Live.lua: the realm's current live prices, fetched by the app every 2 minutes."""
    check_house(house_id)
    with db() as conn:
        rows = live_prices(conn, house_id)
        base = conn.execute("SELECT max(taken_at) FROM market.snapshot WHERE house_id = %s", (house_id,)).fetchone()[0]
    text = floorlive.live_lua(house_id, HOUSES[house_id], int(time.time()), int(base.timestamp()) if base else 0,
                              [(i, r["min_c"], r["p5_c"], r["qty"], r["seen_ts"], r["installs"]) for i, r in sorted(rows.items())])
    return Response(text, media_type="text/plain; charset=utf-8", headers={"Cache-Control": "public, max-age=60"})


@app.get("/api/floor/stats")
def floor_stats(house_id: int | None = None):
    """How much the Floor is doing, and how right it has been: counts only, never who."""
    if house_id is not None:
        check_house(house_id)
    where, params = ("WHERE house_id = %s", [house_id]) if house_id is not None else ("", [])
    with db() as conn:
        a = conn.execute(f"""SELECT count(DISTINCT install_id), count(*) FILTER (WHERE trusted)
                             FROM crowd.scan_check {where} {'AND' if where else 'WHERE'} scan_at > now() - interval '24 hours'""",
                         params).fetchone()
        g = conn.execute(f"""SELECT coalesce(sum(graded), 0), coalesce(sum(within10), 0), coalesce(sum(closer), 0)
                             FROM crowd.scan_check {where} {'AND' if where else 'WHERE'} verified_at > now() - interval '7 days'""",
                         params).fetchone()
        live_now = sum(len(live_prices(conn, h)) for h in ([house_id] if house_id is not None else HOUSES))
    graded = int(g[0])
    return {"sharers_24h": a[0], "trusted_scans_24h": a[1], "live_items_now": live_now,
            "graded_moves_7d": graded,
            "within_10pct_7d": round(g[1] / graded, 3) if graded else None,
            "closer_than_blizzard_7d": round(g[2] / graded, 3) if graded else None}


@app.get("/api/ticker/{house_id}/{item_id}")
def ticker(house_id: int, item_id: int, days: int = Query(14, ge=1, le=365)):
    check_house(house_id)
    with db() as conn:
        hourly = rows(conn, """
            SELECT extract(epoch FROM hour)::bigint AS ts, p5_c AS p5_copper, min_c AS min_copper, qty AS total_qty
            FROM market.price_hourly
            WHERE house_id = %s AND item_id = %s AND hour > now() - make_interval(days => %s)
            ORDER BY hour""", (house_id, item_id, max(2, days)))
        if not hourly:
            raise HTTPException(404, "No price data for this item on this realm yet.")
        item = rows(conn, "SELECT name, quality, item_level, class_id, subclass, icon, meta FROM game.item WHERE item_id = %s",
                    (item_id,))
        item = item[0] if item else {"name": f"Item {item_id}", "quality": None, "item_level": None,
                                     "class_id": None, "subclass": None, "icon": None, "meta": {}}
        daily = rows(conn, """
            SELECT day::text AS day, open_c, high_c, low_c, close_c, avg_qty, NULL AS ticks
            FROM market.price_daily WHERE house_id = %s AND item_id = %s AND day > current_date - %s
            ORDER BY day""", (house_id, item_id, max(30, days)))
        val = rows(conn, "SELECT market_c, region_c, confidence, inputs FROM calc.item_value WHERE house_id = %s AND item_id = %s",
                   (house_id, item_id))
        trend = rows(conn, "SELECT * FROM calc.item_trend WHERE house_id = %s AND item_id = %s", (house_id, item_id))
        made = rows(conn, CRAFT_SQL.format(extra="AND r.output_item_id = %s"), (house_id, item_id))
        uses = rows(conn, CRAFT_SQL.format(extra="AND c.mats->'reagents' @> %s::jsonb AND r.output_item_id IS NOT NULL"),
                    (house_id, f'[{{"item_id": {item_id}}}]'))
        _names_for(conn, made + uses)
        latest_row = conn.execute("SELECT seen_at FROM market.price_latest WHERE house_id = %s AND item_id = %s",
                                  (house_id, item_id)).fetchone()
        live = live_prices(conn, house_id, [item_id]).get(item_id)
        craft_history = _craft_history(conn, house_id, made, [h["ts"] for h in hourly],
                                       [d["day"] for d in daily], max(30, days))
        craft_now = _craft_now(conn, house_id, _best_recipe(made)) if made else None
        recent = _changes(conn, 30, _best_recipe(made)["recipe_id"]) if made else None
        now_all = _now_all(conn, house_id) if uses else {}

    latest = hourly[-1]
    now_ts = latest["ts"]

    def window(sec):
        return [h for h in hourly if h["ts"] > now_ts - sec] or hourly

    d1, d7, d14 = window(86400), window(7 * 86400), window(14 * 86400)
    avg7 = sum(h["p5_copper"] for h in d7) / len(d7)
    avg7q = sum(h["total_qty"] for h in d7) / len(d7)
    day_open = d1[0]["p5_copper"]
    change = latest["p5_copper"] - day_open
    v = val[0] if val else {}
    this_recipe = None
    if made:
        # Prefer a recipe anyone can repeat; a cooldown recipe only when it is the only way.
        best = _best_recipe(made)
        this_recipe = _craft_row(best, best["out_market"], craft_now)
        this_recipe["now"] = craft_now
        this_recipe["changed"] = (recent or {}).get("changes", [None])[0] if (recent or {}).get("changes") else None
        this_recipe["announced"] = (recent or {}).get("announced") or []
    related = [_craft_row(c, c["out_market"], now_all.get(c["recipe_id"])) for c in uses]
    related.sort(key=lambda e: (STATUS_RANK.get(e["status"], 5), -(e["net_profit_c"] or 0)))
    region = REGION_NAME.get(house_id // 10000, "Region")
    with db() as conn:
        de_block = item_disenchant_block(
            conn, house_id, item, int(latest["p5_copper"] or 0),
            craft_c=(this_recipe or {}).get("craft_cost_c") or 0 if (this_recipe or {}).get("status") != "NO DATA" else 0)
    return {
        "house_id": house_id, "house_name": HOUSES[house_id], "item_id": item_id,
        "name": item["name"], "icon_url": icon_url(item["icon"]),
        "quality": QUALITY.get(item["quality"], "Common"),
        "item_class": (item.get("meta") or {}).get("class_name") or "Item", "subclass": item["subclass"] or "",
        "ilvl": item["item_level"], "item_source": (item.get("meta") or {}).get("source", "forever"),
        "latest": latest,
        "snapshot_age_min": None if not latest_row else int((time.time() - latest_row[0].timestamp()) // 60),
        "snapshot_ts": None if not latest_row else int(latest_row[0].timestamp()),   # Blizzard's Last-Modified
        "live": live,     # the Floor: newer than Blizzard's snapshot, or None (web/floorlive.py)
        "change_copper": change,
        "change_pct": round(change / day_open * 100, 2) if day_open > 0 else 0.0,
        "day_low": min(h["p5_copper"] for h in d1), "day_high": max(h["p5_copper"] for h in d1),
        "d14_low": min(h["p5_copper"] for h in d14), "d14_high": max(h["p5_copper"] for h in d14),
        "avg_7d_copper": int(avg7),
        "vs_7d_pct": round((latest["p5_copper"] - avg7) / avg7 * 100, 2) if avg7 > 0 else 0.0,
        "supply_vs_7d_pct": round((latest["total_qty"] - avg7q) / avg7q * 100, 1) if avg7q > 0 else 0.0,
        "hourly": hourly, "daily": daily,
        "market_c": v.get("market_c"), "confidence": v.get("confidence"),
        "flags": (v.get("inputs") or {}).get("flags", []), "value_inputs": v.get("inputs"),
        "region": region, "region_avg_c": v.get("region_c"),
        "trend": trend[0] if trend else None,
        "this_recipe": this_recipe, "related_crafts": related[:12],
        "craft_history": craft_history,
        "disenchant": de_block,
    }


# ---------------------------------------------------------------------------
# Disenchanting (odds and math in disenchant.py)
# ---------------------------------------------------------------------------
def de_mat_prices(conn, house_id: int, item_ids) -> dict[int, tuple[int, int]]:
    """{material: (today's cheap end p5, 7-day average p5)} on this house, from
    Blizzard AH data only. (0, 0) when the material has no price here."""
    out = {i: (0, 0) for i in item_ids}
    if not out:
        return out
    for iid, live, avg in conn.execute("""
            SELECT l.item_id, CASE WHEN l.qty > 0 THEN l.p5_c ELSE 0 END,
                   (SELECT avg(h.p5_c) FROM market.price_hourly h WHERE h.house_id = l.house_id
                     AND h.item_id = l.item_id AND h.hour > now() - interval '7 days')
            FROM market.price_latest l WHERE l.house_id = %s AND l.item_id = ANY(%s)""",
            (house_id, list(out))):
        out[iid] = (int(live or 0), int(avg or 0))
    return out


def item_disenchant_block(conn, house_id: int, item: dict, buy_c: int, craft_c: int = 0,
                          batch: int = _disenchant.MIN_BATCH, salvager: bool = False) -> dict:
    _disenchant.refresh_observations(conn)
    kind, reason = _disenchant.classify(item)
    if not kind:
        return {"can_de": False, "reason": reason, "ilvl": item.get("item_level")}
    ilvl = int(item["item_level"])
    prices = de_mat_prices(conn, house_id, _disenchant.model_mat_ids(kind, ilvl))
    res = _disenchant.evaluate(kind, ilvl, prices, batch=batch, cost_per_item_c=buy_c, salvager=salvager)
    res["can_de"] = True
    res["cost_basis"] = "buy"
    res["required_level"] = (item.get("meta") or {}).get("required_level")
    if craft_c > 0:
        crafted = _disenchant.evaluate(kind, ilvl, prices, batch=batch, cost_per_item_c=craft_c, salvager=salvager)
        res["craft"] = {k: crafted[k] for k in ("cost_per_item_c", "batch_cost_c", "batch_net_ev_c",
                                                 "batch_net_p10_c", "batch_net_p90_c", "batch_safe_net_c",
                                                 "prob_profit")}
    return res


# ---------------------------------------------------------------------------
# Raid consumables calculator (math in consumes.py)
# ---------------------------------------------------------------------------
@app.get("/api/consumes/{house_id}")
def consumes_calc(house_id: int, items: str = Query(..., max_length=800),
                  pick: str = Query("", max_length=600)):
    """items=13512:2,13454:20 -> AH buy-now vs craft-now cost for the list.
    pick=13512:c,13454:a -> the player's own buy (a) / craft (c) choice per item."""
    check_house(house_id)
    picks = {}
    for part in pick.split(",")[:40]:
        iid, _, how = part.partition(":")
        if iid.strip().isdigit() and how.strip() in ("a", "c"):
            picks[int(iid)] = "ah" if how.strip() == "a" else "craft"
    lines = []
    for part in items.split(",")[:40]:
        iid, _, qty = part.partition(":")
        if iid.strip().isdigit() and qty.strip().isdigit() and 0 < int(qty) <= 1000:
            lines.append((int(iid), int(qty)))
    if not lines:
        raise HTTPException(400, "Give items as id:qty, e.g. 13512:2,13454:20")
    ids = [i for i, _ in lines]
    with db() as conn:
        best = _cheapest_recipes(conn, house_id, ids)
        recipes = {i: (mats["reagents"], mats.get("avg_yield") or 1) for i, mats in best.items()}
        makers = _makers_for(conn, house_id, {m["item_id"] for rec in recipes.values() for m in rec[0]
                                                if m["how"] == "craft"})
        involved = set(ids) | {m["item_id"] for rec in list(recipes.values()) + list(makers.values()) for m in rec[0]}
        depth = {iid: (list(p), list(q)) for iid, p, q in conn.execute(
            "SELECT item_id, prices, qtys FROM market.depth_latest WHERE house_id = %s AND item_id = ANY(%s)",
            (house_id, list(involved)))}
        info = {r["item_id"]: r for r in rows(conn,
            "SELECT item_id, name, icon, quality FROM game.item WHERE item_id = ANY(%s)", (list(involved),))}
        snap = conn.execute("SELECT max(seen_at) FROM market.depth_latest WHERE house_id = %s",
                            (house_id,)).fetchone()[0]
    out = consumes.plan(lines, recipes, makers, depth, picks)

    def named(d):
        it = info.get(d["item_id"], {})
        return {**d, "name": it.get("name") or f"Item {d['item_id']}", "icon_url": icon_url(it.get("icon")),
                "quality": it.get("quality")}
    out["lines"] = [named(l) for l in out["lines"]]
    for l in out["lines"]:
        if l.get("craft") and l["craft"]["farm"]:
            l["craft"]["farm"] = [{"item_id": k, "qty": v, "name": (info.get(k) or {}).get("name") or f"Item {k}"}
                                  for k, v in l["craft"]["farm"].items()]
        elif l.get("craft"):
            l["craft"]["farm"] = []
        if l.get("craft"):
            l["craft"]["short_mats"] = [(info.get(k) or {}).get("name") or f"Item {k}" for k in l["craft"]["short_mats"]]
    out["materials"] = sorted((named(m) for m in out["materials"]),
                              key=lambda m: ({"buy": 0, "vendor": 1, "farm": 2}[m["how"]], -m.get("cost", 0)))
    out["as_of"] = snap.isoformat() if snap else None
    return out


# ---------------------------------------------------------------------------
# ForeverTicker Floor: the addon's data file and the companion app's uploads
# ---------------------------------------------------------------------------
def _addon_history(conn, house_id: int, items: dict) -> tuple[dict, int]:
    """The 7-day ticker for the most traded items: 28 six-hour points and 7 days of units sold."""
    step = addondata.HIST_STEP_S
    now = int(time.time()) // step * step
    start = now - (addondata.HIST_POINTS - 1) * step
    traded = sorted((i for i, r in items.items() if (r.get("sold_per_day") or 0) > 0),
                    key=lambda i: -(items[i].get("sold_per_day") or 0))[:addondata.HIST_MAX]
    if not traded:
        return {}, start
    points = {i: [None] * addondata.HIST_POINTS for i in traded}
    for iid, slot, p5 in conn.execute("""
            SELECT item_id, floor((extract(epoch FROM hour) - %s) / %s)::int AS slot, avg(p5_c)::bigint
            FROM market.price_hourly
            WHERE house_id = %s AND item_id = ANY(%s) AND hour >= to_timestamp(%s)
            GROUP BY 1, 2""", (start, step, house_id, traded, start)):
        if 0 <= slot < addondata.HIST_POINTS:
            points[iid][slot] = p5
    today = dt.datetime.now(dt.timezone.utc).date()
    volumes = {i: [0] * 7 for i in traded}
    for iid, day, q in conn.execute("""
            SELECT item_id, day, sold_qty FROM market.sale_daily
            WHERE house_id = %s AND item_id = ANY(%s) AND day > %s""",
            (house_id, traded, today - dt.timedelta(days=7))):
        idx = 6 - (today - day).days
        if 0 <= idx < 7:
            volumes[iid][idx] = q
    return addondata.hist_rows(points, volumes), start


ROUTE_SKIP = {"Fishing", "Herbalism", "Skinning", "Mining"}     # gathering: nothing to craft


def _addon_routes(conn, house_id: int, recipes: list[dict]) -> dict[str, list[dict]]:
    """The cheapest 1-300 route per crafting profession, for the addon's Leveling page.
    A profession that fails to plan is left out; the rest of the file still ships."""
    out = {}
    for prof in sorted({r["profession"] for r in recipes} - ROUTE_SKIP):
        try:
            data = leveling.load(conn, house_id, prof)
            if data is None:
                continue
            plan = leveling.plan(data, 1, 300, mode="flat")
            if plan.get("brackets"):
                out[prof] = plan["brackets"]
        except Exception as e:                      # never let one route break the price file
            print(f"addon route {house_id} {prof}: {type(e).__name__}: {e}", flush=True)
    return out


def addon_text(house_id: int) -> str:
    """Data.lua for one realm (web/addondata.py), rebuilt once per engine run."""
    check_house(house_id)
    with db() as conn:
        def build():
            items: dict[int, dict] = {}
            for r in rows(conn, """
                    SELECT pl.item_id, pl.min_c, pl.p5_c, pl.qty, iv.market_c, iv.region_c,
                           iv.sold_per_day, iv.sell_through, it.avg_7d_c AS avg7_c
                    FROM market.price_latest pl
                    LEFT JOIN calc.item_value iv USING (house_id, item_id)
                    LEFT JOIN calc.item_trend it USING (house_id, item_id)
                    WHERE pl.house_id = %s""", (house_id,)):
                items[r["item_id"]] = r
            recipes = rows(conn, """
                    SELECT c.recipe_id, r.output_item_id AS out, c.cost_c, c.mats, r.name, p.name AS profession,
                           r.skill_learn, r.skill_yellow, r.skill_green, r.skill_gray
                    FROM calc.craft c JOIN game.recipe r USING (recipe_id) JOIN game.profession p USING (profession_id)
                    WHERE c.house_id = %s AND r.in_forever""", (house_id,))
            crafts = addondata.craft_costs([r for r in recipes if r["out"]])
            for iid, (cost, farm) in crafts.items():
                row = items.setdefault(iid, {})
                row["craft_c"], row["farm"] = cost, farm
            updated = conn.execute("""SELECT max(ended_at) FROM ops.job_run
                                      WHERE job = 'price' AND status = 'ok'""").fetchone()[0]
            wanted = set(items) | {r["out"] for r in recipes if r["out"]} | \
                {g["item_id"] for r in recipes for g in (r["mats"] or {}).get("reagents") or []}
            names = {i: n for i, n in conn.execute(
                "SELECT item_id, name FROM game.item WHERE item_id = ANY(%s)", (list(wanted),))}
            hist, hist_start = _addon_history(conn, house_id, items)
            snapshot = conn.execute("SELECT max(taken_at) FROM market.snapshot WHERE house_id = %s",
                                    (house_id,)).fetchone()[0]
            _disenchant.refresh_observations(conn)
            return addondata.build(house_id, HOUSES[house_id], updated, items, _disenchant.table_json(),
                                   names=names, recipes=recipes, hist=hist, hist_start=hist_start,
                                   snapshot=snapshot, routes=_addon_routes(conn, house_id, recipes))
        return cached(("addon", house_id), engine_version(conn), build)


@app.get("/api/addon/{house_id}.lua", include_in_schema=False)
def addon_data(house_id: int, request: Request):
    text = addon_text(house_id)
    if addondata.is_v1_app(request.headers.get("user-agent")):
        return Response(text + addondata.V1_NOTICE, media_type="text/plain; charset=utf-8",
                        headers={"Cache-Control": "no-store"})
    return Response(text, media_type="text/plain; charset=utf-8",
                    headers={"Cache-Control": "public, max-age=300"})


@app.get("/api/addon/{house_id}.zip", include_in_schema=False)
def addon_data_zip(house_id: int):
    """The same prices as ForeverTicker_Data.zip, for players without the app."""
    text = addon_text(house_id)
    name = HOUSES[house_id].replace(" ", "").replace("•", "-").replace("-", "")
    return Response(addondata.data_zip(text), media_type="application/zip",
                    headers={"Cache-Control": "public, max-age=300",
                             "Content-Disposition": f'attachment; filename="ForeverTicker_Data-{name}.zip"'})


@app.post("/api/floor/upload", include_in_schema=False)
async def floor_upload(request: Request):
    """The companion app's opt-in uploads (web/floor.py checks them). Stored as-is in
    crowd.inbox, the one table the site may write; server/floor_ingest.py files them.
    No IP address is read or stored: the app's random install ID is the only tag."""
    body = await request.body()
    if len(body) > floor.MAX_BODY:
        raise HTTPException(413, "Upload too large.")
    try:
        up = floor.check_envelope(body)
    except floor.Rejected as e:
        raise HTTPException(400, str(e))
    check_house(up["house"])
    with db() as conn:
        recent = conn.execute("""SELECT count(*) FROM crowd.inbox
                                 WHERE install_id = %s AND received_at > now() - interval '1 hour'""",
                              (up["install"],)).fetchone()[0]
        if recent >= floor.MAX_UPLOADS_PER_HOUR:
            raise HTTPException(429, "Too many uploads this hour; the app will retry later.")
        backlog = conn.execute("SELECT count(*) FROM crowd.inbox").fetchone()[0]
        if backlog >= floor.MAX_BACKLOG:
            raise HTTPException(503, "Busy; the app will retry later.")
        blocked = conn.execute("SELECT blocked FROM crowd.install WHERE install_id = %s",
                               (up["install"],)).fetchone()
        if blocked and blocked[0]:
            return {"ok": True}       # silently dropped; nothing to retry
        conn.execute("""INSERT INTO crowd.inbox (install_id, house_id, app_version, addon_version, payload, bytes)
                        VALUES (%s, %s, %s, %s, %s, %s)""",
                     (up["install"], up["house"], up["app"], up["addon"], body.decode("utf-8"), len(body)))
    return {"ok": True}


@app.get("/api/disenchant/table")
def disenchant_table():
    """The odds and quantities used, per kind and item-level band."""
    with db() as conn:
        _disenchant.refresh_observations(conn)
    return _disenchant.table_json()


@app.get("/api/disenchant/{house_id}/item/{item_id}")
def item_disenchant(house_id: int, item_id: int, batch: int = Query(10, ge=10, le=1000),
                    cost_c: int | None = Query(None, ge=0), salvager: bool = False):
    check_house(house_id)
    with db() as conn:
        it = rows(conn, "SELECT item_level, quality, class_id, meta FROM game.item WHERE item_id = %s", (item_id,))
        if not it:
            raise HTTPException(404, "Unknown item.")
        if cost_c is None:
            last = conn.execute("SELECT p5_c FROM market.price_latest WHERE house_id = %s AND item_id = %s "
                                "AND qty > 0", (house_id, item_id)).fetchone()
            if not last:
                raise HTTPException(404, "No price for this item on this realm right now.")
            cost_c = int(last[0])
        return item_disenchant_block(conn, house_id, it[0], cost_c, batch=batch, salvager=salvager)


@app.get("/api/disenchant/{house_id}/deals")
def disenchant_deals(house_id: int, quality: int = Query(2, ge=2, le=3), type: str = Query("any"),
                     min_ilvl: int = Query(56, ge=1, le=88), max_ilvl: int = Query(88, ge=1, le=88),
                     batch: int = Query(25, ge=10, le=1000), only_profit: bool = True,
                     sort: str = Query("profit"), limit: int = Query(100, ge=1, le=300),
                     level_by: str = Query("req"), salvager: bool = False):
    """Gear listed on this realm right now, against what disenchanting it is worth.
    Value depends only on type, quality and item-level band, so each band is worked
    out once. Buy price = the cheapest listing now."""
    check_house(house_id)
    if type not in ("any", "armor", "weapon"):
        raise HTTPException(400, "type must be any, armor or weapon")
    with db() as conn:
        def build():
            items = rows(conn, """
                SELECT i.item_id, i.name, i.icon, i.item_level, i.quality, i.class_id, i.meta,
                       l.min_c, l.qty
                FROM market.price_latest l JOIN game.item i USING (item_id)
                WHERE l.house_id = %s AND l.qty > 0 AND i.quality = %s AND i.class_id IN (2, 4)
                  AND """ + ("coalesce((i.meta->>'required_level')::int, 0)" if level_by == "req" else "i.item_level")
                + " BETWEEN %s AND %s", (house_id, quality, min_ilvl, max_ilvl))
            _disenchant.refresh_observations(conn)
            bands, out = {}, []
            for it in items:
                kind, _ = _disenchant.classify(it)
                if not kind or (type != "any" and quality == 2 and kind != type):
                    continue
                band = _disenchant.find_band(kind, int(it["item_level"]))
                key = (kind, band[0])
                if key not in bands:
                    prices = de_mat_prices(conn, house_id, _disenchant.model_mat_ids(kind, band[0]))
                    r = _disenchant.evaluate(kind, band[0], prices, batch=batch, salvager=salvager)
                    bands[key] = {"ev": r["ev_per_de_c"], "safe": r["safe_max_buy_c"],
                                  "missing": r["missing_prices"]}
                b = bands[key]
                buy = int(it["min_c"])
                row = {"item_id": it["item_id"], "name": it["name"], "icon_url": icon_url(it["icon"]),
                       "ilvl": it["item_level"], "required_level": (it["meta"] or {}).get("required_level"),
                       "kind": kind, "kind_label": _disenchant.KIND_LABELS[kind], "band": [band[0], band[1]],
                       "req_band": list(_disenchant.req_band(band[0], band[1])), "listed": it["qty"], "buy_c": buy, "break_even_c": b["ev"], "safe_max_buy_c": b["safe"],
                       "profit_avg_c": b["ev"] - buy, "profit_safe_c": b["safe"] - buy,
                       "missing_prices": b["missing"]}
                if only_profit and row["profit_avg_c"] <= 0:
                    continue
                out.append(row)
            key_fn = {"price": lambda r: (r["buy_c"], -r["profit_safe_c"]),
                      "ilvl": lambda r: (-r["ilvl"], r["buy_c"])}.get(sort, lambda r: (-r["profit_safe_c"], r["buy_c"]))
            out.sort(key=key_fn)
            return {"batch": batch, "count": len(out), "items": out[:limit],
                    "note": "Buy price is each item's cheapest listing right now. Value assumes a batch of "
                            f"{batch} disenchants from the same band; odds are unconfirmed for WoW: Forever."}
        level_by = "req" if level_by == "req" else "ilvl"
        key = ("dedeals", house_id, quality, type, min_ilvl, max_ilvl, batch, only_profit, sort, limit, level_by, salvager)
        return cached(key, engine_version(conn), build)


DE_CRAFT_BATCH = 20          # the list judges each craft over a 20-disenchant session...
DE_CRAFT_MIN_PROB = 0.80     # ...and shows it only if 8 in 10 such sessions end in profit


@app.get("/api/disenchant/{house_id}/craft")
def disenchant_craft(house_id: int, per_bracket: int = Query(10, ge=1, le=50), salvager: bool = Query(False)):
    """Cheapest gear to craft for disenchanting, per required-level bracket of 5:
    every craftable weapon or armor piece (green or better) that can be
    disenchanted, priced at what it costs to craft RIGHT NOW (_now_all: the last
    scan's listings), with the typical 3-day cost beside it. Recipes with a cooldown or
    soulbound materials are left out (can't be repeated); a recipe with a
    material not listed right now is skipped, never guessed. Only crafts that
    end in profit in 80%+ of 20-disenchant sessions (materials sold after the AH
    cut, at today's prices) are listed."""
    check_house(house_id)
    with db() as conn:
        def build():
            items = rows(conn, """
                SELECT c.recipe_id, c.cost_c, c.mats, r.name AS recipe, p.name AS profession,
                       i.item_id, i.name, i.icon, i.item_level, i.quality, i.class_id, i.meta
                FROM calc.craft c JOIN game.recipe r USING (recipe_id)
                JOIN game.profession p USING (profession_id)
                JOIN game.item i ON i.item_id = r.output_item_id
                WHERE c.house_id = %s AND i.class_id IN (2, 4) AND i.quality BETWEEN 2 AND 4
                  AND NOT coalesce((c.mats->>'cooldown')::boolean, false)
                  AND coalesce(jsonb_array_length(c.mats->'farm'), 0) = 0""", (house_id,))
            now = _now_all(conn, house_id)
            _disenchant.refresh_observations(conn)
            best, unpriced, losing = {}, 0, 0
            mat_ids = set()
            for it in items:
                kind, _ = _disenchant.classify(it)
                if kind:
                    mat_ids.update(_disenchant.model_mat_ids(kind, int(it["item_level"])))
            prices = de_mat_prices(conn, house_id, mat_ids)
            for it in items:
                kind, _ = _disenchant.classify(it)
                if not kind:
                    continue
                n = now.get(it["recipe_id"])
                if not n or not n["complete"]:
                    unpriced += 1            # a material isn't listed in the quantity needed right now
                    continue
                cost = n["per_item"]
                typical = int(round(it["cost_c"] / float(it["mats"].get("avg_yield") or 1)))
                req = (it["meta"] or {}).get("required_level") or max(1, int(it["item_level"]) - _disenchant.REQ_OFFSET)
                row = {"item_id": it["item_id"], "name": it["name"], "icon_url": icon_url(it["icon"]),
                       "profession": it["profession"], "recipe": it["recipe"], "required_level": int(req),
                       "ilvl": it["item_level"], "kind": kind, "kind_label": _disenchant.KIND_LABELS[kind],
                       "craft_c": cost, "typical_c": typical}
                ev = _disenchant.evaluate(kind, int(it["item_level"]), prices, batch=DE_CRAFT_BATCH,
                                          cost_per_item_c=cost, salvager=salvager)
                # a material with no price counts as worth nothing, so it can only make a craft look worse
                if not ev or (ev["prob_profit"] or 0) < DE_CRAFT_MIN_PROB:
                    losing += 1              # likely to lose money: not listed
                    continue
                row.update(prob_profit=ev["prob_profit"], net_ev_c=ev["batch_net_ev_c"],
                           net_p10_c=ev["batch_net_p10_c"])
                if it["item_id"] not in best or cost < best[it["item_id"]]["craft_c"]:
                    best[it["item_id"]] = row          # one row per item: its cheapest recipe
            brackets = {}
            for row in best.values():
                lo = (row["required_level"] - 1) // 5 * 5 + 1
                brackets.setdefault(lo, []).append(row)
            out = [{"req_min": lo, "req_max": lo + 4, "count": len(brackets[lo]),
                    "items": sorted(brackets[lo], key=lambda r: (r["craft_c"], r["name"]))[:per_bracket]}
                   for lo in sorted(brackets, reverse=True)]
            return {"brackets": out, "unpriced": unpriced, "losing": losing, "batch": DE_CRAFT_BATCH,
                    "min_prob": DE_CRAFT_MIN_PROB, "salvager": salvager,
                    "note": f"Only crafts that end in profit in at least {DE_CRAFT_MIN_PROB:.0%} of "
                            f"{DE_CRAFT_BATCH}-disenchant sessions are listed ({losing} others hidden"
                            f"{', with the Arcane Salvager bonus' if salvager else ''}). "
                            "Right now = every material bought off the listings up at the last scan (walking up "
                            "them for the quantity), vendor goods like thread at vendor price, and crafted parts "
                            "made or bought, whichever is cheaper. Typical = the 3-day price the rest of the site uses."
                            + (f" {unpriced} recipes skipped: a material isn't listed in the quantity needed right now."
                               if unpriced else "")}
        return cached(("decraft", house_id, per_bracket, salvager), engine_version(conn), build)


@app.get("/api/disenchant/{house_id}/calc")
def disenchant_calc(house_id: int, kind: str = Query("armor"), ilvl: int = Query(60, ge=1, le=88),
                    batch: int = Query(25, ge=10, le=1000), cost_c: int = Query(0, ge=0),
                    salvager: bool = False):
    check_house(house_id)
    if kind not in _disenchant.KINDS:
        raise HTTPException(400, "kind must be armor, weapon, rare or epic")
    if not _disenchant.find_band(kind, ilvl):
        raise HTTPException(400, f"No disenchant table row for {kind} item level {ilvl}")
    with db() as conn:
        _disenchant.refresh_observations(conn)
        prices = de_mat_prices(conn, house_id, _disenchant.model_mat_ids(kind, ilvl))
    res = _disenchant.evaluate(kind, ilvl, prices, batch=batch, cost_per_item_c=cost_c, salvager=salvager)
    res["can_de"] = True
    return res


@app.get("/api/movers")
def movers(house_id: int = 110, limit: int = Query(15, ge=1, le=25)):
    """Biggest 24h price moves among goods that really trade: sold every day (5+ a day), not
    gear (each listing is its own piece, so 'price moves' there are just different listings),
    recipes, quest items or writs.
    Replaces v1's "trending", which counted visitor IPs; v2 keeps no visitor data."""
    check_house(house_id)
    with db() as conn:
        def build():
            return rows(conn, """
                SELECT t.item_id, i.name, i.icon, t.last_c, t.change_24h
                FROM calc.item_trend t
                JOIN calc.item_value v USING (house_id, item_id)
                JOIN game.item i USING (item_id)
                WHERE t.house_id = %s AND t.change_24h IS NOT NULL AND v.confidence >= 0.9
                  AND coalesce(i.class_id, 0) NOT IN (2, 4, 9, 12)   -- no gear, recipe patterns or quest items
                  AND i.name NOT LIKE '%%Writ%%'
                  AND coalesce(i.meta->>'binding', '') <> 'ON_ACQUIRE'
                  AND (v.inputs->>'avg_qty_72h')::numeric >= 20 AND t.last_c >= 1000
                  AND coalesce(v.sold_per_day, 0) >= 5
                ORDER BY abs(t.change_24h) DESC LIMIT %s""", (house_id, limit))
        out = cached(("movers", house_id, limit), engine_version(conn), build)
    return {"items": [{"item_id": r["item_id"], "name": r["name"], "icon_url": icon_url(r["icon"]),
                       "last_c": r["last_c"], "change_24h": r["change_24h"]} for r in out]}


@app.get("/api/leveling/{house_id}/{profession}")
def leveling_route(house_id: int, profession: str, start: int = Query(1, ge=1, le=299),
                   target: int = Query(300, ge=2, le=300), mode: str = "cheapest",
                   max_overpay_pct: float = Query(25.0, ge=0, le=200), baseline: str = "realm",
                   skip: str = Query("", max_length=2000)):
    check_house(house_id)
    if target <= start:
        raise HTTPException(400, "Target must be above start.")
    baseline = "region" if baseline == "region" else "realm"
    skips = frozenset(int(x) for x in skip.split(",")[:200] if x.strip().isdigit())
    with db() as conn:
        key = ("lvl", house_id, profession, start, target, mode, max_overpay_pct, baseline, skips)
        version = engine_version(conn) + "|" + leveling.data_version(conn)
        out = cached(key, version, lambda: leveling.solve(
            conn, house_id, profession, start, target, mode=mode, max_overpay_pct=max_overpay_pct, baseline=baseline,
            skip=skips))
    if "error" in out:
        raise HTTPException(404, out["error"])
    return out


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def security_headers(request, call_next):
    resp: Response = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "interest-cohort=(), browsing-topics=()"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; font-src 'self' data:; media-src 'self'; object-src 'none'; "
        "base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
    return resp
