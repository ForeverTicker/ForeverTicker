#!/usr/bin/env python3
"""ForeverTicker game-data sync: items, professions and recipes, from WoW: Forever only.

Source: Blizzard Game Data API, namespace static-forever-{region}. Professions,
recipes and reagents are Forever only. Items come from Forever when it has them;
WoW: Forever reuses original-game items unchanged, so an item missing from
Forever's list is taken from Classic Era and marked meta.source = 'classic1x'.
Nothing from retail. Writes:

  game.profession      the professions Forever lists (test entries skipped)
  game.recipe          every recipe: name, category, crafted item, yield
  game.recipe_reagent  what each recipe takes
  game.item            every item a recipe uses or makes, every recipe item
                       (pattern) Forever lists, plus every item seen on a
                       Forever auction house: name, quality, level, class,
                       vendor sell price, icon, and extras in meta

Not touched here (Blizzard's API does not have them; they come from the addon,
observed in WoW: Forever): recipe skill-up colours, trainer costs, which
vendors actually sell an item, disenchant odds.

Runs daily (ft-gamesync.timer, 05:20 UTC) so a Tuesday or Wednesday patch is
picked up the next morning, and lists what it added.

Run:  gamesync.py            new and changed items only (items already stored
                             are skipped unless older than 30 days)
      gamesync.py --full     re-fetch everything
"""
import os
from collections import defaultdict
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import psycopg
import requests
from psycopg.types.json import Jsonb

WEB = os.environ.get("FT_WEB_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web")
sys.path.insert(0, WEB)
import recipechange  # noqa: E402  (one set of rules for every recipe change)

DSN = os.environ.get("FT_DSN", "dbname=forever")
REGION = "us"
NS = f"static-forever-{REGION}"
# Items only: WoW: Forever reuses original-game items unchanged, but Blizzard's
# Forever item list leaves many of them out. When Forever has no entry, the
# item comes from Classic Era (the original item list) and is marked so.
ITEM_FALLBACK_NS = [f"static-classic1x-{REGION}"]
API = f"https://{REGION}.api.blizzard.com"
WORKERS = 8
QUALITY = {"POOR": 0, "COMMON": 1, "UNCOMMON": 2, "RARE": 3, "EPIC": 4, "LEGENDARY": 5,
           "ARTIFACT": 6, "HEIRLOOM": 7}


def log(msg: str) -> None:
    print(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} {msg}", flush=True)


class Bnet:
    def __init__(self):
        self.local = threading.local()
        self.token = None
        self.token_at = 0.0
        self.lock = threading.Lock()
        self.calls = 0

    def _session(self):
        if not hasattr(self.local, "s"):
            self.local.s = requests.Session()
        return self.local.s

    def _token(self):
        with self.lock:
            if self.token is None or time.time() - self.token_at > 3000:
                r = requests.post("https://oauth.battle.net/token", data={"grant_type": "client_credentials"},
                                  auth=(os.environ["BNET_CLIENT_ID"], os.environ["BNET_CLIENT_SECRET"]), timeout=30)
                r.raise_for_status()
                self.token, self.token_at = r.json()["access_token"], time.time()
            return self.token

    def get(self, path: str, ns: str = NS):
        """JSON for a path, None for 404. Retries 429 / 5xx / network errors."""
        sep = "&" if "?" in path else "?"
        url = f"{API}{path}{sep}namespace={ns}&locale=en_US"
        for attempt in range(6):
            try:
                r = self._session().get(url, headers={"Authorization": f"Bearer {self._token()}"}, timeout=30)
            except requests.RequestException:
                time.sleep(2 ** attempt)
                continue
            with self.lock:
                self.calls += 1
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
            if r.status_code == 401:
                with self.lock:
                    self.token = None
            time.sleep(min(30, 2 ** attempt))
        raise RuntimeError(f"giving up on {path}")


def yields(rd: dict):
    q = rd.get("crafted_quantity") or {}
    if "value" in q:
        v = max(1, round(q["value"]))
        return v, v
    lo, hi = q.get("minimum"), q.get("maximum")
    if lo is not None and hi is not None:
        return max(1, round(lo)), max(1, round(hi))
    return 1, 1


