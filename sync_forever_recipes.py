#!/usr/bin/env python3
import concurrent.futures
import json
import os
import re
import sqlite3
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, "/root/foreverticker")
import api

CRAFTING_PROFS = {
    "Alchemy",
    "Blacksmithing",
    "Cooking",
    "Enchanting",
    "Engineering",
    "First Aid",
    "Leatherworking",
    "Tailoring",
}


def load_blizz_creds():
    cid = os.getenv("BLIZZARD_CLIENT_ID") or os.getenv("BNET_CLIENT_ID")
    csec = os.getenv("BLIZZARD_CLIENT_SECRET") or os.getenv("BNET_CLIENT_SECRET")
    if cid and csec:
        return cid, csec

    for candidate in Path("/root/foreverticker").glob("*"):
        if candidate.is_file() and candidate.suffix in {"", ".env", ".py", ".json", ".ini", ".cfg", ".sh"}:
            try:
                txt = candidate.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            m_id = re.search(r'(?:BLIZZARD|BNET|CLIENT)[_A-Z]*ID["\'\s:=]+([a-f0-9]{32})', txt, re.I)
            m_sec = re.search(r'(?:BLIZZARD|BNET|CLIENT)[_A-Z]*SECRET["\'\s:=]+([a-zA-Z0-9]{32})', txt, re.I)
            if m_id and m_sec:
                return m_id.group(1), m_sec.group(1)

    raise RuntimeError("Could not find Blizzard client_id/client_secret in env or /root/foreverticker")


def get_token(cid: str, csec: str) -> str:
    data = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode()
    req = urllib.request.Request("https://oauth.battle.net/token", data=data)
    import base64
    auth = base64.b64encode(f"{cid}:{csec}".encode()).decode()
    req.add_header("Authorization", f"Basic {auth}")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode())["access_token"]


def api_get(path: str, token: str, namespace: str = "static-forever-us"):
    sep = "&" if "?" in path else "?"
    url = f"https://us.api.blizzard.com{path}{sep}namespace={namespace}&locale=en_US"
    req = urllib.request.Request(url)
    req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode())


def backup_db(conn: sqlite3.Connection) -> Path:
    bdir = Path("/root/foreverticker/backups")
    bdir.mkdir(parents=True, exist_ok=True)
    db_path = conn.execute("PRAGMA database_list").fetchone()[2]
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest = bdir / f"foreverticker_pre_blizz_sync_{ts}.db"
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(str(dest))
    src.backup(dst)
    dst.close()
    src.close()
    return dest


