#!/usr/bin/env python3
import argparse
import json
import sqlite3
import sys

sys.path.insert(0, "/root/foreverticker")
import api


def format_copper(copper):
    if copper is None:
        return "n/a"
    val = int(round(float(copper)))
    sign = "-" if val < 0 else ""
    v = abs(val)
    g, rem = divmod(v, 10000)
    s, c = divmod(rem, 100)
    return f"{sign}{g}g {s:02d}s {c:02d}c ({val}c)"


def main():
    parser = argparse.ArgumentParser(description="Inspect a recipe's reagents, yield, and evaluated craft cost.")
    parser.add_argument("query", help="Recipe name (substring) or numeric output item_id")
    parser.add_argument("--house", type=int, default=113, help="Auction house ID (default: 113)")
    args = parser.parse_args()

    conn = api.get_db()
    conn.row_factory = sqlite3.Row

    if args.query.isdigit():
        rows = conn.execute(
            "SELECT * FROM recipes WHERE item_id = ? ORDER BY name",
            (int(args.query),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM recipes WHERE lower(name) LIKE ? ORDER BY name",
            (f"%{args.query.strip().lower()}%",),
        ).fetchall()

    if not rows:
        print(f"No recipes matched '{args.query}'.")
        conn.close()
        return

    prices = api.latest_price_map(conn, args.house)
    vendors = {
        r["name"].strip().lower(): r["price_copper"]
        for r in conn.execute("SELECT name, price_copper FROM vendor_prices")
    }
    name_to_id = {
        r["name"].strip().lower(): int(r["item_id"])
        for r in conn.execute("SELECT item_id, name FROM items")
        if r["name"]
    }

    for rec in rows:
        d = dict(rec)
        print("=" * 72)
        print(f"Recipe:     {d.get('name')}  (item_id={d.get('item_id')})")
        print(f"Profession: {d.get('profession')} | Category: {d.get('category')} | Skill: {d.get('skill')}")
        print(f"Yield Qty:  {d.get('yield_qty')}")
        if d.get("role_note"):
            print(f"Role Note:  {d.get('role_note')}")

        raw_regs = d.get("reagents_json") or "[]"
        print("\nRaw reagents_json:")
        print(raw_regs)

        try:
            parsed_regs = json.loads(raw_regs)
            print("\nParsed reagents:")
            for reg in parsed_regs:
                print(
                    f"  - {reg.get('qty')}x {reg.get('name')} "
                    f"(item_id={reg.get('item_id')})"
                )
        except Exception as exc:
            print(f"\nFailed to parse reagents_json: {exc}")

        print(f"\nEvaluated craft breakdown (house={args.house}):")
        try:
            ev = api.eval_recipe(rec, prices, vendors, name_to_id)
            if isinstance(ev, dict):
                for k in ("status", "craft_cost_c", "sell_price_c", "net_profit_c", "roi_pct"):
                    if k in ev:
                        val = ev[k]
                        if k.endswith("_c"):
                            print(f"  {k}: {format_copper(val)}")
                        else:
                            print(f"  {k}: {val}")
                breakdown = ev.get("breakdown")
                if breakdown:
                    print("  Breakdown lines:")
                    for line in breakdown:
                        print(f"    * {line}")
                extra = {
                    k: v for k, v in ev.items()
                    if k not in {"status", "craft_cost_c", "sell_price_c", "net_profit_c", "roi_pct", "breakdown"}
                }
                if extra:
                    print(f"  Other eval fields: {extra}")
            else:
                print(" ", ev)
        except Exception as exc:
            print(f"  eval_recipe error: {repr(exc)}")

    conn.close()


if __name__ == "__main__":
    main()
