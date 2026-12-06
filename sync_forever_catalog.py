#!/usr/bin/env python3
"""Blizzard-only WoW Forever catalog sync (items, recipes, vendor prices, enchant reagents).

Single source of truth for game data: the Blizzard Game Data API, static-forever-{region} namespace.
Runs daily from foreverticker-catalog.timer. Safe to re-run at any time:

  * Never deletes and re-inserts in bulk. Rows are upserted in short transactions so the live API
    never waits on the SQLite write lock.
  * Aborts a phase (writing nothing) if Blizzard returns partial data: any failed request,
    or far fewer items/recipes than are already stored.
  * Never touches recipe skill levels (learn/yellow/green/gray). Blizzard doesn't publish them,
    so they stay as maintained data.

Blizzard has no data for: recipe skill levels, which items a vendor actually sells (every item has
a purchase_price), and disenchant odds. Those stay as maintained data (master_recipes skill columns,
the vendor_prices name list seeded from vendor_staples.py, disenchant.py prior + crowd results).
Vendor *prices* come from Blizzard.

    venv/bin/python sync_forever_catalog.py [--dry-run] [--skip-items] [--skip-recipes]
"""
import json
import os
import subprocess
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import api  # noqa: E402  (token, DB connection, single-item fetch)
from forever_data import is_sod_category, SOD_CATEGORY  # noqa: E402
from vendor_staples import UNLIMITED_VENDOR_STAPLES  # noqa: E402

REGION = os.environ.get("BNET_REGION", "us")
NS = f"static-forever-{REGION}"
BASE = f"https://{REGION}.api.blizzard.com/data/wow"
CRAFTING_PROFS = {"Alchemy", "Blacksmithing", "Cooking", "Enchanting", "Engineering",
                  "First Aid", "Leatherworking", "Tailoring"}
MIN_KEEP_RATIO = 0.95      # abort if Blizzard returns < 95% of what we already have
BATCH = 200                # rows per write transaction
DRY = "--dry-run" in sys.argv


class Partial(Exception):
    """Blizzard returned incomplete data. Abort the phase without writing."""


_session = requests.Session()
_token = {"v": None}


def get(path: str, **params):
    for attempt in range(5):
        if not _token["v"]:
            _token["v"] = api.get_bnet_token()
            if not _token["v"]:
                raise Partial("no Blizzard token")
        try:
            r = _session.get(BASE + path, timeout=30,
                             headers={"Authorization": f"Bearer {_token['v']}"},
                             params={"namespace": NS, "locale": "en_US", **params})
        except requests.RequestException:
            time.sleep(1 + attempt)
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code == 401:
            _token["v"] = None
        elif r.status_code == 404:
            return None
        time.sleep(1 + attempt * 2)  # 429 / 5xx
    raise Partial(f"request kept failing: {path} {params}")


def en(v):
    """Search results carry localized dicts; plain endpoints carry en_US strings."""
    if isinstance(v, dict):
        return v.get("en_US") or next(iter(v.values()), "")
    return v or ""


def meta_from(d: dict) -> dict:
    """Same shape as api.fetch_bnet_item_meta (consumed by disenchant.classify, leveling, the UI)."""
    q, ic, isc, it = (d.get("quality") or {}), (d.get("item_class") or {}), (d.get("item_subclass") or {}), (d.get("inventory_type") or {})
    return {
        "quality": en(q.get("name")) or "Common",
        "quality_type": q.get("type") or "",
        "item_class": en(ic.get("name")),
        "subclass": en(isc.get("name")),
        "class_id": ic.get("id"),
        "subclass_id": isc.get("id"),
        "inventory_type": it.get("type") or "",
        "ilvl": int(d.get("level") or 0),
        "required_level": int(d.get("required_level") or 0),
        "purchase_price": int(d.get("purchase_price") or 0),
        "purchase_quantity": int(d.get("purchase_quantity") or 1),
        "sell_price": int(d.get("sell_price") or 0),
        "src": "bnet_forever",
    }


