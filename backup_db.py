import os as _os_here
_HERE = _os_here.path.dirname(_os_here.path.abspath(__file__))
import gzip
import os
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone

SRC_DB = os.path.join(_HERE, "foreverticker.db")
BACKUP_DIR = os.path.join(_HERE, "backups")
RETENTION_DAYS = 14

def main():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    raw_path = os.path.join(BACKUP_DIR, f"foreverticker_{stamp}.db")
    gz_path = raw_path + ".gz"

    # Online backup via SQLite backup API (safe under concurrent writes)
    src = sqlite3.connect(SRC_DB, timeout=30)
    dst = sqlite3.connect(raw_path)
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()

    # Compress and remove uncompressed temporary snapshot
    with open(raw_path, "rb") as f_in, gzip.open(gz_path, "wb", compresslevel=6) as f_out:
        shutil.copyfileobj(f_in, f_out)
    os.remove(raw_path)

    # Prune backups older than RETENTION_DAYS
    cutoff = datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)
    removed = 0
    for name in os.listdir(BACKUP_DIR):
        if not name.startswith("foreverticker_") or not name.endswith(".db.gz"):
            continue
        fpath = os.path.join(BACKUP_DIR, name)
        mtime = datetime.fromtimestamp(os.path.getmtime(fpath), tz=timezone.utc)
        if mtime < cutoff:
            os.remove(fpath)
            removed += 1

    size_mb = os.path.getsize(gz_path) / (1024 * 1024)
    print(f"Backup OK: {gz_path} ({size_mb:.2f} MB), pruned {removed} old archive(s).")

if __name__ == "__main__":
    main()
