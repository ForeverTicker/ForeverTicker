#!/usr/bin/env python3
import os, sqlite3, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "foreverticker.db")
ENV_PATH = os.path.join(BASE_DIR, ".env")

def load_env(path):
    if not os.path.exists(path): return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

def get_token(cid, csec):
    r = requests.post("https://oauth.battle.net/token", auth=(cid, csec), data={"grant_type": "client_credentials"}, timeout=15)
    r.raise_for_status()
    return r.json()["access_token"]

def fetch_name(session, region, item_id):
    for ns in (f"static-forever-{region}", f"static-classic1x-{region}", f"static-{region}"):
        url = f"https://{region}.api.blizzard.com/data/wow/item/{item_id}?namespace={ns}&locale=en_US"
        for attempt in range(3):
            try:
                r = session.get(url, timeout=10)
                if r.status_code == 200:
                    name = r.json().get("name")
                    if name:
                        return item_id, name
                    break
                elif r.status_code == 429:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                else:
                    break
            except requests.RequestException:
                time.sleep(0.3)
    return item_id, None

def main():
    load_env(ENV_PATH)
    token = get_token(os.environ["BNET_CLIENT_ID"], os.environ["BNET_CLIENT_SECRET"])
    region = os.environ.get("BNET_REGION", "us")

    conn = sqlite3.connect(DB_PATH)
    missing = [r[0] for r in conn.execute("""
        SELECT DISTINCT h.item_id FROM hourly_ticks h
        LEFT JOIN items i ON h.item_id = i.item_id
        WHERE i.item_id IS NULL
    """).fetchall()]
    print(f"Fetching {len(missing):,} missing item names...")
    if not missing:
        return

    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {token}", "Accept-Encoding": "gzip"})

    batch, done, found = [], 0, 0
    with ThreadPoolExecutor(max_workers=5) as pool:
        for fut in as_completed([pool.submit(fetch_name, session, region, iid) for iid in missing]):
            iid, name = fut.result()
            done += 1
            if name:
                batch.append((iid, name))
                found += 1
            if len(batch) >= 100:
                conn.executemany("INSERT OR REPLACE INTO items (item_id, name) VALUES (?, ?)", batch)
                conn.commit()
                batch.clear()
                print(f"  Progress: {done:,}/{len(missing):,} ({found:,} named)")
    if batch:
        conn.executemany("INSERT OR REPLACE INTO items (item_id, name) VALUES (?, ?)", batch)
        conn.commit()
    conn.close()
    print(f"Done! Added {found:,} more item names.")

if __name__ == "__main__":
    main()
