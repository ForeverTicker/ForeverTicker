#!/usr/bin/env python3
import os as _os_here
_HERE = _os_here.path.dirname(_os_here.path.abspath(__file__))
import json, os, sqlite3, time, requests
from concurrent.futures import ThreadPoolExecutor, as_completed

DB, ENV = os.path.join(_HERE, "foreverticker.db"), os.path.join(_HERE, ".env")
for line in open(ENV):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

REG = os.environ.get("BNET_REGION", "us")
tok = requests.post(f"https://{REG}.battle.net/oauth/token", data={"grant_type": "client_credentials"},
    auth=(os.environ["BNET_CLIENT_ID"], os.environ["BNET_CLIENT_SECRET"]), timeout=15).json()["access_token"]
HDR = {"Authorization": f"Bearer {tok}"}
NS = (f"static-forever-{REG}",)  # WoW Forever only

conn = sqlite3.connect(DB, timeout=30)
# Missing icons, plus any cached from a non-Forever render path (classic1x-us / retail us) -> refetch from Forever
missing = [r[0] for r in conn.execute(
    "SELECT item_id FROM items WHERE icon_url IS NULL OR icon_url = '' "
    "OR (icon_url LIKE 'http%' AND icon_url NOT LIKE '%/forever-%')")]
prio = set()
for iid, rjson in conn.execute("SELECT item_id, reagents_json FROM recipes"):
    if iid: prio.add(iid)
    for rg in json.loads(rjson or "[]"):
        if rg.get("item_id"): prio.add(rg["item_id"])
missing.sort(key=lambda x: (0 if x in prio else 1, x))
print(f"Seeding {len(missing)} icons ({sum(1 for x in missing if x in prio)} craft/reagent priority)...")

def fetch_one(iid):
    """Returns (iid, url | 'NONE' | None). 'NONE' only on a definitive 404 / 200-without-icon; None = transient, retry later."""
    for ns in NS:
        url = f"https://{REG}.api.blizzard.com/data/wow/media/item/{iid}?namespace={ns}&locale=en_US"
        for att in range(3):
            try:
                r = requests.get(url, headers=HDR, timeout=8)
                if r.status_code == 200:
                    assets = r.json().get("assets") or []
                    for a in assets:
                        if a.get("key") == "icon" and a.get("value"): return iid, a["value"]
                    if assets and assets[0].get("value"): return iid, assets[0]["value"]
                    return iid, "NONE"
                if r.status_code == 404:
                    return iid, "NONE"
                if r.status_code == 429:
                    time.sleep(1.0 + att); continue
                time.sleep(0.5)  # 5xx: retry
            except (requests.RequestException, ValueError):
                time.sleep(0.5)
    return iid, None

done, found, batch = 0, 0, []
with ThreadPoolExecutor(max_workers=16) as ex:
    for fut in as_completed(ex.submit(fetch_one, i) for i in missing):
        iid, icon = fut.result()
        done += 1
        if icon is None: continue          # transient failure: leave NULL so the next run retries it
        batch.append((icon, iid))
        if icon != "NONE": found += 1
        if len(batch) >= 25:  # short write transactions so the live API never waits on the lock
            conn.executemany("UPDATE items SET icon_url = ? WHERE item_id = ?", batch)
            conn.commit(); batch.clear()
            if done % 500 == 0: print(f"  Progress: {done}/{len(missing)} ({found} cached)")
if batch:
    conn.executemany("UPDATE items SET icon_url = ? WHERE item_id = ?", batch)
    conn.commit()
conn.close(); print(f"Done! Cached {found}/{done} icons.")
