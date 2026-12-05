#!/usr/bin/env python3
"""Prove a database backup can actually be restored and served.

Restores a backup (default: the newest backups/foreverticker_*.db.gz) into a temporary
folder, then:
  1. runs SQLite's integrity check,
  2. checks the core tables exist and aren't empty,
  3. reports how old the newest price tick is,
  4. loads the API against the restored copy and builds the crafts list and Data.lua.

Never touches the live database. Exit code 0 = restorable.

    venv/bin/python verify_backup.py [path/to/backup.db.gz]

To check the Google Drive copy too, download it first, e.g.:
    rclone copy gdrive:foreverticker/<file>.db.gz /tmp/ && venv/bin/python verify_backup.py /tmp/<file>.db.gz
"""
from __future__ import annotations

import glob
import gzip
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REQUIRED_TABLES = ["items", "hourly_ticks", "daily_ohlc", "recipes", "master_recipes", "tsm_region"]
HOUSE = int(os.environ.get("DEFAULT_HOUSE_ID", "110"))

SMOKE = r"""
import sys, api
crafts = api.list_crafts(%(house)d, "All")
lua = api._build_data_lua(api.get_db(), %(house)d)
assert lua.startswith("-- ForeverTicker market data"), "Data.lua build failed"
print(f"  API smoke test: {len(crafts):,} crafts, Data.lua {len(lua) // 1024:,} KB")
"""


def main() -> int:
    if len(sys.argv) > 1:
        src = sys.argv[1]
    else:
        found = sorted(glob.glob(os.path.join(HERE, "backups", "foreverticker_*.db.gz")))
        if not found:
            print("No backups found in backups/")
            return 2
        src = found[-1]
    print(f"Verifying {src} ({os.path.getsize(src) / 1048576:.1f} MB)")

    tmp = tempfile.mkdtemp(prefix="ft-restore-")
    db = os.path.join(tmp, "foreverticker.db")
    try:
        opener = gzip.open if src.endswith(".gz") else open
        with opener(src, "rb") as f_in, open(db, "wb") as f_out:
            shutil.copyfileobj(f_in, f_out)
        print(f"  Restored to {db} ({os.path.getsize(db) / 1048576:.1f} MB)")

        conn = sqlite3.connect(db)
        ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
        print(f"  Integrity check: {ok}")
        if ok != "ok":
            return 1

        failed = False
        for t in REQUIRED_TABLES:
            try:
                n = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            except sqlite3.Error as exc:
                print(f"  MISSING table {t}: {exc}")
                failed = True
                continue
            print(f"  {t}: {n:,} rows")
            if n == 0:
                print(f"  EMPTY table {t}")
                failed = True
        if failed:
            conn.close()
            print("Backup is NOT usable.")
            return 1
        newest = conn.execute("SELECT MAX(ts) FROM hourly_ticks").fetchone()[0] or 0
        conn.close()
        if newest:
            print(f"  Newest price tick: {(time.time() - newest) / 3600:.1f} hours before now")

        env = dict(os.environ, FT_DB_PATH=db, STATS_SALT=os.environ.get("STATS_SALT") or "verify")
        r = subprocess.run([sys.executable, "-c", SMOKE % {"house": HOUSE}], cwd=HERE, env=env,
                           capture_output=True, text=True, timeout=600)
        sys.stdout.write(r.stdout)
        if r.returncode != 0:
            print("  API smoke test FAILED:\n" + r.stderr[-2000:])
            return 1
        print("Backup is restorable.")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