# ---------------------------------------------------------------- items
def fetch_all_items() -> dict:
    """Every item in the Forever namespace. Search caps at 1000 results per query, so walk ID windows."""
    out, lo = {}, 0
    while True:
        page = get("/search/item", orderby="id", _pageSize=1000, id=f"({lo},]")
        res = (page or {}).get("results") or []
        for r in res:
            d = r.get("data") or {}
            if d.get("id"):
                out[int(d["id"])] = d
        if len(res) < 1000:
            return out
        lo = int(res[-1]["data"]["id"])


def sync_items(conn) -> dict:
    items = fetch_all_items()
    have = conn.execute("SELECT COUNT(*) FROM items WHERE json_extract(meta_json,'$.src')='bnet_forever'").fetchone()[0]
    print(f"[items] Blizzard Forever catalog: {len(items):,} items (stored as Forever: {have:,})")
    if len(items) < 10000 or len(items) < have * MIN_KEEP_RATIO:
        raise Partial(f"catalog looks partial ({len(items)} items vs {have} stored)")

    rows = [(iid, en(d.get("name")).strip(), meta_from(d)) for iid, d in sorted(items.items())]
    rows = [r for r in rows if r[1]]
    changed = 0
    for i in range(0, len(rows), BATCH):
        chunk = rows[i:i + BATCH]
        if DRY:
            continue
        with conn:  # one short transaction per batch
            for iid, name, meta in chunk:
                cur = conn.execute(
                    """INSERT INTO items (item_id, name, subclass, meta_json) VALUES (?, ?, ?, ?)
                       ON CONFLICT(item_id) DO UPDATE SET name=excluded.name, subclass=excluded.subclass,
                           meta_json=excluded.meta_json
                       WHERE items.name IS NOT excluded.name OR items.meta_json IS NOT excluded.meta_json
                          OR items.subclass IS NOT excluded.subclass""",
                    (iid, name, meta["subclass"], json.dumps(meta)))
                changed += cur.rowcount

    # Stored items the Forever catalog doesn't list: confirm one by one (a 404 marks them forever_404).
    # Search can lag the item endpoint, so an item already confirmed as bnet_forever is never downgraded.
    unknown = [r[0] for r in conn.execute(
        "SELECT item_id FROM items WHERE coalesce(CASE WHEN json_valid(meta_json) THEN json_extract(meta_json,'$.src') END,'') "
        "NOT IN ('bnet_forever','forever_404')") if r[0] not in items]
    confirmed_404 = 0
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as ex:  # ~8 in flight: well under Blizzard's 100 req/s
        for i in range(0, len(unknown), BATCH):
            chunk = unknown[i:i + BATCH]
            metas = [(iid, m) for iid, m in zip(chunk, ex.map(api.fetch_bnet_item_meta, chunk)) if m is not None]
            confirmed_404 += sum(1 for _, m in metas if m.get("src") == "forever_404")
            if metas and not DRY:
                with conn:  # one short write transaction per batch
                    conn.executemany("UPDATE items SET meta_json=? WHERE item_id=?",
                                     [(json.dumps(m), iid) for iid, m in metas])
    print(f"[items] upserted/changed {changed:,}; checked {len(unknown):,} stored items not in the catalog "
          f"({confirmed_404:,} confirmed not in Forever)")
    return items


# ---------------------------------------------------------------- recipes
def fetch_all_recipes():
    idx = get("/profession/index") or {}
    profs = [p for p in idx.get("professions", []) if p.get("name") in CRAFTING_PROFS]
    if len(profs) != len(CRAFTING_PROFS):
        raise Partial(f"profession index incomplete: {[p.get('name') for p in profs]}")
    tasks = {}
    for p in profs:
        pd = get(f"/profession/{p['id']}") or {}
        for tier in pd.get("skill_tiers", []):
            td = get(f"/profession/{p['id']}/skill-tier/{tier['id']}") or {}
            for cat in td.get("categories", []):
                for rec in cat.get("recipes", []):
                    tasks[rec["id"]] = (p["name"], cat.get("name") or "Craft")
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as ex:
        details = dict(zip(tasks, ex.map(lambda rid: get(f"/recipe/{rid}"), tasks)))
    missing = [rid for rid, d in details.items() if not d]
    if missing:
        raise Partial(f"{len(missing)} recipe details missing, e.g. {missing[:5]}")
    return tasks, details


