#!/usr/bin/env python3
"""Loads bare-metal recipes, enchants, and vendor prices from data/*.json into foreverticker.db."""
import json
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "foreverticker.db")
DATA_DIR = os.path.join(BASE_DIR, "data")


def main():
    with open(os.path.join(DATA_DIR, "recipes.json"), encoding="utf-8") as f:
        recipes = json.load(f)
    with open(os.path.join(DATA_DIR, "enchants.json"), encoding="utf-8") as f:
        enchants = json.load(f)
    with open(os.path.join(DATA_DIR, "vendor_prices.json"), encoding="utf-8") as f:
        vendors = json.load(f)

    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000")

    name_to_id = {
        r[0].strip().lower(): r[1]
        for r in conn.execute("SELECT name, item_id FROM items").fetchall()
    }

    with conn:
        conn.execute("DELETE FROM vendor_prices")
        conn.executemany(
            "INSERT INTO vendor_prices (name, price_copper) VALUES (?, ?)",
            [(v["name"], int(v["price_copper"])) for v in vendors],
        )

        conn.execute("DELETE FROM recipes")
        for r in recipes:
            regs = r["reagents"]
            for reg in regs:
                if not reg.get("item_id"):
                    reg["item_id"] = name_to_id.get(reg["name"].strip().lower())
            iid = r.get("item_id") or name_to_id.get(r["name"].strip().lower())
            conn.execute(
                """INSERT INTO recipes
                   (name, profession, category, skill, item_id, yield_qty, reagents_json, role_note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    r["name"], r["profession"], r.get("category"),
                    r.get("skill"), iid, int(r.get("yield_qty") or 1),
                    json.dumps(regs), r.get("role_note", ""),
                ),
            )

        conn.execute("DELETE FROM enchants")
        for e in enchants:
            regs = e["reagents"]
            for reg in regs:
                if not reg.get("item_id"):
                    reg["item_id"] = name_to_id.get(reg["name"].strip().lower())
            conn.execute(
                """INSERT INTO enchants (name, slot, skill, reagents_json, note)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    e["name"], e["slot"], e.get("skill"),
                    json.dumps(regs), e.get("note", ""),
                ),
            )

    conn.close()
    print(f"Loaded into SQLite: {len(recipes)} recipes, {len(enchants)} enchants, {len(vendors)} vendor prices")


if __name__ == "__main__":
    main()
