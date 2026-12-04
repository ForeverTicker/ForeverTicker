"""WoW Forever scoping helpers.

Blizzard's static-forever profession tree still includes "SEASON OF DISCOVERY" tier recipes and some
recipes whose outputs/reagents 404 in the Forever item namespace. None of those exist in WoW Forever,
so every recipe surface (Leveling Guide, Crafting Profits, item screen, addon feed) hides them.
items.meta_json.src == "forever_404" is written by api.fetch_bnet_item_meta / backfill_item_meta.py.
"""
import sqlite3

SOD_CATEGORY = "SEASON OF DISCOVERY"

_SQL = ("SELECT item_id FROM items WHERE CASE WHEN json_valid(meta_json) "
        "THEN json_extract(meta_json, '$.src') END = 'forever_404'")


def is_sod_category(category) -> bool:
    return (category or "").strip().upper() == SOD_CATEGORY


def is_sod_recipe(rec) -> bool:
    """True if a `recipes` or `master_recipes` row belongs to Blizzard's Season of Discovery tier."""
    try:
        cat = rec["category"]
    except (KeyError, IndexError, TypeError):
        cat = rec.get("category") if isinstance(rec, dict) else None
    return is_sod_category(cat)


def not_in_forever_ids(conn: sqlite3.Connection) -> set:
    """Item IDs Blizzard confirmed do not exist in WoW Forever."""
    try:
        return {int(r[0]) for r in conn.execute(_SQL)}
    except sqlite3.Error:
        return set()


def recipe_output_id(rec) -> int:
    """Output item ID of a `recipes` or `master_recipes` row (sqlite3.Row or dict)."""
    keys = rec.keys() if hasattr(rec, "keys") else []
    for k in ("output_item_id", "item_id"):
        if k in keys:
            try:
                return int(rec[k] or 0)
            except (TypeError, ValueError):
                return 0
    return 0


def forever_recipe_filter(conn: sqlite3.Connection):
    """Returns ok(rec) -> False if the recipe is Season of Discovery or uses/makes a non-Forever item."""
    import json
    gone = not_in_forever_ids(conn)
    name_to_id = {}
    try:
        name_to_id = {(r[1] or "").strip().lower(): int(r[0]) for r in conn.execute("SELECT item_id, name FROM items")}
    except sqlite3.Error:
        pass

    def ok(rec) -> bool:
        if is_sod_recipe(rec):
            return False
        if not gone:
            return True
        if recipe_output_id(rec) in gone:
            return False
        try:
            regs = json.loads(rec["reagents_json"] or "[]")
        except (ValueError, TypeError, KeyError, IndexError):
            return True
        for g in regs if isinstance(regs, list) else []:
            if not isinstance(g, dict):
                continue
            rid = g.get("item_id") or name_to_id.get((g.get("name") or "").strip().lower())
            try:
                if rid and int(rid) in gone:
                    return False
            except (TypeError, ValueError):
                pass
        return True

    ok.gone = gone
    return ok
