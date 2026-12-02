from fastapi.responses import RedirectResponse
#!/usr/bin/env python3
import json, os, sqlite3, time
import requests
from fastapi import FastAPI, Query, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "foreverticker.db")
ENV_PATH = os.path.join(BASE_DIR, ".env")
STATIC_DIR = os.path.join(BASE_DIR, "static")

HOUSES = {
    113: "US PvP • Horde",
    110: "US PvP • Alliance",
    114: "US PvE • Horde",
    111: "US PvE • Alliance",
    10113: "EU PvP • Horde",
    10110: "EU PvP • Alliance",
    10114: "EU PvE • Horde",
    10111: "EU PvE • Alliance",
    20113: "KR PvP • Horde",
    20110: "KR PvP • Alliance",
    20114: "KR PvE • Horde",
    20111: "KR PvE • Alliance",
    30113: "TW PvP • Horde",
    30110: "TW PvP • Alliance",
    30114: "TW PvE • Horde",
    30111: "TW PvE • Alliance",
}

app = FastAPI(title="ForeverTicker API")
import threading
from urllib.parse import parse_qs
from fastapi import Request, Header

def init_analytics_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS visit_logs (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ts          INTEGER NOT NULL,
            ip          TEXT NOT NULL,
            method      TEXT NOT NULL,
            path        TEXT NOT NULL,
            query_str   TEXT,
            house_id    INTEGER,
            item_id     INTEGER,
            user_agent  TEXT,
            referer     TEXT,
            cf_country  TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_visits_ts ON visit_logs (ts);
        CREATE INDEX IF NOT EXISTS idx_visits_ip ON visit_logs (ip, ts);

        CREATE TABLE IF NOT EXISTS ip_geo (
            ip          TEXT PRIMARY KEY,
            country     TEXT,
            region      TEXT,
            city        TEXT,
            isp         TEXT,
            updated_ts  INTEGER
        );
    """)
    conn.commit()
    conn.close()



import hashlib as _hashlib
import os as _os
from datetime import datetime as _dt, timezone as _tz

_EXCLUDED_IPS = {"74.74.152.92"}

def _get_stats_salt() -> str:
    val = _os.getenv("STATS_SALT", "").strip()
    if val:
        return val
    env_p = "/root/foreverticker/.env"
    if _os.path.exists(env_p):
        for ln in open(env_p, encoding="utf-8"):
            if ln.startswith("STATS_SALT="):
                return ln.split("=", 1)[1].strip().strip("\"\x27")
    return "foreverticker-daily-salt"

def _daily_visitor_token(ip: str, ts: int) -> str:
    day_str = _dt.fromtimestamp(ts, tz=_tz.utc).strftime("%Y-%m-%d")
    h = _hashlib.sha256(f"{_get_stats_salt()}:{day_str}:{ip}".encode("utf-8")).hexdigest()[:16]
    return f"h:{h}"

def extract_client_ip(request: Request) -> str:
    cf_ip = request.headers.get("cf-connecting-ip")
    if cf_ip:
        return cf_ip.strip()
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"

def resolve_geo_async(ip: str):
    # External IP geolocation disabled for privacy; no IP addresses are sent externally.
    return


@app.middleware("http")
async def analytics_middleware(request: Request, call_next):
    path = request.url.path
    response = await call_next(request)
    try:
        raw_ip = extract_client_ip(request)
        if not raw_ip or raw_ip in _EXCLUDED_IPS:
            return response
        if path.startswith("/static") or path == "/favicon.ico":
            return response
        ts = int(time.time())
        hashed_visitor = _daily_visitor_token(raw_ip, ts)
        q_str = str(request.url.query or "")
        qs = parse_qs(q_str)
        house_id = None
        item_id = None
        if "house_id" in qs and qs["house_id"][0].isdigit():
            house_id = int(qs["house_id"][0])
        elif "house" in qs and qs["house"][0].isdigit():
            house_id = int(qs["house"][0])
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 4 and parts[0] == "api" and parts[1] == "ticker":
            if parts[2].isdigit():
                house_id = int(parts[2])
            if parts[3].isdigit():
                item_id = int(parts[3])
        if not item_id and "item_id" in qs and qs["item_id"][0].isdigit():
            item_id = int(qs["item_id"][0])
        ua = (request.headers.get("user-agent") or "")[:255]
        conn = get_db()
        conn.execute(
            "INSERT INTO visit_logs (ts, ip, method, path, query_str, house_id, item_id, user_agent, referer, cf_country) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            (ts, hashed_visitor, request.method, path, q_str[:255], house_id, item_id, ua, None),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass
    return response
    try:
        ip = extract_client_ip(request)
        if ip == "74.74.152.92":
            return response
        q_str = str(request.url.query or "")
        qs = parse_qs(q_str)
        house_id = None
        item_id = None
        if "house_id" in qs and qs["house_id"][0].isdigit():
            house_id = int(qs["house_id"][0])
        elif "house" in qs and qs["house"][0].isdigit():
            house_id = int(qs["house"][0])
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 4 and parts[0] == "api" and parts[1] == "ticker":
            if parts[2].isdigit():
                house_id = int(parts[2])
            if parts[3].isdigit():
                item_id = int(parts[3])
        elif len(parts) >= 3 and parts[0] == "api" and parts[1] in ("crafts", "enchants") and parts[2].isdigit():
            house_id = int(parts[2])

        conn = get_db()
        conn.execute(
            "INSERT INTO visit_logs (ts, ip, method, path, query_str, house_id, item_id, user_agent, referer, cf_country) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(time.time()),
                ip,
                request.method,
                path,
                q_str[:300],
                house_id,
                item_id,
                (request.headers.get("user-agent") or "")[:300],
                (request.headers.get("referer") or "")[:300],
                (request.headers.get("cf-ipcountry") or "")[:8],
            ),
        )
        conn.commit()
        conn.close()
        threading.Thread(target=resolve_geo_async, args=(ip,), daemon=True).start()
    except Exception:
        pass
    return response


os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_TOKEN_CACHE = {"token": None, "exp": 0}


def load_env():
    if not os.path.exists(ENV_PATH):
        return
    with open(ENV_PATH) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env()


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

init_analytics_db()


def ensure_schema():
    conn = get_db()
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(items)").fetchall()]
    if "icon_url" not in cols:
        conn.execute("ALTER TABLE items ADD COLUMN icon_url TEXT")
    if "subclass" not in cols:
        conn.execute("ALTER TABLE items ADD COLUMN subclass TEXT")
    conn.commit()
    conn.close()


ensure_schema()


def get_bnet_token():
    now = time.time()
    if _TOKEN_CACHE["token"] and now < _TOKEN_CACHE["exp"] - 60:
        return _TOKEN_CACHE["token"]
    cid = os.environ.get("BNET_CLIENT_ID")
    csec = os.environ.get("BNET_CLIENT_SECRET")
    if not cid or not csec:
        return None
    try:
        r = requests.post(
            "https://oauth.battle.net/token",
            auth=(cid, csec),
            data={"grant_type": "client_credentials"},
            timeout=10,
        )
        if r.ok:
            data = r.json()
            _TOKEN_CACHE["token"] = data["access_token"]
            _TOKEN_CACHE["exp"] = now + data.get("expires_in", 3600)
            return _TOKEN_CACHE["token"]
    except requests.RequestException:
        pass
    return None


def get_or_fetch_icon(conn, item_id: int) -> str | None:
    row = conn.execute("SELECT icon_url FROM items WHERE item_id = ?", (item_id,)).fetchone()
    if row and row["icon_url"]:
        return None if row["icon_url"] == "NONE" else row["icon_url"]

    token = get_bnet_token()
    if not token:
        return None

    region = os.environ.get("BNET_REGION", "us")
    headers = {"Authorization": f"Bearer {token}"}
    for ns in (f"static-classic1x-{region}", f"static-{region}", f"static-forever-{region}"):
        url = f"https://{region}.api.blizzard.com/data/wow/media/item/{item_id}?namespace={ns}&locale=en_US"
        try:
            r = requests.get(url, headers=headers, timeout=6)
            if r.status_code == 200:
                assets = r.json().get("assets", [])
                for a in assets:
                    if a.get("key") == "icon" and a.get("value"):
                        icon_url = a["value"]
                        conn.execute(
                            "UPDATE items SET icon_url = ? WHERE item_id = ?",
                            (icon_url, item_id),
                        )
                        conn.commit()
                        return icon_url
        except requests.RequestException:
            continue

    conn.execute("UPDATE items SET icon_url = 'NONE' WHERE item_id = ?", (item_id,))
    conn.commit()
    return None


def latest_price_map(conn, house_id: int) -> dict[int, int]:
    rows = conn.execute(
        """
        SELECT t.item_id, t.p5_copper
        FROM hourly_ticks t
        INNER JOIN (
            SELECT item_id, MAX(ts) AS max_ts
            FROM hourly_ticks WHERE house_id = ?
            GROUP BY item_id
        ) m ON t.item_id = m.item_id AND t.ts = m.max_ts
        WHERE t.house_id = ?
        """,
        (house_id, house_id),
    ).fetchall()
    return {r["item_id"]: r["p5_copper"] for r in rows}


def eval_recipe(rec, prices: dict[int, int], vendors: dict[str, int], name_to_id: dict[str, int]):
    regs = json.loads(rec["reagents_json"])
    total_cost = 0
    breakdown = []
    missing_cost = False
    for reg in regs:
        rname = reg["name"]
        qty = reg["qty"]
        rid = reg.get("item_id") or name_to_id.get(rname.lower())
        unit_c = vendors.get(rname.lower())
        src = "Vendor"
        if unit_c is None:
            src = "AH"
            unit_c = prices.get(rid) if rid else None
        if unit_c is None:
            missing_cost = True
            unit_c = 0
        sub_c = unit_c * qty
        total_cost += sub_c
        breakdown.append({
            "name": rname, "qty": qty, "item_id": rid,
            "unit_copper": unit_c, "subtotal_copper": sub_c, "source": src,
        })

    yld = max(1, rec["yield_qty"] or 1)
    craft_cost = total_cost // yld
    sell_c = prices.get(rec["item_id"], 0) if rec["item_id"] else 0
    net_after_cut = int(round(sell_c * 0.95))
    net_profit = (net_after_cut - craft_cost) if (sell_c > 0 and not missing_cost) else 0
    roi = round((net_profit / craft_cost * 100), 1) if (craft_cost > 0 and sell_c > 0 and not missing_cost) else 0.0

    if sell_c == 0 or missing_cost:
        status = "NO DATA"
    elif net_profit >= 10000:
        status = "PROFIT"
    elif net_profit > 0:
        status = "TIGHT"
    else:
        status = "LOSS"

    return {
        "name": rec["name"],
        "profession": rec["profession"],
        "category": rec["category"],
        "skill": rec["skill"],
        "item_id": rec["item_id"],
        "yield_qty": yld,
        "role_note": rec["role_note"],
        "craft_cost_c": craft_cost,
        "sell_price_c": sell_c,
        "net_profit_c": net_profit,
        "roi_pct": roi,
        "status": status,
        "breakdown": breakdown,
    }


@app.middleware("http")
async def redirect_www_to_apex(request, call_next):
    host = request.headers.get("host", "").split(":")[0].lower()
    if host == "www.foreverticker.com":
        url = str(request.url).replace("://www.foreverticker.com", "://foreverticker.com", 1)
        if url.startswith("http://"):
            url = "https://" + url[7:]
        return RedirectResponse(url=url, status_code=301)
    return await call_next(request)

@app.api_route("/", methods=["GET", "HEAD"])
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/search")
def search_items(q: str = Query(..., min_length=2), house_id: int = 113):
    conn = get_db()
    rows = conn.execute(
        """
        SELECT i.item_id, i.name, i.icon_url,
               (SELECT p5_copper FROM hourly_ticks t
                WHERE t.house_id = ? AND t.item_id = i.item_id
                ORDER BY t.ts DESC LIMIT 1) AS p5_copper,
               (SELECT total_qty FROM hourly_ticks t
                WHERE t.house_id = ? AND t.item_id = i.item_id
                ORDER BY t.ts DESC LIMIT 1) AS total_qty
        FROM items i
        WHERE i.name LIKE ?
        ORDER BY (p5_copper IS NULL), length(i.name), i.name
        LIMIT 16
        """,
        (house_id, house_id, f"%{q}%"),
    ).fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        if d["icon_url"] == "NONE":
            d["icon_url"] = None
        out.append(d)
    return out


def get_item_details(conn, item_id: int) -> dict:
    cols = [r[1] for r in conn.execute("PRAGMA table_info(items)").fetchall()]
    if "meta_json" not in cols:
        conn.execute("ALTER TABLE items ADD COLUMN meta_json TEXT")
        conn.commit()

    row = conn.execute("SELECT name, icon_url, meta_json FROM items WHERE item_id = ?", (item_id,)).fetchone()
    name = row["name"] if row and row["name"] else f"Item #{item_id}"
    icon_url = get_or_fetch_icon(conn, item_id)

    if row and row["meta_json"]:
        try:
            import json
            meta = json.loads(row["meta_json"])
            if meta:
                return {"name": name, "icon_url": icon_url, **meta}
        except Exception:
            pass

    meta = {"quality": "Common", "item_class": "Item", "subclass": ""}
    token = get_bnet_token()
    region = os.environ.get("BNET_REGION", "us")
    if token:
        headers = {"Authorization": f"Bearer {token}"}
        for ns in (f"static-classic1x-{region}", f"static-{region}", f"static-forever-{region}"):
            url = f"https://{region}.api.blizzard.com/data/wow/item/{item_id}?namespace={ns}&locale=en_US"
            try:
                r = requests.get(url, headers=headers, timeout=6)
                if r.status_code == 200:
                    data = r.json()
                    q_name = (data.get("quality") or {}).get("name") or "Common"
                    c_name = (data.get("item_class") or {}).get("name") or ""
                    s_name = (data.get("item_subclass") or {}).get("name") or ""
                    if s_name.lower() == c_name.lower():
                        s_name = ""
                    meta = {"quality": q_name, "item_class": c_name, "subclass": s_name}
                    break
            except requests.RequestException:
                continue

    import json
    conn.execute("UPDATE items SET meta_json = ? WHERE item_id = ?", (json.dumps(meta), item_id))
    conn.commit()
    return {"name": name, "icon_url": icon_url, **meta}



@app.get("/api/ticker/{house_id}/{item_id}")

def get_ticker(house_id: int, item_id: int, days: int = 14):
    conn = get_db()
    details = get_item_details(conn, item_id)
    name = details["name"]
    icon_url = details["icon_url"]

    hourly = conn.execute(
        """
        SELECT ts, p5_copper, min_copper, total_qty
        FROM hourly_ticks
        WHERE house_id = ? AND item_id = ?
        ORDER BY ts DESC
        LIMIT ?
        """,
        (house_id, item_id, max(48, days * 24)),
    ).fetchall()
    hourly = [dict(r) for r in reversed(hourly)]

    daily = conn.execute(
        """
        SELECT day, open_c, high_c, low_c, close_c, avg_qty, ticks
        FROM daily_ohlc
        WHERE house_id = ? AND item_id = ?
        ORDER BY day DESC
        LIMIT ?
        """,
        (house_id, item_id, max(30, days)),
    ).fetchall()
    daily = [dict(r) for r in reversed(daily)]

    if not hourly:
        conn.close()
        raise HTTPException(status_code=404, detail="No price data for this item on this house.")

    latest = hourly[-1]
    now_ts = latest["ts"]
    last_24h = [h for h in hourly if h["ts"] >= now_ts - 86400] or hourly
    last_7d = [h for h in hourly if h["ts"] >= now_ts - 7 * 86400] or hourly
    last_14d = [h for h in hourly if h["ts"] >= now_ts - 14 * 86400] or hourly

    day_low = min(h["p5_copper"] for h in last_24h)
    day_high = max(h["p5_copper"] for h in last_24h)
    d14_low = min(h["p5_copper"] for h in last_14d)
    d14_high = max(h["p5_copper"] for h in last_14d)

    avg_7d_price = sum(h["p5_copper"] for h in last_7d) / len(last_7d)
    avg_7d_qty = sum(h["total_qty"] for h in last_7d) / len(last_7d)
    vs_7d_pct = round(((latest["p5_copper"] - avg_7d_price) / avg_7d_price * 100), 2) if avg_7d_price > 0 else 0.0
    supply_vs_7d_pct = round(((latest["total_qty"] - avg_7d_qty) / avg_7d_qty * 100), 1) if avg_7d_qty > 0 else 0.0

    day_open = last_24h[0]["p5_copper"]
    change_c = latest["p5_copper"] - day_open
    change_pct = round((change_c / day_open * 100), 2) if day_open > 0 else 0.0

    # Check if Master Sheet recipes use this item OR craft this item
    related_crafts = []
    this_recipe = None
    has_recipes = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='recipes'").fetchone()
    if has_recipes:
        prices = latest_price_map(conn, house_id)
        vendors = {r["name"].lower(): r["price_copper"] for r in conn.execute("SELECT name, price_copper FROM vendor_prices").fetchall()}
        name_to_id = {r["name"].strip().lower(): r["item_id"] for r in conn.execute("SELECT name, item_id FROM items").fetchall()}

        all_recs = conn.execute("SELECT * FROM recipes").fetchall()
        for rec in all_recs:
            if rec["item_id"] == item_id or rec["name"].lower() == name.lower():
                this_recipe = eval_recipe(rec, prices, vendors, name_to_id)
            else:
                regs = json.loads(rec["reagents_json"])
                if any(r.get("item_id") == item_id or r["name"].lower() == name.lower() for r in regs):
                    ev = eval_recipe(rec, prices, vendors, name_to_id)
                    related_crafts.append(ev)
        related_crafts.sort(key=lambda x: x["net_profit_c"], reverse=True)

    tsm_info = {"avg_sale_price": 0, "sold_per_day": 0.0, "sale_rate": 0.0}
    if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='tsm_region'").fetchone():
        tr = conn.execute(
            "SELECT avg_sale_price, sold_per_day, sale_rate FROM tsm_region WHERE item_id=? OR lower(name)=? LIMIT 1",
            (item_id, name.strip().lower()),
        ).fetchone()
        if tr:
            tsm_info = {"avg_sale_price": tr["avg_sale_price"] or 0, "sold_per_day": tr["sold_per_day"] or 0.0, "sale_rate": tr["sale_rate"] or 0.0}

    conn.close()
    return {
        "house_id": house_id,
        "house_name": HOUSES.get(house_id, f"House {house_id}"),
        "item_id": item_id,
        "name": name,
        "icon_url": icon_url,
        "quality": details["quality"],
        "item_class": details["item_class"],
        "subclass": details["subclass"],
        "latest": latest,
        "change_copper": change_c,
        "change_pct": change_pct,
        "day_low": day_low,
        "day_high": day_high,
        "d14_low": d14_low,
        "d14_high": d14_high,
        "avg_7d_copper": int(avg_7d_price),
        "vs_7d_pct": vs_7d_pct,
        "supply_vs_7d_pct": supply_vs_7d_pct,
        "hourly": hourly,
        "daily": daily,
        "this_recipe": this_recipe,
        "tsm": tsm_info,
        "related_crafts": related_crafts[:12],
    }


@app.get("/api/crafts/{house_id}")
def list_crafts(house_id: int, profession: str = "All"):
    conn = get_db()
    has_recipes = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='recipes'").fetchone()
    if not has_recipes:
        conn.close()
        return []

    prices = latest_price_map(conn, house_id)
    vendors = {r["name"].lower(): r["price_copper"] for r in conn.execute("SELECT name, price_copper FROM vendor_prices").fetchall()}
    items_rows = conn.execute("SELECT item_id, name, icon_url FROM items").fetchall()
    name_to_id = {r["name"].strip().lower(): r["item_id"] for r in items_rows}
    icon_map = {r["item_id"]: (None if r["icon_url"] == "NONE" else r["icon_url"]) for r in items_rows}
    tsm_by_id, tsm_by_name = {}, {}
    if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='tsm_region'").fetchone():
        for tr in conn.execute("SELECT item_id, name, sold_per_day, sale_rate, avg_sale_price FROM tsm_region"):
            d = {"sold_per_day": tr["sold_per_day"], "sale_rate": tr["sale_rate"], "avg_sale_price": tr["avg_sale_price"]}
            tsm_by_id[tr["item_id"]] = d
            if tr["name"]: tsm_by_name[tr["name"].strip().lower()] = d

    if profession and profession != "All":
        recs = conn.execute("SELECT * FROM recipes WHERE profession = ?", (profession,)).fetchall()
    else:
        recs = conn.execute("SELECT * FROM recipes").fetchall()

    results = []
    for rec in recs:
        ev = eval_recipe(rec, prices, vendors, name_to_id)
        ev["icon_url"] = icon_map.get(ev["item_id"])
        td = tsm_by_id.get(ev["item_id"]) or tsm_by_name.get((ev.get("name") or "").strip().lower()) or {}
        ev["sold_per_day"] = td.get("sold_per_day", 0.0)
        ev["sale_rate"] = td.get("sale_rate", 0.0)
        ev["avg_sale_price"] = td.get("avg_sale_price", 0)
        results.append(ev)

    conn.close()
    results.sort(key=lambda x: x["net_profit_c"], reverse=True)
    return results


@app.get("/api/enchants/{house_id}")
def list_enchants(house_id: int, raw: bool = False):
    conn = get_db()
    if not conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='enchants'").fetchone():
        conn.close()
        return []

    col = "min_copper" if raw else "p5_copper"
    rows = conn.execute(
        f"""
        SELECT t.item_id, t.{col} AS price_c
        FROM hourly_ticks t
        INNER JOIN (
            SELECT item_id, MAX(ts) AS max_ts
            FROM hourly_ticks WHERE house_id = ?
            GROUP BY item_id
        ) m ON t.item_id = m.item_id AND t.ts = m.max_ts
        WHERE t.house_id = ?
        """,
        (house_id, house_id),
    ).fetchall()
    prices = {r["item_id"]: r["price_c"] for r in rows if r["price_c"]}
    vendors = {r["name"].strip().lower(): r["price_copper"] for r in conn.execute("SELECT name, price_copper FROM vendor_prices").fetchall()}

    tsm_by_id, tsm_by_name = {}, {}
    if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='tsm_region'").fetchone():
        for tr in conn.execute("SELECT item_id, name, avg_sale_price FROM tsm_region").fetchall():
            if tr["avg_sale_price"]:
                if tr["item_id"]:
                    tsm_by_id[tr["item_id"]] = tr["avg_sale_price"]
                if tr["name"]:
                    tsm_by_name[tr["name"].strip().lower()] = tr["avg_sale_price"]

    items_rows = conn.execute("SELECT item_id, name, icon_url FROM items").fetchall()
    name_to_id = {r["name"].strip().lower(): r["item_id"] for r in items_rows}
    icon_map = {r["item_id"]: (None if r["icon_url"] == "NONE" else r["icon_url"]) for r in items_rows}
    ench_rows = conn.execute("SELECT name, slot, skill, reagents_json, note FROM enchants ORDER BY name").fetchall()
    conn.close()

    out = []
    for er in ench_rows:
        regs = json.loads(er["reagents_json"])
        total_c, missing, breakdown = 0, False, []
        for reg in regs:
            rname = reg["name"]
            qty = int(reg.get("qty", 1))
            rkey = rname.strip().lower()
            rid = reg.get("item_id") or name_to_id.get(rkey)
            unit_c = vendors.get(rkey)
            src = "Vendor"
            if unit_c is None:
                src = "Blizzard AH"
                unit_c = prices.get(rid) if rid else None
            if unit_c is None:
                tsm_c = tsm_by_id.get(rid) if rid else tsm_by_name.get(rkey)
                if tsm_c:
                    src = "TSM Avg"
                    unit_c = tsm_c
            if unit_c is None:
                missing = True
                unit_c = 0
            sub_c = unit_c * qty
            total_c += sub_c
            breakdown.append({
                "name": rname, "qty": qty, "item_id": rid, "icon_url": icon_map.get(rid),
                "unit_copper": unit_c, "subtotal_copper": sub_c, "source": src,
            })
        out.append({
            "name": er["name"], "slot": er["slot"], "skill": er["skill"],
            "note": er["note"], "total_cost_c": total_c, "missing_price": missing, "breakdown": breakdown,
        })
    return out



    conn = get_db()
    now = int(time.time())
    since = now - (max(1, min(days, 90)) * 86400)
    day_24h = now - 86400

    where = "WHERE v.ts >= ?"
    params: list = [since]
    if exclude_ip.strip():
        where += " AND v.ip != ?"
        params.append(exclude_ip.strip())

    totals = conn.execute(
        f"SELECT COUNT(*) AS hits, COUNT(DISTINCT v.ip) AS unique_ips FROM visit_logs v {where}",
        params,
    ).fetchone()

    active_24h = conn.execute(
        "SELECT COUNT(*) AS hits, COUNT(DISTINCT ip) AS unique_ips FROM visit_logs WHERE ts >= ?"
        + (" AND ip != ?" if exclude_ip.strip() else ""),
        ([day_24h, exclude_ip.strip()] if exclude_ip.strip() else [day_24h]),
    ).fetchone()

    # Calculate rolling 30-minute sessions per IP
    raw_events = conn.execute(
        f"SELECT v.ip, v.ts FROM visit_logs v {where} ORDER BY v.ip, v.ts ASC",
        params,
    ).fetchall()
    sessions = 0
    last_ip, last_ts = None, 0
    for ev in raw_events:
        if ev["ip"] != last_ip or (ev["ts"] - last_ts) > 1800:
            sessions += 1
        last_ip, last_ts = ev["ip"], ev["ts"]

    daily_series = conn.execute(
        f"""
        SELECT date(v.ts, 'unixepoch', 'localtime') AS day,
               COUNT(*) AS hits,
               COUNT(DISTINCT v.ip) AS unique_ips
        FROM visit_logs v {where}
        GROUP BY day ORDER BY day ASC
        """,
        params,
    ).fetchall()

    visitors = conn.execute(
        f"""
        SELECT v.ip,
               COUNT(*) AS hits,
               COUNT(DISTINCT date(v.ts, 'unixepoch', 'localtime')) AS active_days,
               MIN(v.ts) AS first_seen,
               MAX(v.ts) AS last_seen,
               MAX(v.user_agent) AS user_agent,
               COALESCE(g.country, v.cf_country, 'Local / Unknown') AS country,
               COALESCE(g.region, '') AS region,
               COALESCE(g.city, '') AS city,
               COALESCE(g.isp, '') AS isp
        FROM visit_logs v
        LEFT JOIN ip_geo g ON v.ip = g.ip
        {where}
        GROUP BY v.ip
        ORDER BY hits DESC
        LIMIT 100
        """,
        params,
    ).fetchall()

    geo_breakdown = conn.execute(
        f"""
        SELECT COALESCE(NULLIF(g.country, ''), NULLIF(v.cf_country, ''), 'Local / Unknown') AS country,
               COALESCE(NULLIF(g.city, ''), 'Unknown') AS city,
               COALESCE(g.region, '') AS region,
               COUNT(*) AS hits,
               COUNT(DISTINCT v.ip) AS unique_ips
        FROM visit_logs v
        LEFT JOIN ip_geo g ON v.ip = g.ip
        {where}
        GROUP BY country, city, region
        ORDER BY unique_ips DESC, hits DESC
        LIMIT 30
        """,
        params,
    ).fetchall()

    top_items = conn.execute(
        f"""
        SELECT v.item_id,
               COALESCE(i.name, 'Item #' || v.item_id) AS name,
               COUNT(*) AS views,
               COUNT(DISTINCT v.ip) AS unique_ips
        FROM visit_logs v
        LEFT JOIN items i ON v.item_id = i.item_id
        {where} AND v.item_id IS NOT NULL AND v.item_id > 0
        GROUP BY v.item_id
        ORDER BY views DESC
        LIMIT 15
        """,
        params,
    ).fetchall()

    top_paths = conn.execute(
        f"""
        SELECT v.path, COUNT(*) AS hits, COUNT(DISTINCT v.ip) AS unique_ips
        FROM visit_logs v {where}
        GROUP BY v.path
        ORDER BY hits DESC
        LIMIT 15
        """,
        params,
    ).fetchall()

    recent_logs = conn.execute(
        f"""
        SELECT v.ts, v.ip, v.path, v.query_str, v.house_id, v.item_id,
               COALESCE(g.city, '') AS city,
               COALESCE(g.country, v.cf_country, '') AS country
        FROM visit_logs v
        LEFT JOIN ip_geo g ON v.ip = g.ip
        {where}
        ORDER BY v.ts DESC
        LIMIT 40
        """,
        params,
    ).fetchall()

    conn.close()
    return {
        "days": days,
        "total_hits": totals["hits"],
        "unique_ips": totals["unique_ips"],
        "sessions": sessions,
        "hits_24h": active_24h["hits"],
        "unique_24h": active_24h["unique_ips"],
        "daily_series": [dict(r) for r in daily_series],
        "visitors": [dict(r) for r in visitors],
        "geo_breakdown": [dict(r) for r in geo_breakdown],
        "top_items": [dict(r) for r in top_items],
        "top_paths": [dict(r) for r in top_paths],
        "recent_logs": [dict(r) for r in recent_logs],
    }


@app.get("/api/stats")
def public_stats(days: int = Query(default=7, ge=1, le=30), limit: int = Query(default=10, ge=1, le=25)):
    now = int(time.time())
    since = now - (days * 86400)
    day_24h = now - 86400
    conn = get_db()
    totals = conn.execute(
        "SELECT COUNT(*) AS hits, COUNT(DISTINCT ip) AS unique_hits FROM visit_logs WHERE ts >= ?",
        (since,),
    ).fetchone()
    active_24h = conn.execute(
        "SELECT COUNT(*) AS hits, COUNT(DISTINCT ip) AS unique_hits FROM visit_logs WHERE ts >= ?",
        (day_24h,),
    ).fetchone()
    top_items = conn.execute(
        """
        SELECT v.item_id,
               COALESCE(i.name, 'Item #' || v.item_id) AS name,
               COUNT(*) AS item_hits,
               COUNT(DISTINCT v.ip) AS unique_hits
        FROM visit_logs v
        LEFT JOIN items i ON v.item_id = i.item_id
        WHERE v.ts >= ? AND v.item_id IS NOT NULL AND v.item_id > 0
        GROUP BY v.item_id
        ORDER BY item_hits DESC, unique_hits DESC
        LIMIT ?
        """,
        (since, limit),
    ).fetchall()
    conn.close()
    return {
        "privacy": "aggregate_hits_and_daily_hashed_unique_hits_only",
        "window_days": days,
        "hits": totals["hits"] if totals else 0,
        "unique_hits": totals["unique_hits"] if totals else 0,
        "hits_24h": active_24h["hits"] if active_24h else 0,
        "unique_hits_24h": active_24h["unique_hits"] if active_24h else 0,
        "top_items": [dict(r) for r in top_items],
    }


@app.get("/api/trending")
def trending_items(hours: int = Query(default=24, ge=1, le=168), limit: int = Query(default=15, ge=1, le=25)):
    import time
    cutoff = int(time.time()) - (hours * 3600)
    conn = get_db()
    rows = conn.execute(
        """
        SELECT v.item_id,
               COALESCE(i.name, 'Item #' || v.item_id) AS name,
               COUNT(*) AS views,
               COUNT(DISTINCT v.ip) AS unique_ips
        FROM visit_logs v
        LEFT JOIN items i ON v.item_id = i.item_id
        WHERE v.ts >= ? AND v.ip != '74.74.152.92' AND v.item_id IS NOT NULL AND v.item_id > 0
        GROUP BY v.item_id
        ORDER BY unique_ips DESC, views DESC
        LIMIT ?
        """,
        (cutoff, limit),
    ).fetchall()
    conn.close()
    return {
        "window_hours": hours,
        "items": [
            {
                "item_id": r["item_id"],
                "name": r["name"],
                "views": r["views"],
                "unique_ips": r["unique_ips"],
            }
            for r in rows
        ],
    }

try:
    import local_admin as _local_admin
    _local_admin.register(app, get_db)
except ImportError:
    pass