def fetch_recipes(api: Bnet):
    profs, recipes = [], []
    idx = api.get("/data/wow/profession/index") or {}
    for p in idx.get("professions", []):
        if "[DNT]" in p["name"] or "test" in p["name"].lower():
            continue
        profs.append((p["id"], p["name"]))
        pd = api.get(f"/data/wow/profession/{p['id']}") or {}
        for tier in pd.get("skill_tiers", []):
            st = api.get(f"/data/wow/profession/{p['id']}/skill-tier/{tier['id']}") or {}
            for cat in st.get("categories", []):
                for rc in cat.get("recipes", []):
                    recipes.append((p["id"], cat.get("name"), rc["id"]))
    log(f"professions: {len(profs)}, recipe links: {len(recipes)}")

    def one(link):
        prof_id, cat, rid = link
        rd = api.get(f"/data/wow/recipe/{rid}")
        if rd is None:
            return None
        out = rd.get("crafted_item") or rd.get("alliance_crafted_item") or rd.get("horde_crafted_item")
        lo, hi = yields(rd)
        reagents = {}
        for g in rd.get("reagents", []):
            iid = g["reagent"]["id"]
            reagents[iid] = reagents.get(iid, 0) + int(g["quantity"])
        return {"id": rid, "prof": prof_id, "name": rd.get("name") or f"recipe {rid}", "cat": cat,
                "out": out["id"] if out else None, "lo": lo, "hi": hi, "reagents": reagents,
                "rank": rd.get("rank")}

    seen, out = set(), []
    with ThreadPoolExecutor(WORKERS) as ex:
        for r in ex.map(one, recipes):
            if r and r["id"] not in seen:
                seen.add(r["id"])
                out.append(r)
    log(f"recipes fetched: {len(out)} ({len(recipes) - len(out)} missing or duplicate)")
    return profs, out


def fetch_pattern_ids(api: Bnet) -> set:
    """Every recipe item (patterns, plans, formulas, schematics) in Forever's item
    list, so the leveling planner knows a recipe needs one even when none is on
    the auction house. Blizzard's search returns at most 1,000 results per query,
    so it is asked in item-ID windows, and a full window is split in half."""
    ids = set()

    def window(lo, hi):
        js = api.get(f"/data/wow/search/item?item_class.id=9&id=[{lo},{hi}]&orderby=id&_pageSize=1000") or {}
        res = [r["data"]["id"] for r in js.get("results", []) if "data" in r]
        if len(res) >= 1000 and hi > lo:
            mid = (lo + hi) // 2
            window(lo, mid)
            window(mid + 1, hi)
        else:
            ids.update(res)

    for lo in range(0, 400000, 25000):
        window(lo, lo + 24999)
    return ids


def fetch_item(api: Bnet, iid: int):
    source, it = NS, api.get(f"/data/wow/item/{iid}")
    for fb in ITEM_FALLBACK_NS:
        if it is not None:
            break
        source, it = fb, api.get(f"/data/wow/item/{iid}", fb)
    if it is None:
        return iid, None
    media = api.get(f"/data/wow/media/item/{iid}", source) or {}
    icon = None
    for a in media.get("assets", []):
        if a.get("key") == "icon":
            icon = a["value"].rsplit("/", 1)[-1].removesuffix(".jpg")
    prev = it.get("preview_item") or {}
    meta = {
        "source": source.rsplit("-", 1)[0].removeprefix("static-"),   # 'forever' or 'classic1x'
        "purchase_price_c": it.get("purchase_price"),
        "purchase_quantity": it.get("purchase_quantity"),
        "required_level": it.get("required_level"),
        "inventory_type": (it.get("inventory_type") or {}).get("type"),
        "is_stackable": it.get("is_stackable"),
        "is_equippable": it.get("is_equippable"),
        "max_count": it.get("max_count"),
        "binding": (prev.get("binding") or {}).get("type"),
        "class_name": (it.get("item_class") or {}).get("name"),
    }
    return iid, {
        "name": it.get("name") or f"item {iid}",
        "quality": QUALITY.get((it.get("quality") or {}).get("type")),
        "level": it.get("level"),
        "class_id": (it.get("item_class") or {}).get("id"),
        "subclass": (it.get("item_subclass") or {}).get("name"),
        "sell": it.get("sell_price"),
        "icon": icon,
        "meta": {k: v for k, v in meta.items() if v is not None},
    }


