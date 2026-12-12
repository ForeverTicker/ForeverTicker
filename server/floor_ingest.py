#!/usr/bin/env python3
"""Files ForeverTicker Floor uploads (ft-floor.timer, every 5 minutes, role ftapp).

The website only queues uploads in crowd.inbox. This job takes them in order,
runs every row through web/floor.py's checks, and writes what passes into the
crowd tables, one crowd.upload row per kind so accepted/sent counts are kept.
Then the inbox row is deleted. Nothing here reads or stores an IP address.

    floor_ingest.py            file everything waiting
    floor_ingest.py --dry-run  check and count, write nothing
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time

import psycopg
from psycopg.types.json import Jsonb

WEB = os.environ.get("FT_WEB_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web")
sys.path.insert(0, WEB)
import floor  # noqa: E402
import disenchant  # noqa: E402

DSN = os.environ.get("FT_DSN", "dbname=forever")
BATCH = 200


def ts(v: int) -> dt.datetime:
    return dt.datetime.fromtimestamp(v, dt.timezone.utc)


class Resolver:
    """Recipe IDs for skill/trainer rows that sent an output item or a name instead."""

    def __init__(self, conn):
        self.by_id, self.by_item, self.by_name = set(), {}, {}
        for rid, item, name, prof in conn.execute(
                "SELECT r.recipe_id, r.output_item_id, r.name, p.name FROM game.recipe r "
                "JOIN game.profession p USING (profession_id)"):
            self.by_id.add(rid)
            if item:
                self.by_item.setdefault((prof, item), rid)
            self.by_name.setdefault((prof, name.lower()), rid)

    def __call__(self, prof, rid, item, name):
        if rid and rid in self.by_id:
            return rid
        if item and (prof, item) in self.by_item:
            return self.by_item[(prof, item)]
        if name:
            return self.by_name.get((prof, name.lower()))
        return None


def file_one(conn, row, resolve, items_known, now) -> dict:
    inbox_id, install, house, addon_v, payload = row
    payload = payload if isinstance(payload, dict) else json.loads(payload)
    conn.execute("""INSERT INTO crowd.install (install_id) VALUES (%s)
                    ON CONFLICT (install_id) DO UPDATE SET last_seen = now()""", (install,))
    if conn.execute("SELECT blocked FROM crowd.install WHERE install_id = %s", (install,)).fetchone()[0]:
        return {}
    parsed = floor.parse(payload, now)
    counts = {}
    for kind, got in parsed.items():
        rows = [r for r in got["rows"] if all(i in items_known for i in item_refs(kind, r))]
        keep = []
        if kind == "scan":
            latest = {i: (a, b, c) for i, a, b, c in conn.execute(
                "SELECT item_id, min_c, p5_c, qty FROM market.price_latest WHERE house_id = %s AND item_id = ANY(%s)",
                (house, [r[1] for r in rows]))}
            keep = floor.changed_scan_rows(rows, latest)
        elif kind == "disenchant":
            for r in rows:
                kind_de, band = de_band(conn, r[1])
                allowed = disenchant.allowed_outcomes(kind_de, band) if kind_de else {}
                if floor.check_disenchant(r, kind_de, allowed):
                    keep.append(r)
        elif kind in ("skill", "trainer"):
            for r in rows:
                rid = resolve(r[1], r[4], r[5], r[6])
                if rid:
                    keep.append((rid,) + r)
        elif kind == "recipe":
            for r in rows:
                rid = resolve(r[1], r[2], r[3], r[4])
                if rid:
                    keep.append((rid,) + r)
        else:
            keep = rows
        upload_id = conn.execute(
            """INSERT INTO crowd.upload (install_id, house_id, kind, rows, accepted, addon_version)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING upload_id""",
            (install, house, kind, got["sent"], len(keep), addon_v)).fetchone()[0]
        write(conn, kind, upload_id, house, install, keep)
        counts[kind] = (got["sent"], len(keep))
    return counts


def item_refs(kind, r):
    if kind == "scan":
        return (r[1],)
    if kind == "trade":
        return (r[2],)
    if kind == "disenchant":
        return (r[1],) + tuple(m for m, _ in r[2])
    if kind in ("vendor", "vendor_sale"):
        return (r[1],)
    if kind == "recipe":
        return tuple(m for m, _ in r[5])
    return ()


_de_cache: dict = {}


def de_band(conn, item_id):
    if item_id not in _de_cache:
        row = conn.execute("SELECT item_level, quality, class_id, meta FROM game.item WHERE item_id = %s",
                           (item_id,)).fetchone()
        kind = None
        band = None
        if row:
            kind, _ = disenchant.classify({"item_level": row[0], "quality": row[1], "class_id": row[2],
                                           "meta": row[3] or {}})
            if kind:
                b = disenchant.find_band(kind, row[0])
                band = b[0] if b else None
                kind = kind if band is not None else None
        _de_cache[item_id] = (kind, band)
    return _de_cache[item_id]


def write(conn, kind, upload_id, house, install, rows):
    if not rows:
        return
    cur = conn.cursor()
    if kind == "scan":
        cur.executemany("""INSERT INTO crowd.scan_item (upload_id, item_id, seen_at, min_c, p5_c, qty, house_id)
                           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                        [(upload_id, r[1], ts(r[0]), r[2], r[3], r[4], house) for r in rows])
    elif kind == "trade":
        cur.executemany("""INSERT INTO crowd.trade (upload_id, house_id, item_id, kind, qty, unit_c, at, dedupe)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (dedupe) DO NOTHING""",
                        [(upload_id, house, r[2], r[1], r[3], r[4], ts(r[0]), floor.dedupe(install, kind, list(r)))
                         for r in rows])
    elif kind == "disenchant":
        cur.executemany("""INSERT INTO crowd.disenchant (upload_id, src_item_id, results, at, dedupe)
                           VALUES (%s, %s, %s, %s, %s) ON CONFLICT (dedupe) DO NOTHING""",
                        [(upload_id, r[1], Jsonb([list(m) for m in r[2]]), ts(r[0]),
                          floor.dedupe(install, kind, [r[0], r[1], [list(m) for m in r[2]]])) for r in rows])
    elif kind == "skill":
        cur.executemany("""INSERT INTO crowd.skill_color (upload_id, recipe_id, skill, color, at)
                           VALUES (%s, %s, %s, %s, %s)""",
                        [(upload_id, r[0], r[3], r[4], ts(r[1])) for r in rows])
    elif kind == "trainer":
        cur.executemany("""INSERT INTO crowd.trainer_seen (upload_id, recipe_id, cost_c, skill_req, at)
                           VALUES (%s, %s, %s, %s, %s)""",
                        [(upload_id, r[0], r[3], r[4] or None, ts(r[1])) for r in rows])
    elif kind == "vendor":
        cur.executemany("""INSERT INTO crowd.vendor_seen (upload_id, item_id, price_c, stack, limited, at)
                           VALUES (%s, %s, %s, %s, %s, %s)""",
                        [(upload_id, r[1], r[2], r[3], r[4], ts(r[0])) for r in rows])
    elif kind == "recipe":
        # one install's report per recipe and materials; repeats only refresh the time
        cur.executemany("""INSERT INTO crowd.recipe_seen (upload_id, install_id, recipe_id, reagents, at)
                           VALUES (%s, %s, %s, %s, %s)""",
                        [(upload_id, install, r[0], Jsonb([list(m) for m in r[6]]), ts(r[1])) for r in rows])
    elif kind == "vendor_sale":
        cur.executemany("""INSERT INTO crowd.vendor_sale (upload_id, house_id, item_id, qty, unit_c, at)
                           VALUES (%s, %s, %s, %s, %s, %s)""",
                        [(upload_id, house, r[1], r[2], r[3], ts(r[0])) for r in rows])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    now = int(time.time())
    total = {}
    with psycopg.connect(DSN) as conn:
        run_id = None
        if not args.dry_run:
            run_id = conn.execute("INSERT INTO ops.job_run (job) VALUES ('ingest') RETURNING run_id").fetchone()[0]
            conn.commit()
        try:
            resolve = Resolver(conn)
            items_known = {r[0] for r in conn.execute("SELECT item_id FROM game.item")}
            done = 0
            while True:
                batch = conn.execute("""SELECT inbox_id, install_id::text, house_id, addon_version, payload
                                        FROM crowd.inbox ORDER BY inbox_id LIMIT %s
                                        FOR UPDATE SKIP LOCKED""", (BATCH,)).fetchall()
                if not batch:
                    break
                for row in batch:
                    with conn.transaction():
                        for k, (sent, kept) in file_one(conn, row, resolve, items_known, now).items():
                            s, kp = total.get(k, (0, 0))
                            total[k] = (s + sent, kp + kept)
                        if not args.dry_run:
                            conn.execute("DELETE FROM crowd.inbox WHERE inbox_id = %s", (row[0],))
                done += len(batch)
                if args.dry_run:
                    conn.rollback()
                    break
                conn.commit()
            if args.dry_run:
                conn.rollback()
            else:
                conn.execute("UPDATE ops.job_run SET ended_at = now(), status = 'ok', rows = %s WHERE run_id = %s",
                             (done, run_id))
                conn.commit()
        except Exception as e:
            conn.rollback()
            if run_id:
                conn.execute("UPDATE ops.job_run SET ended_at = now(), status = 'failed', error = %s WHERE run_id = %s",
                             (str(e)[:500], run_id))
                conn.commit()
            raise
    summary = ", ".join(f"{k} {kp}/{s}" for k, (s, kp) in sorted(total.items())) or "nothing waiting"
    print(f"floor ingest: {summary}" + (" (dry run)" if args.dry_run else ""))


if __name__ == "__main__":
    main()
