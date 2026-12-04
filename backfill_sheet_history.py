#!/usr/bin/env python3
import os as _os_here
_HERE = _os_here.path.dirname(_os_here.path.abspath(__file__))
import csv, io, os, sqlite3, urllib.parse, requests
from collections import defaultdict
from datetime import datetime, timezone, timedelta

try:
    from zoneinfo import ZoneInfo
    EST = ZoneInfo("America/New_York")
except Exception:
    EST = timezone(timedelta(hours=-5))

DB = os.path.join(_HERE, "foreverticker.db")
HOUSE = 113
SID = os.environ.get("MASTER_SHEET_ID", "1T55FcVg0vNNgVVzKPWw0hfmlV3heyacuFXjQZ_HNb_E").strip()

def fetch_csv(tab):
    u = f"https://docs.google.com/spreadsheets/d/{SID}/gviz/tq?tqx=out:csv&sheet={urllib.parse.quote(tab)}"
    r = requests.get(u, timeout=45); r.raise_for_status()
    return list(csv.reader(io.StringIO(r.text)))

def to_c(raw):
    s = str(raw or "").strip().replace("g", "").replace("G", "").replace(",", "")
    try: v = float(s); return int(round(v * 10000)) if v > 0 else 0
    except ValueError: return 0

def to_i(raw):
    try: return int(round(float(str(raw or "").strip().replace(",", ""))))
    except ValueError: return 0

def parse_ts(ts_txt, iso):
    ts_txt, iso = str(ts_txt or "").strip(), str(iso or "").strip()
    yr = iso[:4] if len(iso) >= 4 and iso[:4].isdigit() else "2026"
    for fmt, txt in (("%Y %b %d, %I:%M %p", f"{yr} {ts_txt}"), ("%Y %B %d, %I:%M %p", f"{yr} {ts_txt}"), ("%Y-%m-%d %H:%M:%S", ts_txt)):
        try: return int(datetime.strptime(txt, fmt).replace(tzinfo=EST).astimezone(timezone.utc).timestamp())
        except ValueError: pass
    return None

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
n2i = {r["name"].strip().lower(): r["item_id"] for r in conn.execute("SELECT item_id, name FROM items WHERE name IS NOT NULL")}
for r in conn.execute("SELECT item_id, name FROM recipes WHERE item_id IS NOT NULL"):
    n2i.setdefault(r["name"].strip().lower(), r["item_id"])
seen = {(r[0], r[1]) for r in conn.execute("SELECT item_id, ts FROM hourly_ticks WHERE house_id=?", (HOUSE,))}

h_ins = 0
for row in fetch_csv("Price_History"):
    if len(row) < 5: continue
    ts, iid, c = parse_ts(row[0], row[1]), n2i.get(row[2].strip().lower()), to_c(row[4])
    if ts and iid and c > 0 and (iid, ts) not in seen:
        conn.execute("INSERT OR IGNORE INTO hourly_ticks (house_id,item_id,ts,p5_copper,min_copper,total_qty) VALUES (?,?,?,?,?,0)", (HOUSE, iid, ts, c, c))
        seen.add((iid, ts)); h_ins += 1

r_ins = 0
for row in fetch_csv("TSM_Realm")[1:]:
    if len(row) < 7: continue
    iid = to_i(row[0])
    if iid <= 0: continue
    try: ts = int(datetime.fromisoformat(row[6].strip().replace("Z", "+00:00")).timestamp())
    except ValueError: continue
    mb, rec, mv = to_i(row[3]), to_i(row[4]), to_i(row[2])
    p = mb or rec or mv
    if p > 0 and (iid, ts) not in seen:
        conn.execute("INSERT OR IGNORE INTO hourly_ticks (house_id,item_id,ts,p5_copper,min_copper,total_qty) VALUES (?,?,?,?,?,0)", (HOUSE, iid, ts, p, mb or p))
        seen.add((iid, ts)); r_ins += 1
conn.commit()

cols = [r["name"] for r in conn.execute("PRAGMA table_info(daily_ohlc)")]
grp = defaultdict(list)
for t in conn.execute("SELECT item_id,ts,p5_copper,total_qty FROM hourly_ticks WHERE house_id=? ORDER BY item_id,ts", (HOUSE,)):
    grp[(t["item_id"], datetime.fromtimestamp(t["ts"], tz=timezone.utc).strftime("%Y-%m-%d"))].append(t)

conn.execute("DELETE FROM daily_ohlc WHERE house_id=?", (HOUSE,))
sql = f"INSERT OR REPLACE INTO daily_ohlc ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})"
for (iid, day), b in grp.items():
    ps = [x["p5_copper"] for x in b if x["p5_copper"] > 0]
    if not ps: continue
    qs = [x["total_qty"] for x in b if x["total_qty"] > 0]
    aq = int(round(sum(qs) / len(qs))) if qs else 0
    m = {"house_id": HOUSE, "item_id": iid, "day": day, "day_utc": day, "date": day,
         "open_c": ps[0], "open_copper": ps[0], "open": ps[0], "high_c": max(ps), "high_copper": max(ps), "high": max(ps),
         "low_c": min(ps), "low_copper": min(ps), "low": min(ps), "close_c": ps[-1], "close_copper": ps[-1], "close": ps[-1],
         "avg_qty": aq, "max_qty": max(qs) if qs else 0, "total_qty": aq, "samples": len(ps), "ticks": len(ps)}
    conn.execute(sql, [m.get(c, 0) for c in cols])
conn.commit(); conn.close()
print(f"Backfill OK: {h_ins} Price_History ticks, {r_ins} TSM_Realm ticks, {len(grp)} daily_ohlc rows.")