def sync_recipes(conn):
    tasks, details = fetch_all_recipes()
    have = conn.execute("SELECT COUNT(*) FROM master_recipes").fetchone()[0]
    print(f"[recipes] Blizzard Forever recipes: {len(details):,} (stored: {have:,})")
    if len(details) < have * MIN_KEEP_RATIO:
        raise Partial(f"recipe list looks partial ({len(details)} vs {have} stored)")

    rows = []
    for rid, d in details.items():
        prof, cat = tasks[rid]
        name = (d.get("name") or "").strip()
        if not name:
            continue
        crafted = d.get("crafted_item") or d.get("alliance_crafted_item") or d.get("horde_crafted_item")
        out_id = int(crafted["id"]) if crafted and crafted.get("id") else None
        q = d.get("crafted_quantity")
        yq = int((q.get("value") or q.get("minimum") or 1) if isinstance(q, dict) else (q or 1))
        yq = 1 if (out_id is None or name.startswith("Enchant ")) else max(1, yq)
        regs = []
        for g in d.get("reagents", []):
            ri = g.get("reagent") or {}
            if ri.get("name"):
                regs.append({"qty": int(g.get("quantity") or 1), "name": ri["name"].strip(),
                             "item_id": int(ri["id"]) if ri.get("id") else None})
        rows.append((rid, name, prof, cat, out_id, yq, regs, (crafted or {}).get("name") or name))
    if DRY:
        print(f"[recipes] dry run: would upsert {len(rows):,}")
        return

    with conn:  # one transaction (a few ms per thousand rows), so pages never see a half-updated recipe set
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS _live_recipes (recipe_id INTEGER PRIMARY KEY)")
        conn.execute("DELETE FROM _live_recipes")
        for rid, name, prof, cat, out_id, yq, regs, out_name in rows:
            conn.execute("INSERT INTO _live_recipes VALUES (?)", (rid,))
            conn.execute(
                """INSERT INTO master_recipes (recipe_id, name, profession, category, output_item_id, yield_qty,
                       source_type, patch_tag, reagents_json)
                   VALUES (?, ?, ?, ?, ?, ?, 'blizz_api', ?, ?)
                   ON CONFLICT(recipe_id) DO UPDATE SET name=excluded.name, profession=excluded.profession,
                       category=excluded.category, output_item_id=excluded.output_item_id, yield_qty=excluded.yield_qty,
                       source_type='blizz_api', patch_tag=excluded.patch_tag, reagents_json=excluded.reagents_json""",
                (rid, name, prof, cat, out_id, yq, NS, json.dumps(regs)))
            conn.execute("DELETE FROM recipe_reagents WHERE recipe_id=?", (rid,))
            for g in regs:
                conn.execute("INSERT OR REPLACE INTO recipe_reagents (recipe_id, reagent_name, reagent_item_id, qty) "
                             "VALUES (?, ?, ?, ?)", (rid, g["name"], g["item_id"], g["qty"]))
        gone = conn.execute("SELECT COUNT(*) FROM master_recipes WHERE recipe_id NOT IN (SELECT recipe_id FROM _live_recipes)").fetchone()[0]
        conn.execute("DELETE FROM recipe_reagents WHERE recipe_id NOT IN (SELECT recipe_id FROM _live_recipes)")
        conn.execute("DELETE FROM master_recipes WHERE recipe_id NOT IN (SELECT recipe_id FROM _live_recipes)")
        kept, stale_cnt = rebuild_recipes_from_master(conn, commit=False)
    print(f"[recipes] upserted {len(rows):,}; derived {kept:,} Forever sheet rows; removed {gone} master and {stale_cnt} sheet rows")