def main():
    cid, csec = load_blizz_creds()
    token = get_token(cid, csec)

    prof_idx = api_get("/data/wow/profession/index", token)
    professions = [p for p in prof_idx.get("professions", []) if p.get("name") in CRAFTING_PROFS]
    print(f"Found {len(professions)} crafting professions in static-forever-us:", [p["name"] for p in professions])

    recipe_tasks = []
    for p in professions:
        pdetail = api_get(f"/data/wow/profession/{p['id']}", token)
        for tier in pdetail.get("skill_tiers", []):
            tdetail = api_get(f"/data/wow/profession/{p['id']}/skill-tier/{tier['id']}", token)
            for cat in tdetail.get("categories", []):
                cat_name = cat.get("name") or "Craft"
                for rec in cat.get("recipes", []):
                    recipe_tasks.append((p["name"], cat_name, rec["id"], rec["name"]))

    # Deduplicate by recipe_id
    dedup = {}
    for prof_name, cat_name, rid, rname in recipe_tasks:
        dedup[rid] = (prof_name, cat_name, rid, rname)
    tasks = list(dedup.values())
    print(f"Fetching {len(tasks)} unique WoW: Forever recipes from Blizzard API...")

    def fetch_one(item):
        prof_name, cat_name, rid, fallback_name = item
        try:
            data = api_get(f"/data/wow/recipe/{rid}", token)
            return (prof_name, cat_name, rid, data, None)
        except Exception as exc:
            return (prof_name, cat_name, rid, None, str(exc))

    fetched = []
    errors = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        for res in pool.map(fetch_one, tasks):
            if res[4]:
                errors += 1
            else:
                fetched.append(res)

    print(f"Fetched {len(fetched)} recipes ({errors} errors).")

    conn = api.get_db()
    conn.row_factory = sqlite3.Row
    bak = backup_db(conn)
    print(f"Backed up DB to: {bak}")

    item_cols = {r["name"] for r in conn.execute("PRAGMA table_info(items)").fetchall()}
    rec_cols = {r["name"] for r in conn.execute("PRAGMA table_info(recipes)").fetchall()}

    try:
        conn.execute("BEGIN IMMEDIATE")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS master_recipes (
                recipe_id       INTEGER PRIMARY KEY,
                name            TEXT NOT NULL,
                profession      TEXT NOT NULL,
                category        TEXT DEFAULT 'Craft',
                learn_skill     INTEGER NOT NULL DEFAULT 1,
                yellow_skill    INTEGER NOT NULL DEFAULT 1,
                green_skill     INTEGER NOT NULL DEFAULT 1,
                gray_skill      INTEGER NOT NULL DEFAULT 1,
                output_item_id  INTEGER,
                yield_qty       INTEGER NOT NULL DEFAULT 1,
                source_type     TEXT DEFAULT 'blizz_api',
                patch_tag       TEXT DEFAULT 'static-forever-us',
                reagents_json   TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS recipe_reagents (
                recipe_id       INTEGER NOT NULL,
                reagent_name    TEXT NOT NULL,
                reagent_item_id INTEGER,
                qty             INTEGER NOT NULL,
                PRIMARY KEY (recipe_id, reagent_name)
            )
        """)

        conn.execute("DELETE FROM master_recipes")
        conn.execute("DELETE FROM recipe_reagents")
        conn.execute("DELETE FROM recipes")

        inserted = 0
        for prof_name, cat_name, rid, data, _ in sorted(fetched, key=lambda x: bool((x[3] or {}).get('crafted_item') or (x[3] or {}).get('alliance_crafted_item') or (x[3] or {}).get('horde_crafted_item'))):
            rname = (data.get("name") or "").strip()
            if not rname:
                continue

            crafted = data.get("crafted_item") or data.get("alliance_crafted_item") or data.get("horde_crafted_item")
            out_id = int(crafted["id"]) if crafted and crafted.get("id") else None
            out_name = (crafted.get("name") or rname).strip() if crafted else rname

            q = data.get("crafted_quantity")
            if isinstance(q, dict):
                yield_qty = int(q.get("value") or q.get("minimum") or 1)
            elif q is not None:
                yield_qty = int(q)
            else:
                yield_qty = 1
            yield_qty = 1 if (out_id is None or rname.startswith('Enchant ')) else max(1, yield_qty)

            if out_id and "item_id" in item_cols and "name" in item_cols:
                conn.execute(
                    "INSERT INTO items (item_id, name) VALUES (?, ?) ON CONFLICT(item_id) DO UPDATE SET name=excluded.name",
                    (out_id, out_name),
                )

            regs_norm = []
            for reg in data.get("reagents", []):
                ritem = reg.get("reagent") or {}
                reg_id = int(ritem["id"]) if ritem.get("id") else None
                reg_name = (ritem.get("name") or "").strip()
                qty = int(reg.get("quantity") or 1)
                if not reg_name:
                    continue
                if reg_id and "item_id" in item_cols and "name" in item_cols:
                    conn.execute(
                        "INSERT INTO items (item_id, name) VALUES (?, ?) ON CONFLICT(item_id) DO NOTHING",
                        (reg_id, reg_name),
                    )
                regs_norm.append({"qty": qty, "name": reg_name, "item_id": reg_id})
                conn.execute(
                    "INSERT OR REPLACE INTO recipe_reagents (recipe_id, reagent_name, reagent_item_id, qty) VALUES (?, ?, ?, ?)",
                    (rid, reg_name, reg_id, qty),
                )

            rjson = json.dumps(regs_norm)
            conn.execute(
                """
                INSERT INTO master_recipes
                (recipe_id, name, profession, category, learn_skill, yellow_skill, green_skill, gray_skill, output_item_id, yield_qty, source_type, patch_tag, reagents_json)
                VALUES (?, ?, ?, ?, 1, 1, 1, 1, ?, ?, 'blizz_api', 'static-forever-us', ?)
                """,
                (rid, rname, prof_name, cat_name, out_id, yield_qty, rjson),
            )

            row_vals = {
                "name": rname,
                "profession": prof_name,
                "category": cat_name,
                "skill": 1,
                "item_id": out_id,
                "yield_qty": yield_qty,
                "reagents_json": rjson,
                "role_note": f"{prof_name} • {cat_name}",
            }
            cols = [c for c in rec_cols if c in row_vals]
            placeholders = ",".join("?" for _ in cols)
            conn.execute(
                f"INSERT OR REPLACE INTO recipes ({','.join(cols)}) VALUES ({placeholders})",
                [row_vals[c] for c in cols],
            )
            inserted += 1

        conn.commit()
        print(f"Successfully imported {inserted} live WoW: Forever recipes into master_recipes & recipes.")
    except Exception as exc:
        conn.rollback()
        raise RuntimeError(f"Rolled back due to error: {exc}") from exc
    finally:
        conn.close()


if __name__ == "__main__":
    main()
