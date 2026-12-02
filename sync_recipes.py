#!/usr/bin/env python3
"""Syncs all 288 recipes and vendor prices from the Master Google Sheet into SQLite."""
import csv, io, json, os, re, sqlite3, sys
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "foreverticker.db")
ENV_PATH = os.path.join(BASE_DIR, ".env")

PROF_TABS = [
    "Alchemy", "Tailoring", "Leatherworking", "Blacksmithing",
    "Engineering", "Enchanting", "Cooking", "First_Aid",
]

# Multi-yield recipes where crafting cost is divided by yield
YIELD_OVERRIDES = {
    "Powerful Anti-Venom": 3, "Potent Anti-Venom": 3, "Strong Anti-Venom": 3,
    "Powerful Poultice": 3, "Superior Poultice": 3, "Clever Poultice": 3,
    "Aquadynamic Fish Attractor": 3, "Iron Grenade": 2, "Big Iron Bomb": 2,
}


def load_env(path):
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def fetch_tab_csv(sheet_id: str, tab_name: str) -> list[list[str]]:
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={tab_name}"
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    return list(csv.reader(io.StringIO(r.text)))


def parse_reagents(text: str) -> list[dict]:
    regs = []
    for part in str(text or "").split(","):
        part = part.strip()
        m = re.match(r"^(\d+)\s*x\s+(.+)$", part, re.IGNORECASE)
        if m:
            regs.append({"qty": int(m.group(1)), "name": m.group(2).strip()})
    return regs


def main():
    load_env(ENV_PATH)
    sheet_id = os.environ.get("MASTER_SHEET_ID", "").strip()
    if not sheet_id or "PASTE_YOUR" in sheet_id:
        sys.exit("Set MASTER_SHEET_ID in ~/foreverticker/.env first.")

    conn = sqlite3.connect(DB_PATH)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS vendor_prices (
            name           TEXT PRIMARY KEY COLLATE NOCASE,
            price_copper   INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS recipes (
            name           TEXT NOT NULL,
            profession     TEXT NOT NULL,
            category       TEXT,
            skill          INTEGER,
            item_id        INTEGER,
            yield_qty      INTEGER DEFAULT 1,
            reagents_json  TEXT NOT NULL,
            role_note      TEXT,
            PRIMARY KEY (name, profession)
        );
    """)

    # Map lowercase item name -> item_id from existing items table
    name_to_id = {
        r[0].strip().lower(): r[1]
        for r in conn.execute("SELECT name, item_id FROM items").fetchall()
    }

    # 1. Sync fixed NPC vendor prices from Materials tab
    mat_rows = fetch_tab_csv(sheet_id, "Materials")
    vendor_count = 0
    for row in mat_rows:
        if len(row) < 4:
            continue
        mname = row[0].strip()
        source = row[2].strip().lower()
        vprice_raw = row[3].strip().replace("g", "").replace(",", "")
        if source == "vendor" and mname and vprice_raw:
            try:
                copper = max(1, int(round(float(vprice_raw) * 10000)))
                conn.execute(
                    "INSERT OR REPLACE INTO vendor_prices (name, price_copper) VALUES (?, ?)",
                    (mname, copper),
                )
                vendor_count += 1
            except ValueError:
                pass

    # 2. Sync all 8 profession tabs
    conn.execute("DELETE FROM recipes")
    recipe_count = 0
    for prof in PROF_TABS:
        rows = fetch_tab_csv(sheet_id, prof)
        for row in rows:
            if len(row) < 5:
                continue
            name = row[0].strip()
            cat = row[1].strip()
            skill_str = row[2].strip()
            reagents_str = row[4].strip()
            note = row[14].strip() if len(row) > 14 else ""

            # Stop before Trade-Chat Services section on Enchanting
            if prof == "Enchanting" and (name in ("AH CRAFTABLES", "Enchant Name") or name.startswith("Enchant ")):
                break
            if not name or not skill_str.isdigit():
                continue

            regs = parse_reagents(reagents_str)
            if not regs:
                continue

            for reg in regs:
                reg["item_id"] = name_to_id.get(reg["name"].lower())

            iid = name_to_id.get(name.lower())
            yld = YIELD_OVERRIDES.get(name, 1)
            conn.execute(
                """INSERT OR REPLACE INTO recipes
                   (name, profession, category, skill, item_id, yield_qty, reagents_json, role_note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (name, prof.replace("_", " "), cat, int(skill_str), iid, yld, json.dumps(regs), note),
            )
            recipe_count += 1

    conn.commit()
    conn.close()
    print(f"Synced {recipe_count} recipes across 8 professions and {vendor_count} vendor prices into {DB_PATH}")


if __name__ == "__main__":
    main()