# Season of Discovery recipes still in Blizzard's Forever data (and in the Forever client's
# tables) that are NOT in the game. The client can't tell them apart from the SoD recipes
# Forever kept (Greater Spellpower, Spellblasting, Cloak - Agility), so each one here was
# confirmed by hand: missing from a complete in-game list of Forever's 170 enchanting
# recipes, and checked by a max-level Forever enchanter (Dec 17, 2026).
# (name, a reagent that marks the SoD version when a real Forever recipe shares the name, or 0)
NOT_IN_FOREVER = [
    ("Enchant Bracer - Spell Power", 0),
    ("Enchant Bracer - Agility", 20725),        # the SoD one takes Nexus Crystals; Forever's takes 1 Vision Dust
    ("Enchant Weapon - Dismantle", 0),
    ("Enchant Weapon - Grand Crusader", 0),
    ("Enchant Weapon - Grand Sorcerer", 0),
    ("Enchant 2H Weapon - Grand Arcanist", 0),
    ("Enchant 2H Weapon - Grand Inquisitor", 0),
    ("Enchant Chest - Retricutioner", 0),
    ("Enchant Shield - Law of Nature", 0),
]

# An item is known to be in WoW: Forever if Blizzard's Forever item list has it,
# or it has ever been listed on a Forever auction house. A recipe whose output or
# any reagent is neither is hidden (in_forever = false): these are mostly Season
# of Discovery leftovers in Forever's profession tree. So is everything in NOT_IN_FOREVER.
MARK_SQL = """
WITH seen AS (
    SELECT DISTINCT item_id FROM market.price_daily
    UNION SELECT item_id FROM market.price_latest
),
known AS (
    SELECT i.item_id FROM game.item i
    WHERE coalesce(i.meta->>'source', 'forever') = 'forever' AND NOT coalesce((i.meta->>'missing')::boolean, false)
    UNION SELECT item_id FROM seen
),
listed AS (
    SELECT * FROM unnest(%(names)s::text[], %(marks)s::int[]) AS x(name, mark)
),
bad AS (
    SELECT r.recipe_id FROM game.recipe r
    WHERE (r.output_item_id IS NOT NULL AND r.output_item_id NOT IN (SELECT item_id FROM known))
       OR EXISTS (SELECT 1 FROM game.recipe_reagent g
                  WHERE g.recipe_id = r.recipe_id AND g.item_id NOT IN (SELECT item_id FROM known))
    UNION
    SELECT r.recipe_id FROM game.recipe r JOIN listed x ON x.name = r.name
    WHERE x.mark = 0 OR EXISTS (SELECT 1 FROM game.recipe_reagent g
                                WHERE g.recipe_id = r.recipe_id AND g.item_id = x.mark)
)
UPDATE game.recipe r SET in_forever = NOT (r.recipe_id IN (SELECT recipe_id FROM bad))
WHERE r.in_forever IS DISTINCT FROM NOT (r.recipe_id IN (SELECT recipe_id FROM bad))
"""


def mark_forever_recipes(conn) -> int:
    conn.execute(MARK_SQL, {"names": [n for n, _ in NOT_IN_FOREVER], "marks": [m for _, m in NOT_IN_FOREVER]})
    return conn.execute("SELECT count(*) FROM game.recipe WHERE NOT in_forever").fetchone()[0]