def rebuild_recipes_from_master(conn, *, commit: bool = True) -> tuple[int, int]:
    """Derive `recipes` (Crafting Profits / addon craft costs) from `master_recipes`.

    Skips Blizzard's Season of Discovery tier so SoD duplicates never overwrite Classic recipes,
    and writes NULL for `skill` when `master_recipes` only has the default 1/1 placeholder bracket.
    """
    mrows = conn.execute(
        """SELECT recipe_id, name, profession, category, learn_skill, gray_skill,
                  output_item_id, yield_qty, reagents_json
           FROM master_recipes
           WHERE UPPER(COALESCE(category, '')) != ?""",
        (SOD_CATEGORY,),
    ).fetchall()

    def _run():
        conn.execute(
            """UPDATE master_recipes
               SET learn_skill = 1, yellow_skill = 1, green_skill = 1, gray_skill = 1
               WHERE UPPER(COALESCE(category, '')) = ? AND (learn_skill != 1 OR gray_skill != 1)""",
            (SOD_CATEGORY,),
        )
        seen = set()
        ordered = sorted(
            mrows,
            key=lambda r: (r[6] is None, int(r[5] or 0) <= 1, int(r[0])),
        )
        for rid, name, prof, cat, learn_sk, gray_sk, out_id, yq, regs_json in ordered:
            if is_sod_category(cat):
                continue
            key = (name, prof)
            if key in seen:
                continue
            seen.add(key)
            known_skill = int(learn_sk) if int(gray_sk or 0) > 1 else None
            conn.execute(
                """INSERT INTO recipes (name, profession, category, skill, item_id, yield_qty, reagents_json, role_note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(name, profession) DO UPDATE SET category=excluded.category, skill=excluded.skill,
                       item_id=excluded.item_id, yield_qty=excluded.yield_qty,
                       reagents_json=excluded.reagents_json, role_note=excluded.role_note""",
                (name, prof, cat, known_skill, out_id, max(1, int(yq or 1)), regs_json, f"{prof} • {cat}"),
            )
        stale = [(n, p) for n, p in conn.execute("SELECT name, profession FROM recipes") if (n, p) not in seen]
        if stale:
            conn.executemany("DELETE FROM recipes WHERE name=? AND profession=?", stale)
        return len(seen), len(stale)

    if commit:
        with conn:
            return _run()
    return _run()


# ---------------------------------------------------------------- vendor prices + enchant reagents
def sync_vendor_prices(conn, items: dict):
    """Which items vendors sell is maintained (Blizzard can't say); the price is Blizzard's purchase_price.

    Also adds any unlimited-stock staple (vendor_staples.py) that isn't on the
    list yet, so thread and dye never get priced off the auction house just
    because nobody typed the name into the table.
    """
    def unit_price(d) -> int:
        return max(1, round(int(d["purchase_price"]) / max(1, int(d.get("purchase_quantity") or 1))))

    by_name = {}
    for iid, d in (items or {}).items():
        n = en(d.get("name")).strip().lower()
        if n and int(d.get("purchase_price") or 0) > 0:
            by_name.setdefault(n, []).append(d)

    changes, unmatched = [], []
    known = set()
    for name, old in conn.execute("SELECT name, price_copper FROM vendor_prices").fetchall():
        known.add(name.strip().lower())
        cands = by_name.get(name.strip().lower())
        if not cands:
            unmatched.append(name)
            continue
        unit = unit_price(min(cands, key=lambda x: x["id"]))
        if unit != old:
            changes.append((unit, name, old))

    additions, missing_staples = [], []
    for staple in sorted(UNLIMITED_VENDOR_STAPLES):
        if staple in known:
            continue
        cands = by_name.get(staple)
        if not cands:
            missing_staples.append(staple)   # not in the Forever catalog, or Blizzard lists no purchase_price
            continue
        d = min(cands, key=lambda x: x["id"])
        additions.append((en(d.get("name")).strip(), unit_price(d)))

    print(f"[vendor] {len(changes)} prices corrected from Blizzard purchase_price; unmatched: {unmatched or 'none'}")
    for unit, name, old in changes:
        print(f"    {name}: {old}c -> {unit}c")
    print(f"[vendor] {len(additions)} unlimited staples added; "
          f"no Blizzard purchase_price for: {missing_staples or 'none'}")
    for name, unit in additions:
        print(f"    + {name}: {unit}c")

    if DRY:
        return
    with conn:
        if changes:
            conn.executemany("UPDATE vendor_prices SET price_copper=? WHERE name=?", [(u, n) for u, n, _ in changes])
        if additions:
            conn.executemany("INSERT INTO vendor_prices (name, price_copper) VALUES (?, ?)", additions)


