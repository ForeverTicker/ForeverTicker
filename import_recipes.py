#!/usr/bin/env python3
import os
import os as _os_here
_HERE = _os_here.path.dirname(_os_here.path.abspath(__file__))
import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, _HERE)
import api


def backup_db(conn: sqlite3.Connection, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    db_path = conn.execute("PRAGMA database_list").fetchone()[2]
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest_path = backup_dir / f"foreverticker_pre_import_{ts}.db"
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(str(dest_path))
    src.backup(dst)
    dst.close()
    src.close()
    return dest_path


def main():
    parser = argparse.ArgumentParser(description="Import verified WoW: Forever recipes and enchants from JSON.")
    parser.add_argument("json_file", help="Path to JSON file with recipes/enchants/items/vendors")
    parser.add_argument("--no-backup", action="store_true", help="Skip creating a pre-import SQLite backup")
    args = parser.parse_args()

    payload = json.loads(Path(args.json_file).read_text(encoding="utf-8"))
    recipes_in = payload.get("recipes") if isinstance(payload, dict) else payload
    extra_items = payload.get("items", []) if isinstance(payload, dict) else []
    extra_vendors = payload.get("vendors", {}) if isinstance(payload, dict) else {}

    if not isinstance(recipes_in, list):
        raise ValueError("JSON must be a list of recipes or an object with a 'recipes' list.")

    conn = api.get_db()
    conn.row_factory = sqlite3.Row

    if not args.no_backup:
        bak = backup_db(conn, Path(os.path.join(_HERE, "backups")))
        print(f"Created backup: {bak}")

    item_cols = {r["name"] for r in conn.execute("PRAGMA table_info(items)").fetchall()}
    rec_cols = {r["name"] for r in conn.execute("PRAGMA table_info(recipes)").fetchall()}

    try:
        conn.execute("BEGIN IMMEDIATE")

        # 1. Upsert explicit items first
        for it in extra_items:
            iid = it.get("item_id")
            name = (it.get("name") or "").strip()
            if not iid or not name:
                continue
            cols, vals = ["item_id", "name"], [int(iid), name]
            if it.get("subclass") is not None and "subclass" in item_cols:
                cols.append("subclass")
                vals.append(it["subclass"])
            placeholders = ",".join("?" for _ in cols)
            updates = ", ".join(f"{c}=excluded.{c}" for c in cols if c != "item_id")
            conn.execute(
                f"INSERT INTO items ({','.join(cols)}) VALUES ({placeholders}) "
                f"ON CONFLICT(item_id) DO UPDATE SET {updates}",
                vals,
            )

        # 2. Upsert vendor prices (copper)
        for vname, copper in extra_vendors.items():
            if not vname or copper is None:
                continue
            conn.execute(
                "INSERT INTO vendor_prices (name, price_copper) VALUES (?, ?) "
                "ON CONFLICT(name) DO UPDATE SET price_copper=excluded.price_copper",
                (vname.strip().lower(), int(copper)),
            )

        # 3. Upsert recipes & enchants
        imported = 0
        for rec in recipes_in:
            rname = (rec.get("name") or "").strip()
            prof = (rec.get("profession") or "").strip()
            if not rname or not prof:
                continue

            item_id = rec.get("item_id")
            if item_id is not None:
                item_id = int(item_id)

            # Ensure output item exists in `items` if item_id is provided
            if item_id and "item_id" in item_cols and "name" in item_cols:
                conn.execute(
                    "INSERT INTO items (item_id, name) VALUES (?, ?) "
                    "ON CONFLICT(item_id) DO UPDATE SET name=excluded.name",
                    (item_id, rname),
                )

            norm_reagents = []
            for reg in rec.get("reagents", []):
                reg_name = (reg.get("name") or "").strip()
                qty = int(reg.get("qty", 1))
                rid = reg.get("item_id")
                rid_int = int(rid) if rid is not None else None
                if rid_int and reg_name and "item_id" in item_cols and "name" in item_cols:
                    conn.execute(
                        "INSERT INTO items (item_id, name) VALUES (?, ?) "
                        "ON CONFLICT(item_id) DO NOTHING",
                        (rid_int, reg_name),
                    )
                norm_reagents.append({
                    "qty": qty,
                    "name": reg_name,
                    "item_id": rid_int,
                })

            row_vals = {
                "name": rname,
                "profession": prof,
                "category": (rec.get("category") or "Craft").strip(),
                "skill": int(rec.get("skill", 1)),
                "item_id": item_id,
                "yield_qty": max(1, int(rec.get("yield_qty", 1))),
                "reagents_json": json.dumps(norm_reagents),
                "role_note": (rec.get("role_note") or "").strip() or None,
            }

            present_cols = [c for c in rec_cols if c in row_vals]
            existing = conn.execute(
                "SELECT rowid FROM recipes WHERE lower(name)=? AND lower(profession)=?",
                (rname.lower(), prof.lower()),
            ).fetchone()

            if existing:
                assigns = ", ".join(f"{c}=?" for c in present_cols if c != "name")
                params = [row_vals[c] for c in present_cols if c != "name"] + [existing["rowid"]]
                conn.execute(f"UPDATE recipes SET {assigns} WHERE rowid=?", params)
            else:
                placeholders = ",".join("?" for _ in present_cols)
                params = [row_vals[c] for c in present_cols]
                conn.execute(
                    f"INSERT INTO recipes ({','.join(present_cols)}) VALUES ({placeholders})",
                    params,
                )
            imported += 1

        conn.commit()
        print(f"Imported/updated {imported} recipe entries cleanly.")
    except Exception as exc:
        conn.rollback()
        raise RuntimeError(f"Import rolled back due to error: {exc}") from exc
    finally:
        conn.close()


if __name__ == "__main__":
    main()