def main() -> int:
    if "--mark-only" in sys.argv:
        with psycopg.connect(DSN) as conn:
            log(f"recipes hidden: {mark_forever_recipes(conn):,}")
        return 0
    full = "--full" in sys.argv
    api = Bnet()
    t0 = time.monotonic()
    with psycopg.connect(DSN) as conn:
        run_id = conn.execute("INSERT INTO ops.job_run (job) VALUES ('gamesync') RETURNING run_id").fetchone()[0]
        conn.commit()
        try:
            profs, recipes = fetch_recipes(api)

            wanted = set()
            for r in recipes:
                wanted.update(r["reagents"])
                if r["out"]:
                    wanted.add(r["out"])
            wanted.update(x for (x,) in conn.execute("SELECT DISTINCT item_id FROM market.price_latest"))
            patterns = fetch_pattern_ids(api)
            log(f"recipe items (patterns) in Forever's list: {len(patterns):,}")
            wanted.update(patterns)
            if not full:
                fresh = {x for (x,) in conn.execute(
                    "SELECT item_id FROM game.item WHERE updated_at > now() - INTERVAL '30 days' "
                    "AND NOT coalesce((meta->>'missing')::boolean, false)")}
                todo = sorted(wanted - fresh)
            else:
                todo = sorted(wanted)
            log(f"items needed: {len(wanted):,}, fetching: {len(todo):,}")

            items, missing, done = {}, [], 0
            with ThreadPoolExecutor(WORKERS) as ex:
                for iid, data in ex.map(lambda i: fetch_item(api, i), todo):
                    done += 1
                    if data is None:
                        missing.append(iid)
                    else:
                        items[iid] = data
                    if done % 2000 == 0:
                        log(f"  items {done:,}/{len(todo):,} ({api.calls:,} API calls)")
            from_fb = sum(1 for d in items.values() if d["meta"].get("source") != "forever")
            log(f"items fetched: {len(items):,} ({len(items) - from_fb:,} from Forever, {from_fb:,} from Classic Era "
                f"because Forever's list lacks them), in no Blizzard data: {len(missing):,}")

            known_recipes = {x for (x,) in conn.execute("SELECT recipe_id FROM game.recipe")}
            known_items = {x for (x,) in conn.execute(
                "SELECT item_id FROM game.item WHERE NOT coalesce((meta->>'missing')::boolean, false)")}
            new_recipes = [r for r in recipes if r["id"] not in known_recipes]
            # What a patch changed in existing recipes: materials, or the amount made.
            old_mats = defaultdict(dict)
            for rid, iid, q in conn.execute("SELECT recipe_id, item_id, qty FROM game.recipe_reagent"):
                old_mats[rid][iid] = q
            old_yield = {rid: (lo, hi) for rid, lo, hi in conn.execute(
                "SELECT recipe_id, yield_min, yield_max FROM game.recipe")}
            changed_recipes = [r for r in recipes if r["id"] in known_recipes and
                               (old_mats.get(r["id"], {}) != r["reagents"] or
                                old_yield.get(r["id"]) != (r["lo"], r["hi"]))]
            new_items = [(i, d["name"]) for i, d in items.items() if i not in known_items]

            with conn.transaction():
                for pid, name in profs:
                    conn.execute("INSERT INTO game.profession (profession_id, name) VALUES (%s, %s) "
                                 "ON CONFLICT (profession_id) DO UPDATE SET name = EXCLUDED.name", (pid, name))
                with conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO game.item (item_id, name, quality, item_level, class_id, subclass, "
                        "vendor_sell_c, in_forever, icon, meta, updated_at) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, true, %s, %s, now()) "
                        "ON CONFLICT (item_id) DO UPDATE SET name = EXCLUDED.name, quality = EXCLUDED.quality, "
                        "item_level = EXCLUDED.item_level, class_id = EXCLUDED.class_id, subclass = EXCLUDED.subclass, "
                        "vendor_sell_c = EXCLUDED.vendor_sell_c, in_forever = true, icon = EXCLUDED.icon, "
                        "meta = EXCLUDED.meta, updated_at = now()",
                        [(i, d["name"], d["quality"], d["level"], d["class_id"], d["subclass"], d["sell"],
                          d["icon"], Jsonb(d["meta"])) for i, d in items.items()])
                    # Recipes can point at items Forever's item endpoint does not return.
                    # Keep them as clearly marked placeholders so nothing is silently dropped.
                    cur.executemany(
                        "INSERT INTO game.item (item_id, name, in_forever, meta) "
                        "VALUES (%s, %s, true, '{\"missing\": true}') ON CONFLICT (item_id) DO NOTHING",
                        [(i, f"(unknown item {i})") for i in missing])
                    cur.executemany(
                        "INSERT INTO game.recipe (recipe_id, profession_id, name, category, output_item_id, "
                        "yield_min, yield_max, learned_from, in_forever) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, 'unknown', true) "
                        "ON CONFLICT (recipe_id) DO UPDATE SET profession_id = EXCLUDED.profession_id, "
                        "name = EXCLUDED.name, category = EXCLUDED.category, output_item_id = EXCLUDED.output_item_id, "
                        "in_forever = true",
                        [(r["id"], r["prof"], r["name"], r["cat"], r["out"], r["lo"], r["hi"]) for r in recipes])
                    # New recipes: materials as Blizzard lists them. Known recipes go through
                    # recipechange, which logs each change and keeps materials players have
                    # already seen live in game when Blizzard's data is still behind.
                    cur.executemany(
                        "INSERT INTO game.recipe_reagent (recipe_id, item_id, qty) VALUES (%s, %s, %s)",
                        [(r["id"], iid, q) for r in new_recipes for iid, q in r["reagents"].items() if q and q > 0])
                applied = recipechange.sync_from_api(conn, [r for r in recipes if r["id"] in known_recipes])
                changed_recipes = [c[0] for c in applied]
                hidden = mark_forever_recipes(conn)
                conn.execute("UPDATE ops.job_run SET ended_at = now(), status = 'ok', rows = %s WHERE run_id = %s",
                             (len(items) + len(recipes), run_id))
            log(f"recipes hidden (an item is neither in Forever's data nor ever seen on a Forever AH): {hidden:,}")
            # What a patch added. New recipes join profit lists at once (prices are all
            # they need); leveling routes use them only after the next skill-colour
            # import (wago.tools client tables) and pattern-source import (wiki).
            pname = dict(profs)
            log(f"new recipes this run: {len(new_recipes):,}")
            for r in new_recipes[:50]:
                log(f"  + recipe {r['id']}: {r['name']} ({pname.get(r['prof'], r['prof'])})")
            log(f"changed recipes this run: {len(changed_recipes):,}")
            names = {i: d["name"] for i, d in items.items()}
            names.update({i: n for i, n in conn.execute(
                "SELECT item_id, name FROM game.item WHERE item_id = ANY(%s)",
                ([i for r in changed_recipes for i in list(r["reagents"]) + list(old_mats.get(r["id"], {}))],))})
            fmt = lambda m: ", ".join(f"{q} {names.get(i, i)}" for i, q in sorted(m.items()))
            for r in changed_recipes[:80]:
                was = old_mats.get(r["id"], {})
                msg = f"  ~ recipe {r['id']}: {r['name']}: {fmt(was)} -> {fmt(r['reagents'])}" if was != r["reagents"] \
                    else f"  ~ recipe {r['id']}: {r['name']}: makes {old_yield[r['id']]} -> {(r['lo'], r['hi'])}"
                log(msg)
            log(f"new items this run: {len(new_items):,}")
            for i, n in sorted(new_items)[:50]:
                log(f"  + item {i}: {n}")
            if new_recipes:
                log("NOTE new recipes need skill colours: re-run import_skill_curves.py with the new client "
                    "tables, then import_recipe_sources.py, before they appear in leveling routes")
            log(f"done in {time.monotonic() - t0:.0f}s, {api.calls:,} API calls")
            return 0
        except Exception as e:
            conn.rollback()
            conn.execute("UPDATE ops.job_run SET ended_at = now(), status = 'failed', error = %s WHERE run_id = %s",
                         (str(e)[:500], run_id))
            conn.commit()
            log(f"ERROR {e}")
            return 1


if __name__ == "__main__":
    sys.exit(main())