def sync_enchant_list(conn, min_expected: int = 20):
    """Enchant Costs page = every WoW Forever Enchanting recipe that enchants gear ("Enchant <Slot> - ...").

    Built from Blizzard's Forever recipes (not a curated Classic list), so Forever's new enchants appear
    automatically and enchants that don't exist in Forever disappear. Existing notes are kept.
    """
    import re
    forever = {}
    for name, skill, rj in conn.execute(
        "SELECT name, learn_skill, reagents_json FROM master_recipes "
        "WHERE profession = 'Enchanting' AND name LIKE 'Enchant %' "
        "AND COALESCE(output_item_id, 0) = 0 AND UPPER(COALESCE(category, '')) != ? ORDER BY recipe_id",
        (SOD_CATEGORY,),
    ):
        m = re.match(r"^Enchant (.+?) - ", name or "")
        if m and rj and rj != "[]":
            forever.setdefault(name, (m.group(1), int(skill or 0), rj))
    have = {r[0] for r in conn.execute("SELECT name FROM enchants")}
    add = [n for n in forever if n not in have]
    gone = [n for n in have if n not in forever]
    print(f"[enchant-list] {len(forever)} Forever enchants: {len(add)} new, {len(gone)} not in Forever (removed)")
    if len(forever) < min_expected:
        raise Partial(f"only {len(forever)} Forever enchant recipes found; not rebuilding the list")
    if DRY:
        return
    with conn:
        for name, (slot, skill, rj) in forever.items():
            cur = conn.execute("UPDATE enchants SET slot = ?, skill = ?, reagents_json = ? WHERE name = ?",
                               (slot, skill, rj, name))
            if cur.rowcount == 0:
                conn.execute("INSERT INTO enchants (name, slot, skill, reagents_json, note) VALUES (?, ?, ?, ?, '')",
                             (name, slot, skill, rj))
        conn.executemany("DELETE FROM enchants WHERE name = ?", [(n,) for n in gone])


def main():
    t0 = time.time()
    conn = api.get_db()
    conn.execute("PRAGMA busy_timeout=30000")
    if "--rebuild-local" in sys.argv:
        kept, stale = rebuild_recipes_from_master(conn, commit=not DRY)
        print(f"[rebuild-local] derived {kept:,} Forever recipes (removed {stale} stale/SoD rows){' [DRY]' if DRY else ''}")
        sync_enchant_list(conn)
        conn.close()
        return
    items, failed = None, []
    for phase, fn in (("items", lambda: sync_items(conn)),
                      ("recipes", lambda: sync_recipes(conn)),
                      ("vendor", lambda: sync_vendor_prices(conn, items)),
                      ("enchants", lambda: sync_enchant_list(conn))):
        if f"--skip-{phase}" in sys.argv or (phase == "vendor" and items is None):
            continue
        try:
            res = fn()
            if phase == "items":
                items = res
        except Partial as e:
            failed.append(phase)
            print(f"[{phase}] ABORTED, nothing written: {e}")
    conn.close()
    if not DRY and "--skip-items" not in sys.argv:
        # icons for newly added items (seed_icons only touches NULL / non-Forever icon rows)
        subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed_icons.py")], check=False)
    print(f"done in {time.time() - t0:.0f}s" + (f"; FAILED phases: {failed}" if failed else ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
