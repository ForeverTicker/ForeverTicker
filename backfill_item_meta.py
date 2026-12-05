"""Backfill Blizzard WoW Forever item meta (static-forever namespace only) (iLvl, quality, class, inventory slot) into items.meta_json.

Targets every crafted output in master_recipes (Smart-mode DE recovery) and recipes (Crafting Profits)
plus the enchanting materials; forever_404 outputs are hidden from all recipe pages (forever_data.py). Skips rows that already have Blizzard-sourced meta. Safe to re-run.

    venv/bin/python backfill_item_meta.py [--all] [--sell-price]

--sell-price also refetches Forever meta that predates the stored vendor sell price.
"""
import json
import sys
import time

import api
import disenchant


def main() -> None:
    conn = api.get_db()
    ids = {r[0] for r in conn.execute("SELECT DISTINCT output_item_id FROM master_recipes WHERE output_item_id > 0")}
    ids.update(r[0] for r in conn.execute("SELECT DISTINCT item_id FROM recipes WHERE item_id > 0"))  # Crafting Profits sheet
    # Reagents too: a recipe needing an item that doesn't exist in Forever can't be crafted there
    name_to_id = {(r[1] or "").strip().lower(): r[0] for r in conn.execute("SELECT item_id, name FROM items")}
    for (rj,) in conn.execute("SELECT reagents_json FROM recipes UNION ALL SELECT reagents_json FROM master_recipes"):
        try:
            for g in json.loads(rj or "[]"):
                rid = g.get("item_id") or name_to_id.get((g.get("name") or "").strip().lower())
                if rid:
                    ids.add(int(rid))
        except (ValueError, TypeError, AttributeError):
            pass
    ids.update(disenchant.ALL_MAT_IDS)
    if "--all" in sys.argv:
        ids.update(r[0] for r in conn.execute("SELECT item_id FROM items"))

    todo = []
    for iid in sorted(ids):
        row = conn.execute("SELECT meta_json FROM items WHERE item_id = ?", (iid,)).fetchone()
        if not row:
            continue
        try:
            meta = json.loads(row["meta_json"] or "{}") or {}
        except Exception:
            meta = {}
        if meta.get("src") not in ("bnet_forever", "forever_404"):  # Classic-sourced or missing -> refetch from Forever
            todo.append(iid)
        elif "--sell-price" in sys.argv and meta.get("src") == "bnet_forever" and "sell_price" not in meta:
            todo.append(iid)  # fetched before vendor sell price was stored (AH deposit basis)

    print(f"{len(todo)} items need Forever meta ({len(ids)} targeted)")
    ok = missing = failed = 0
    for n, iid in enumerate(todo, 1):
        meta = api.fetch_bnet_item_meta(iid)
        if meta is None:
            failed += 1
        else:
            conn.execute("UPDATE items SET meta_json = ? WHERE item_id = ?", (json.dumps(meta), iid))
            conn.commit()  # one short transaction per row so the live API is never blocked on the write lock
            if meta.get("src") == "bnet_forever":
                ok += 1
            else:
                missing += 1
        if n % 100 == 0:
            print(f"  {n}/{len(todo)}  ok={ok} not_in_forever={missing} failed={failed}")
        time.sleep(0.03)  # stay well under Blizzard's 100 req/s limit
    conn.commit()
    conn.close()
    print(f"done: ok={ok} not_in_forever={missing} failed={failed} (failed rows are retried on next run)")


if __name__ == "__main__":
    main()
