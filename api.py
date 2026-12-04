from fastapi.responses import HTMLResponse
from fastapi.responses import RedirectResponse
#!/usr/bin/env python3
import json, os, sqlite3, time
import requests
from fastapi import FastAPI, Query, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from leveling import solve_leveling
import disenchant as _disenchant
from forever_data import not_in_forever_ids, forever_recipe_filter

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "foreverticker.db")
ENV_PATH = os.path.join(BASE_DIR, ".env")
STATIC_DIR = os.path.join(BASE_DIR, "static")

HOUSES = {
    113: "US PvP • Horde",
    110: "US PvP • Alliance",
    114: "US PvE • Horde",
    111: "US PvE • Alliance",
    124: "US RP-PvP • Horde",
    123: "US RP-PvP • Alliance",
    120: "US RP • Horde",
    119: "US RP • Alliance",
    10113: "EU PvP • Horde",
    10110: "EU PvP • Alliance",
    10114: "EU PvE • Horde",
    10111: "EU PvE • Alliance",
    10124: "EU RP-PvP • Horde",
    10123: "EU RP-PvP • Alliance",
    10120: "EU RP • Horde",
    10119: "EU RP • Alliance",
    20113: "KR PvP • Horde",
    20110: "KR PvP • Alliance",
    20114: "KR PvE • Horde",
    20111: "KR PvE • Alliance",
    30113: "TW PvP • Horde",
    30110: "TW PvP • Alliance",
    30114: "TW PvE • Horde",
    30111: "TW PvE • Alliance",
}



def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def house_region(house_id: int) -> str:
    return {0: "us", 1: "eu", 2: "kr", 3: "tw"}.get(house_id // 10000, "us")

app = FastAPI(title="ForeverTicker API")


@app.middleware("http")
async def add_no_cache_headers(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response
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

@app.get("/", response_class=HTMLResponse)
def serve_index():
    index_path = os.path.join(STATIC_DIR, "index.html")
    if not os.path.isfile(index_path):
        raise HTTPException(status_code=404, detail="index.html not found.")
    with open(index_path, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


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


def _cache_write(conn, sql: str, params: tuple) -> None:
    """Best-effort cache write: a busy DB (collector/backfill holding the lock) must never break a page."""
    try:
        conn.execute(sql, params)
        conn.commit()
    except sqlite3.OperationalError:
        conn.rollback()


def get_or_fetch_icon(conn, item_id: int) -> str | None:
    row = conn.execute("SELECT icon_url FROM items WHERE item_id = ?", (item_id,)).fetchone()
    cached = row["icon_url"] if row else None
    stale = bool(cached) and cached.startswith("http") and "/forever-" not in cached  # non-Forever render path
    if cached and not stale:
        return None if cached == "NONE" else cached
    if _bnet_backoff_active(("icon", item_id)):
        return cached if stale else None

    token = get_bnet_token()
    if not token:
        return cached if stale else None

    region = os.environ.get("BNET_REGION", "us")
    url = f"https://{region}.api.blizzard.com/data/wow/media/item/{item_id}?namespace=static-forever-{region}&locale=en_US"
    try:
        r = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=6)
        assets = (r.json() or {}).get("assets", []) if r.status_code == 200 else None
    except (requests.RequestException, ValueError, AttributeError):
        _bnet_backoff(("icon", item_id))
        return cached if stale else None
    if r.status_code == 200 and isinstance(assets, list):
        for a in assets:
            if isinstance(a, dict) and a.get("key") == "icon" and a.get("value"):
                _cache_write(conn, "UPDATE items SET icon_url = ? WHERE item_id = ?", (a["value"], item_id))
                return a["value"]
        # 200 with no icon asset: a definitive "no icon"
        _cache_write(conn, "UPDATE items SET icon_url = 'NONE' WHERE item_id = ?", (item_id,))
    elif r.status_code == 404:
        _cache_write(conn, "UPDATE items SET icon_url = 'NONE' WHERE item_id = ?", (item_id,))
    else:
        _bnet_backoff(("icon", item_id))  # 429/5xx/odd body: transient, retry later — never persist 'NONE'
        return cached if stale else None
    return None


# Short in-memory negative cache so a Blizzard outage doesn't add network timeouts to every page load.
_BNET_BACKOFF_S = 600
_BNET_BACKOFF: dict = {}

def _bnet_backoff(key) -> None:
    import time as _t
    _BNET_BACKOFF[key] = _t.time() + _BNET_BACKOFF_S

def _bnet_backoff_active(key) -> bool:
    import time as _t
    until = _BNET_BACKOFF.get(key)
    if until is None:
        return False
    if _t.time() >= until:
        _BNET_BACKOFF.pop(key, None)
        return False
    return True


_BNET_TOKEN_CACHE = {"token": None, "expires_at": 0}

def _load_dotenv_if_present():
    from pathlib import Path as _Path
    env_path = _Path("/root/foreverticker/.env")
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

def get_bnet_token():
    import time as _t
    now = _t.time()
    if _BNET_TOKEN_CACHE["token"] and now < _BNET_TOKEN_CACHE["expires_at"] - 60:
        return _BNET_TOKEN_CACHE["token"]
    _load_dotenv_if_present()
    if _bnet_backoff_active("token"):
        return None
    cid = os.environ.get("BNET_CLIENT_ID") or os.environ.get("BLIZZARD_CLIENT_ID") or ""
    csec = os.environ.get("BNET_CLIENT_SECRET") or os.environ.get("BLIZZARD_CLIENT_SECRET") or ""
    if not cid or not csec:
        return None
    try:
        r = requests.post(
            "https://oauth.battle.net/token",
            auth=(cid, csec),
            data={"grant_type": "client_credentials"},
            timeout=10,
        )
        if r.status_code == 200:
            body = r.json()
            tok = body.get("access_token")
            exp = int(body.get("expires_in") or 3600)
            if tok:
                _BNET_TOKEN_CACHE["token"] = tok
                _BNET_TOKEN_CACHE["expires_at"] = now + exp
                return tok
    except Exception:
        pass
    _bnet_backoff("token")  # credentials present but OAuth failed: don't retry on every request
    return None

def fetch_bnet_item_meta(item_id: int) -> dict | None:
    """Blizzard Game Data item lookup -> normalized meta, or None if unavailable (never cache a guess)."""
    token = get_bnet_token()
    if not token:
        return None
    region = os.environ.get("BNET_REGION", "us")
    headers = {"Authorization": f"Bearer {token}"}
    not_found = 0
    # WoW Forever only. Classic (static-classic1x) differs in quality/class for some items (e.g. Bronze Axe is
    # Common there, Uncommon in Forever) and retail (static-us) uses squished item levels.
    namespaces = (f"static-forever-{region}",)
    for ns in namespaces:
        url = f"https://{region}.api.blizzard.com/data/wow/item/{item_id}?namespace={ns}&locale=en_US"
        try:
            r = requests.get(url, headers=headers, timeout=6)
        except requests.RequestException:
            continue
        if r.status_code == 404:
            not_found += 1
            continue
        if r.status_code != 200:
            continue
        try:  # a 200 with an HTML/empty/non-object body (proxy/maintenance page) is "unavailable", not a crash
            data = r.json()
            c_name = (data.get("item_class") or {}).get("name") or ""
            s_name = (data.get("item_subclass") or {}).get("name") or ""
            if s_name.lower() == c_name.lower():
                s_name = ""
            return {
                "quality": (data.get("quality") or {}).get("name") or "Common",
                "quality_type": (data.get("quality") or {}).get("type") or "",
                "item_class": c_name,
                "subclass": s_name,
                "class_id": (data.get("item_class") or {}).get("id"),
                "inventory_type": (data.get("inventory_type") or {}).get("type") or "",
                "ilvl": int(data.get("level") or 0),
                "required_level": int(data.get("required_level") or 0),
                "src": "bnet_forever",
            }
        except (ValueError, AttributeError, TypeError):
            continue
    if not_found == len(namespaces):
        return {"quality": "Common", "item_class": "Item", "subclass": "", "src": "forever_404"}
    return None


def get_item_details(conn, item_id: int) -> dict:
    cols = [r[1] for r in conn.execute("PRAGMA table_info(items)").fetchall()]
    if "meta_json" not in cols:
        conn.execute("ALTER TABLE items ADD COLUMN meta_json TEXT")
        conn.commit()

    row = conn.execute("SELECT name, icon_url, meta_json FROM items WHERE item_id = ?", (item_id,)).fetchone()
    name = row["name"] if row and row["name"] else f"Item #{item_id}"
    icon_url = get_or_fetch_icon(conn, item_id)

    cached = {}
    if row and row["meta_json"]:
        try:
            cached = json.loads(row["meta_json"]) or {}
        except Exception:
            cached = {}
        if not isinstance(cached, dict):
            cached = {}
    # Only meta fetched from the Forever namespace is trusted; older rows (no src, or Classic "bnet") are refetched.
    if cached.get("src") in ("bnet_forever", "forever_404"):
        return {"name": name, "icon_url": icon_url, **cached}

    meta = None if _bnet_backoff_active(("meta", item_id)) else fetch_bnet_item_meta(item_id)
    if meta is None:
        _bnet_backoff(("meta", item_id))
        # Blizzard unreachable / no credentials: serve the old cache or a placeholder, but don't persist it.
        fallback = cached or {"quality": "Common", "item_class": "Item", "subclass": ""}
        return {"name": name, "icon_url": icon_url, **fallback}
    if row:
        _cache_write(conn, "UPDATE items SET meta_json = ? WHERE item_id = ?", (json.dumps(meta), item_id))
    return {"name": name, "icon_url": icon_url, **meta}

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

        _in_forever = forever_recipe_filter(conn)
        all_recs = [r for r in conn.execute("SELECT * FROM recipes").fetchall() if _in_forever(r)]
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

    try:
        disenchant_info = item_disenchant_block(
            conn, house_id, item_id, details, buy_c=int(latest["p5_copper"] or 0),
            # A recipe with an unpriced reagent understates craft cost (eval_recipe counts it as 0) — skip it.
            craft_c=int((this_recipe or {}).get("craft_cost_c") or 0)
            if this_recipe and this_recipe.get("status") != "NO DATA" else 0,
        )
    except Exception as e:  # never let DE math break the price screen
        disenchant_info = {"can_de": False, "reason": f"DE estimate unavailable ({type(e).__name__})"}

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
        "ilvl": details.get("ilvl"),
        "disenchant": disenchant_info,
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
    _in_forever = forever_recipe_filter(conn)  # not craftable in WoW Forever (e.g. Season of Discovery)
    recs = [r for r in recs if _in_forever(r)]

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

@app.get("/api/leveling/{house_id}/{profession}")
def get_leveling_route(
    house_id: int,
    profession: str,
    start: int = Query(1, ge=1, le=300),
    target: int = Query(300, ge=1, le=300),
    max_overpay_pct: float = Query(25.0),
    baseline: str = Query("realm"),
    rng_buffer_pct: float = Query(15.0),
    mode: str = Query("cheapest"),
):
    conn = get_db()
    try:
        return solve_leveling(
            conn=conn,
            house_id=house_id,
            region=house_region(house_id),
            profession=profession,
            start=start,
            target=target,
            max_overpay_pct=max_overpay_pct,
            baseline=baseline,
            rng_buffer_pct=rng_buffer_pct,
            mode=mode,
        )
    finally:
        conn.close()

def de_mat_prices(conn, house_id: int, item_ids) -> dict[int, tuple[int, int]]:
    """{mat_id: (latest clean-floor p5, 7-day average p5)} on this house; (0, 0) when no ticks."""
    out: dict[int, tuple[int, int]] = {}
    for iid in item_ids:
        last = conn.execute(
            "SELECT ts, p5_copper FROM hourly_ticks WHERE house_id = ? AND item_id = ? ORDER BY ts DESC LIMIT 1",
            (house_id, iid),
        ).fetchone()
        if not last:
            out[iid] = (0, 0)
            continue
        avg = conn.execute(
            "SELECT AVG(p5_copper) FROM hourly_ticks WHERE house_id = ? AND item_id = ? AND ts >= ?",
            (house_id, iid, last["ts"] - 7 * 86400),
        ).fetchone()[0]
        out[iid] = (int(last["p5_copper"] or 0), int(avg or 0))
    return out


def item_disenchant_block(conn, house_id: int, item_id: int, details: dict, buy_c: int,
                          craft_c: int = 0, batch: int = _disenchant.MIN_BATCH) -> dict:
    kind, reason = _disenchant.classify(details)
    if not kind:
        return {"can_de": False, "reason": reason, "ilvl": details.get("ilvl") or None}
    _disenchant.refresh_observations(conn)
    prices = de_mat_prices(conn, house_id, _disenchant.model_mat_ids(kind, int(details["ilvl"])))
    res = _disenchant.evaluate(kind, int(details["ilvl"]), prices, batch=batch, cost_per_item_c=buy_c)
    res["can_de"] = True
    res["cost_basis"] = "buy"
    if craft_c > 0:
        crafted = _disenchant.evaluate(kind, int(details["ilvl"]), prices, batch=batch, cost_per_item_c=craft_c)
        res["craft"] = {k: crafted[k] for k in ("cost_per_item_c", "batch_cost_c", "batch_net_ev_c",
                                                 "batch_net_p10_c", "batch_net_p90_c", "batch_safe_net_c", "prob_profit")}
    return res


@app.get("/api/disenchant/{house_id}/item/{item_id}")
def get_item_disenchant(house_id: int, item_id: int, batch: int = Query(10, ge=10, le=1000),
                        cost_c: int | None = Query(None, ge=0)):
    conn = get_db()
    try:
        details = get_item_details(conn, item_id)
        last = conn.execute(
            "SELECT p5_copper FROM hourly_ticks WHERE house_id = ? AND item_id = ? ORDER BY ts DESC LIMIT 1",
            (house_id, item_id),
        ).fetchone()
        buy_c = cost_c if cost_c is not None else int(last["p5_copper"]) if last else 0
        return item_disenchant_block(conn, house_id, item_id, details, buy_c, batch=batch)
    finally:
        conn.close()


@app.get("/api/disenchant/{house_id}/calc")
def get_disenchant_calc(house_id: int, kind: str = Query("armor"), ilvl: int = Query(60, ge=1, le=88),
                        batch: int = Query(25, ge=10, le=1000), cost_c: int = Query(0, ge=0)):
    if kind not in _disenchant.KINDS:
        raise HTTPException(status_code=400, detail="kind must be armor, weapon, rare or epic")
    band = _disenchant.find_band(kind, ilvl)
    if not band:
        raise HTTPException(status_code=400, detail=f"No DE table row for {kind} iLvl {ilvl}")
    conn = get_db()
    try:
        _disenchant.refresh_observations(conn)
        prices = de_mat_prices(conn, house_id, _disenchant.model_mat_ids(kind, ilvl))
    finally:
        conn.close()
    res = _disenchant.evaluate(kind, ilvl, prices, batch=batch, cost_per_item_c=cost_c)
    res["can_de"] = True
    return res


@app.get("/api/disenchant/table")
def get_disenchant_table():
    """DE probability/quantity tables (provisional Classic 1.12 odds for Forever; shared with the leveling solver)."""
    conn = get_db()
    try:
        _disenchant.refresh_observations(conn)
    finally:
        conn.close()
    return _disenchant.table_json()


@app.get("/api/disenchant/observed")
def get_disenchant_observed():
    """Transparency: how many logged WoW Forever DE results back each band, and their blend weight."""
    conn = get_db()
    try:
        _disenchant.refresh_observations(conn)
    finally:
        conn.close()
    return _disenchant.observations_json()

@app.get("/api/companion/version")
def companion_version():
    import hashlib
    exe_path = os.path.join(BASE_DIR, "addon", "ForeverTicker.exe")
    if not os.path.isfile(exe_path):
        raise HTTPException(status_code=404, detail="Companion binary not found.")
    st = os.stat(exe_path)
    h = hashlib.sha256()
    with open(exe_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    version = "unknown"
    try:  # single source of truth: CompanionVersion in the companion source (same as /api/addon/info)
        import re as _re
        with open(os.path.join(BASE_DIR, "addon", "ForeverTickerApp.cs"), "r", encoding="utf-8", errors="replace") as f:
            m = _re.search(r'CompanionVersion\s*=\s*"([^"]+)"', f.read())
            if m:
                version = m.group(1)
    except OSError:
        pass
    return {"version": version, "sha256": h.hexdigest(), "size": st.st_size, "updated_at": int(st.st_mtime), "download_url": "/api/companion/exe"}

@app.get("/api/companion/exe")
def download_companion_exe():
    exe_path = os.path.join(BASE_DIR, "addon", "ForeverTicker.exe")
    if not os.path.isfile(exe_path):
        raise HTTPException(status_code=404, detail="Companion binary not found.")
    return FileResponse(exe_path, media_type="application/octet-stream", filename="ForeverTicker.exe")



# --- Addon Leveling Export Helper ---
ADDON_PROFESSIONS = [
    "Alchemy", "Blacksmithing", "Cooking", "Enchanting",
    "Engineering", "First Aid", "Leatherworking", "Tailoring",
]

def _lua_str(val):
    s = "" if val is None else str(val)
    s = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", "")
    return f'"{s}"'

def _format_leveling_map(conn, house_id: int, reg: str, mode: str) -> str:
    entries = []
    for prof in ADDON_PROFESSIONS:
        try:
            res = solve_leveling(conn, house_id, reg, prof, mode=mode)
        except Exception:
            res = None
        if not res:
            continue

        raw_c = int(res.get("total_raw_c") or 0)
        rec_c = int(res.get("total_recovery_c") or 0) if mode == "smart" else 0
        net_c = int(res.get("total_live_c") if mode == "smart" else raw_c)
        roi_pct = float(res.get("roi_pct") or 0.0) if mode == "smart" else 0.0

        b_lines = []
        for b in res.get("brackets") or []:
            s_from = int(b.get("from_skill") or 0)
            s_to = int(b.get("to_skill") or 0)
            r_name = b.get("recipe_name") or b.get("name") or b.get("pattern_name") or ""
            crafts_cnt = int(b.get("est_crafts") or 0)
            p_src = b.get("pattern_source") or "Trainer"
            cost_c = int(b.get("est_live_c") if mode == "smart" else (b.get("est_raw_c") or 0))
            b_rec_c = int(b.get("est_recovery_c") or 0) if mode == "smart" else 0
            rec_tag = b.get("recovery_tag") or ""
            raw_bc = int(b.get("est_raw_c") or 0)
            b_lines.append(
                f"      {{ {s_from}, {s_to}, {_lua_str(r_name)}, {crafts_cnt}, "
                f"{_lua_str(p_src)}, {cost_c}, {b_rec_c}, {_lua_str(rec_tag)}, {raw_bc} }},"
            )

        brackets_lua = "\n".join(b_lines)
        entries.append(
            f'    [{_lua_str(prof)}] = {{ raw_c = {raw_c}, rec_c = {rec_c}, '
            f'total_c = {net_c}, roi_pct = {roi_pct:.1f}, brackets = {{\n{brackets_lua}\n    }} }},'
        )
    return "{\n" + "\n".join(entries) + "\n  }"


# --- Addon Data.lua feed: built at most once per house per _FEED_TTL_S ---
# Every companion downloads this (~1.3 MB, ~2 s to build) on each sync. Building per request would cap the
# server at ~0.5 feeds/s, so the built bytes (plain + gzip) are cached and rebuilt by one thread at a time.
_FEED_TTL_S = 300          # collector runs every 5 min; companions sync every 15-60 min
_FEED_CACHE: dict = {}     # house_id -> (built_at, raw_bytes, gzip_bytes, etag)
_FEED_LOCKS: dict = {}
_FEED_LOCKS_GUARD = threading.Lock()


def _addon_feed_bytes(house_id: int):
    import gzip as _gzip, hashlib as _h
    now = time.time()
    hit = _FEED_CACHE.get(house_id)
    if hit and now - hit[0] < _FEED_TTL_S:
        return hit
    with _FEED_LOCKS_GUARD:
        lock = _FEED_LOCKS.setdefault(house_id, threading.Lock())
    with lock:
        hit = _FEED_CACHE.get(house_id)
        if hit and time.time() - hit[0] < _FEED_TTL_S:
            return hit  # another request rebuilt it while we waited
        raw = _build_addon_lua(house_id).encode("utf-8")
        entry = (time.time(), raw, _gzip.compress(raw, 6), '"ft-' + _h.sha256(raw).hexdigest()[:20] + '"')
        _FEED_CACHE[house_id] = entry
        return entry


@app.get("/api/addon/{house_id}.lua")
def api_addon_lua(house_id: int, request: Request):
    if house_id not in HOUSES:
        raise HTTPException(status_code=404, detail="Unknown house_id")
    _built, raw, gz, etag = _addon_feed_bytes(house_id)
    conn = get_db()
    try:
        _cache_write(conn, """
            INSERT INTO addon_downloads (day, kind, house_id, count) VALUES (?, 'data_lua', ?, 1)
            ON CONFLICT(day, kind, house_id) DO UPDATE SET count = count + 1
        """, (time.strftime("%Y-%m-%d", time.gmtime()), house_id))
    finally:
        conn.close()
    hdrs = {"ETag": etag, "Vary": "Accept-Encoding"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=hdrs)
    if "gzip" in (request.headers.get("accept-encoding") or "").lower():
        return Response(content=gz, media_type="text/plain; charset=utf-8", headers={**hdrs, "Content-Encoding": "gzip"})
    return Response(content=raw, media_type="text/plain; charset=utf-8", headers=hdrs)


def _build_addon_lua(house_id: int) -> str:
    conn = get_db()
    try:
        cur = conn.cursor()
        rows = cur.execute(
            """
            SELECT item_id, min_copper, p5_copper, total_qty, ts
            FROM hourly_ticks
            WHERE house_id = ?
              AND (item_id, ts) IN (
                  SELECT item_id, MAX(ts) FROM hourly_ticks WHERE house_id = ? GROUP BY item_id
              )
            ORDER BY item_id
            """,
            (house_id, house_id),
        ).fetchall()

        realm_rows = cur.execute(
            "SELECT item_id, market_value, min_buyout, recent, historical FROM tsm_realm WHERE house_id = ?",
            (house_id,),
        ).fetchall()
        realm_map = {r["item_id"]: r for r in realm_rows}

        reg = house_region(house_id)
        reg_rows = cur.execute(
            "SELECT item_id, market_value, historical, avg_sale_price, sale_rate, sold_per_day FROM tsm_region WHERE region = ?",
            (reg,),
        ).fetchall()
        reg_map = {r["item_id"]: r for r in reg_rows}

        now_ts = int(time.time())
        lines = [
            f"-- ForeverTicker market data for house {house_id} ({HOUSES[house_id]})",
            f"ForeverTickerData = {{ houseId = {house_id}, updatedAt = {now_ts}, updated = {now_ts}, items = {{",
        ]
        all_ids = sorted({r["item_id"] for r in rows} | set(realm_map.keys()) | set(reg_map.keys()))
        tick_map = {r["item_id"]: r for r in rows}
        for iid in all_ids:
            t = tick_map.get(iid)
            rm = realm_map.get(iid)
            rg = reg_map.get(iid)
            min_c = t["min_copper"] if t else (rm["min_buyout"] if rm and rm["min_buyout"] else 0)
            p5_c = t["p5_copper"] if t else (rm["market_value"] if rm and rm["market_value"] else min_c)
            qty = t["total_qty"] if t else 0
            ts = t["ts"] if t else now_ts
            rm_mv = rm["market_value"] if rm else 0
            rm_hist = rm["historical"] if rm else 0
            rg_mv = rg["market_value"] if rg else 0
            rg_hist = rg["historical"] if rg else 0
            rg_rate = rg["sale_rate"] if rg and rg["sale_rate"] is not None else 0.0
            rg_spd = rg["sold_per_day"] if rg and rg["sold_per_day"] is not None else 0.0
            lines.append(
                f"  [{iid}] = {{ min={min_c}, p5={p5_c}, qty={qty}, ts={ts}, "
                f"rm_mv={rm_mv}, rm_hist={rm_hist}, rg_mv={rg_mv}, rg_hist={rg_hist}, "
                f"rg_rate={rg_rate:.4f}, rg_spd={rg_spd:.2f} }},"
            )
        lines.append("},")
        # --- Export crafts & craft_reagents for FT Craft Cost / Net Profit / Shift Mats ---
        item_price_map = {}
        for iid in all_ids:
            tk = tick_map.get(iid)
            rm = realm_map.get(iid)
            rg = reg_map.get(iid)
            p5_v = (tk["p5_copper"] or 0) if tk else 0
            mn_v = (tk["min_copper"] or 0) if tk else 0
            rm_v = (rm["market_value"] or 0) if rm else 0
            rg_v = (rg["market_value"] or 0) if rg else 0
            best_v = p5_v or mn_v or rm_v or rg_v
            if best_v > 0:
                item_price_map[iid] = best_v

        vendor_by_name = {
            r["name"].lower(): int(r["price_copper"])
            for r in cur.execute("SELECT name, price_copper FROM vendor_prices WHERE price_copper > 0").fetchall()
            if r["name"]
        }

        reag_by_rec = {}
        for rr in cur.execute("SELECT recipe_id, reagent_name, reagent_item_id, qty FROM recipe_reagents").fetchall():
            reag_by_rec.setdefault(rr["recipe_id"], []).append(rr)

        crafts_lines = []
        reag_lines = []
        _gone = not_in_forever_ids(cur.connection)
        seen_craft_out = set(_gone)  # pre-seeded: skip outputs not in WoW Forever
        for rec in cur.execute(
            "SELECT recipe_id, output_item_id, yield_qty FROM master_recipes WHERE output_item_id > 0"
        ).fetchall():
            out_id = int(rec["output_item_id"])
            if out_id in seen_craft_out:
                continue
            rlist = reag_by_rec.get(rec["recipe_id"])
            if not rlist:
                continue
            if any(int(rr["reagent_item_id"] or 0) in _gone for rr in rlist):
                continue  # needs a reagent that doesn't exist in WoW Forever
            seen_craft_out.add(out_id)
            yld = max(1, int(rec["yield_qty"] or 1))
            total_cost = 0
            partial = 0
            r_entries = []
            for rr in rlist:
                r_id = int(rr["reagent_item_id"] or 0)
                r_qty = max(1, int(rr["qty"] or 1))
                r_name = (rr["reagent_name"] or "").lower()
                v_cost = vendor_by_name.get(r_name, 0)
                ah_cost = item_price_map.get(r_id, 0)
                if v_cost > 0 and ah_cost > 0:
                    u_cost = min(v_cost, ah_cost)
                else:
                    u_cost = v_cost or ah_cost
                if u_cost > 0:
                    total_cost += u_cost * r_qty
                else:
                    partial = 1
                if r_id > 0:
                    r_entries.append(f"{{{r_id},{r_qty},{u_cost}}}")
            if total_cost > 0:
                sell_unit = item_price_map.get(out_id, 0)
                if sell_unit > 0:
                    net_rev = int(sell_unit * yld * 0.95)
                    profit = net_rev - total_cost
                    roi = int(round((profit / total_cost) * 100))
                    crafts_lines.append(f"  [{out_id}] = {{{total_cost},{profit},{roi},{yld},0,{partial}}},")
                else:
                    crafts_lines.append(f"  [{out_id}] = {{{total_cost},nil,nil,{yld},0,{partial}}},")
                if r_entries:
                    reag_lines.append(f"  [{out_id}] = {{{','.join(r_entries)}}},")

        lines.append("  crafts = {")
        lines.extend(crafts_lines)
        lines.append("  },")
        lines.append("  craft_reagents = {")
        lines.extend(reag_lines)
        lines.append("  },")
        lines.append("  crowd = {")
        crowd_rows = cur.execute(
            """
            SELECT item_id,
                   AVG(CASE WHEN received_at >= ? THEN p5_c END) AS avg_p5_24h,
                   AVG(CASE WHEN received_at >= ? THEN min_c END) AS avg_min_24h,
                   SUM(CASE WHEN received_at >= ? THEN qty ELSE 0 END) AS qty_24h,
                   AVG(CASE WHEN received_at >= ? THEN p5_c END) AS avg_3d,
                   AVG(CASE WHEN received_at >= ? THEN p5_c END) AS avg_7d,
                   AVG(p5_c) AS avg_30d,
                   MAX(received_at) AS last_ts
            FROM crowd_scans
            WHERE house_id = ? AND received_at >= ?
            GROUP BY item_id
            """,
            (now_ts - 86400, now_ts - 86400, now_ts - 86400, now_ts - 3 * 86400, now_ts - 7 * 86400, house_id, now_ts - 30 * 86400),
        ).fetchall()
        for cr in crowd_rows:
            c_id = int(cr["item_id"])
            c_24 = int(round(cr["avg_p5_24h"] or 0))
            c_3 = int(round(cr["avg_3d"] or 0))
            c_7 = int(round(cr["avg_7d"] or 0))
            c_30 = int(round(cr["avg_30d"] or 0))
            c_qty = int(cr["qty_24h"] or 0)
            c_ts = int(cr["last_ts"] or 0)
            lines.append(f"    [{c_id}] = {{ 0, 0, {c_qty}, {c_24}, {c_3}, {c_7}, {c_30}, 0, 0, {c_ts} }},")
        lines.append("  },")
        lines.append("  leveling = " + _format_leveling_map(conn, house_id, reg, "cheapest") + ",")
        lines.append("  leveling_smart = " + _format_leveling_map(conn, house_id, reg, "smart") + ",")
        lines.append("}")
        return "\n".join(lines) + "\n"
    finally:
        conn.close()


@app.get("/api/addon/file/{filename}")
def api_addon_file(filename: str):
    allowed = {
        "ForeverTicker.toc": ("ForeverTicker.toc", "text/plain; charset=utf-8"),
        "Core.lua": ("Core.lua", "text/plain; charset=utf-8"),
        "icon.tga": ("icon.tga", "application/octet-stream"),
    }
    if filename not in allowed:
        raise HTTPException(status_code=404, detail="Addon file not allowed")
    disk_name, mime = allowed[filename]
    fpath = os.path.join(BASE_DIR, "addon", disk_name)
    if not os.path.isfile(fpath):
        raise HTTPException(status_code=404, detail="Addon file missing")
    return FileResponse(fpath, media_type=mime, filename=disk_name)



_CROWD_RATE_BUCKETS = {}
_CROWD_MAX_BYTES = 2 * 1024 * 1024
_CROWD_MAX_UPLOADS_PER_HOUR = 10
_CROWD_MAX_ROWS = 20000
_CROWD_MAX_COPPER = 50000000  # 5,000g sanity ceiling per unit

def _check_crowd_rate_limit(client_ip: str, now_ts: int):
    window = now_ts // 3600
    if len(_CROWD_RATE_BUCKETS) > 10000:
        stale = [k for k, v in _CROWD_RATE_BUCKETS.items() if v[0] < window]
        for k in stale:
            _CROWD_RATE_BUCKETS.pop(k, None)
    cur_win, count = _CROWD_RATE_BUCKETS.get(client_ip, (window, 0))
    if cur_win != window:
        cur_win, count = window, 0
    if count >= _CROWD_MAX_UPLOADS_PER_HOUR:
        raise HTTPException(status_code=429, detail="Crowd upload rate limit exceeded (max 10/hour)")
    _CROWD_RATE_BUCKETS[client_ip] = (cur_win, count + 1)

_CROWD_MAX_DE_ROWS = 1000
_DE_MAT_IDS = set(_disenchant.ALL_MAT_IDS)
_CROWD_SALT = {"day": -1, "salt": b""}


def _crowd_contrib_hash(client_ip: str, house_id: int, now_ts: int) -> str:
    """Anonymous per-day contributor id. The salt is random, kept only in RAM and rotated daily, so the hash
    can't be brute-forced back to an IP (an unsalted sha256 over the IPv4 space can)."""
    import hashlib, secrets
    day = now_ts // 86400
    if _CROWD_SALT["day"] != day:
        _CROWD_SALT["day"], _CROWD_SALT["salt"] = day, secrets.token_bytes(32)
    return hashlib.sha256(_CROWD_SALT["salt"] + f"{client_ip}:{house_id}".encode("utf-8")).hexdigest()[:24]


def _init_de_schema() -> None:
    conn = get_db()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS crowd_de_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                house_id INTEGER NOT NULL,
                src_item_id INTEGER NOT NULL,
                results TEXT NOT NULL,          -- JSON [[mat_item_id, qty], ...] (enchanting mats only)
                cast_ts INTEGER NOT NULL,
                received_at INTEGER NOT NULL,
                contrib_hash TEXT NOT NULL,      -- salted, daily-rotating; never an IP
                dedupe_key TEXT NOT NULL UNIQUE
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_crowd_de_src ON crowd_de_events(src_item_id)")
        conn.commit()
    finally:
        conn.close()


_init_de_schema()


def _parse_de_row(row, now_ts: int):
    """[cast_ts, src_item_id, mat1, qty1, (mat2, qty2, mat3, qty3)] -> (ts, src, [(mat, qty)]) or None."""
    if not isinstance(row, (list, tuple)) or len(row) < 4 or len(row) > 8 or len(row) % 2:
        return None
    try:
        vals = [int(v) for v in row]
    except (TypeError, ValueError):
        return None
    ts, src = vals[0], vals[1]
    if src <= 0 or ts > now_ts + 300 or ts < now_ts - 30 * 86400:
        return None
    pairs = []
    for i in range(2, len(vals), 2):
        mat, qty = vals[i], vals[i + 1]
        if mat not in _DE_MAT_IDS or not 1 <= qty <= 12:
            return None   # anything but known enchanting mats means this wasn't a disenchant: drop the event
        pairs.append((mat, qty))
    return ts, src, sorted(pairs)


def _prefetch_item_meta_async(item_ids) -> None:
    """Fetch Forever meta for newly seen DE source items in the background so they can be classified."""
    ids = list(item_ids)[:50]
    if not ids:
        return

    def run():
        c = get_db()
        try:
            for iid in ids:
                try:
                    get_item_details(c, iid)
                except Exception:
                    pass
        finally:
            c.close()

    threading.Thread(target=run, daemon=True).start()


@app.post("/api/crowd/upload")
async def api_crowd_upload(request: Request):
    import hashlib
    raw_body = await request.body()
    if len(raw_body) > _CROWD_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Payload exceeds 2 MB limit")
    try:
        import json as _json
        payload = _json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    house_id = int(payload.get("house_id") or 0)
    if house_id not in HOUSES:
        raise HTTPException(status_code=400, detail="Invalid or missing house_id")

    now_ts = int(time.time())
    client_ip = (request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for") or (request.client.host if request.client else "unknown")).split(",")[0].strip()
    _check_crowd_rate_limit(client_ip, now_ts)

    scan_ts = int(payload.get("scan_ts") or now_ts)
    if scan_ts > now_ts + 300 or scan_ts < now_ts - 86400 * 7:
        scan_ts = now_ts

    scans = (payload.get("scans") or [])[:_CROWD_MAX_ROWS]
    trades = (payload.get("trades") or [])[:_CROWD_MAX_ROWS]
    disenchants = (payload.get("disenchants") or [])[:_CROWD_MAX_DE_ROWS]
    contrib_hash = _crowd_contrib_hash(client_ip, house_id, now_ts)

    conn = get_db()
    try:
        cur = conn.cursor()
        inserted_scans = 0
        for row in scans:
            if not isinstance(row, (list, tuple)) or len(row) < 4:
                continue
            item_id, min_c, p5_c, qty = int(row[0]), int(row[1]), int(row[2]), int(row[3])
            if item_id <= 0 or qty <= 0 or qty > 100000 or min_c <= 0 or min_c > _CROWD_MAX_COPPER or p5_c <= 0 or p5_c > _CROWD_MAX_COPPER:
                continue
            cur.execute(
                """
                INSERT INTO crowd_scans (house_id, item_id, min_c, p5_c, qty, scanned_at, received_at, contrib_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (house_id, item_id, min_c, p5_c, qty, scan_ts, now_ts, contrib_hash),
            )
            inserted_scans += 1

        inserted_trades = 0
        for row in trades:
            # companion rows: [ts, type, item_id, qty, unit_c, gross_c, ah_cut_c, net_c] (8 fields)
            if not isinstance(row, (list, tuple)) or len(row) < 8:
                continue
            ts = int(row[0])
            etype = str(row[1] or "").strip().lower()
            item_id = int(row[2])
            qty = int(row[3])
            unit_c = int(row[4])
            gross_c = int(row[5])
            cut_c = int(row[6])
            net_c = int(row[7])
            if etype not in ("buy", "sell", "post") or item_id <= 0 or qty <= 0:
                continue
            dedupe_key = hashlib.sha256(
                f"{house_id}:{ts}:{etype}:{item_id}:{qty}:{unit_c}:{gross_c}:{net_c}".encode("utf-8")
            ).hexdigest()
            cur.execute(
                """
                INSERT OR IGNORE INTO crowd_trades
                    (house_id, item_id, event_type, qty, unit_c, gross_c, ah_cut_c, net_c, trade_ts, received_at, contrib_hash, dedupe_key)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (house_id, item_id, etype, qty, unit_c, gross_c, cut_c, net_c, ts, now_ts, contrib_hash, dedupe_key),
            )
            if cur.rowcount > 0:
                inserted_trades += 1

        inserted_de = 0
        new_src_ids = set()
        for row in disenchants:
            parsed = _parse_de_row(row, now_ts)
            if not parsed:
                continue
            ts, src, pairs = parsed
            results_json = json.dumps(pairs, separators=(",", ":"))
            dedupe_key = hashlib.sha256(f"{house_id}:{ts}:{src}:{results_json}".encode("utf-8")).hexdigest()
            cur.execute(
                """
                INSERT OR IGNORE INTO crowd_de_events
                    (house_id, src_item_id, results, cast_ts, received_at, contrib_hash, dedupe_key)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (house_id, src, results_json, ts, now_ts, contrib_hash, dedupe_key),
            )
            if cur.rowcount > 0:
                inserted_de += 1
                new_src_ids.add(src)

        conn.commit()
        if new_src_ids:
            known = {r[0] for r in cur.execute(
                f"SELECT item_id FROM items WHERE item_id IN ({','.join('?' * len(new_src_ids))}) "
                "AND meta_json LIKE '%bnet_forever%'", tuple(new_src_ids))}
            _prefetch_item_meta_async(new_src_ids - known)
            _disenchant.refresh_observations(conn, force=True)
        return {"ok": True, "house_id": house_id, "scans_inserted": inserted_scans,
                "trades_inserted": inserted_trades, "disenchants_inserted": inserted_de}
    finally:
        conn.close()


@app.get("/api/addon/info")
def api_addon_info():
    import hashlib, re
    toc_path = os.path.join(BASE_DIR, "addon", "ForeverTicker.toc")
    exe_path = os.path.join(BASE_DIR, "addon", "ForeverTicker.exe")
    cs_path = os.path.join(BASE_DIR, "addon", "ForeverTickerApp.cs")

    addon_version = "0.1.0-alpha.37"
    if os.path.isfile(toc_path):
        with open(toc_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"^##\s*Version:\s*(.+?)\s*$", line.strip())
                if m:
                    addon_version = m.group(1)
                    break

    companion_version = "0.1.0-alpha.5"
    if os.path.isfile(cs_path):
        with open(cs_path, "r", encoding="utf-8", errors="replace") as f:
            m_c = re.search(r'CompanionVersion\s*=\s*"([^"]+)"', f.read())
            if m_c:
                companion_version = m_c.group(1)

    exe_sha256 = None
    exe_size = 0
    if os.path.isfile(exe_path):
        exe_size = os.path.getsize(exe_path)
        h = hashlib.sha256()
        with open(exe_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        exe_sha256 = h.hexdigest()

    return {
        "addon_version": addon_version,
        "companion_version": companion_version,
        "exe_available": os.path.isfile(exe_path),
        "exe_size": exe_size,
        "exe_sha256": exe_sha256,
        "source_available": os.path.isfile(cs_path),
        "houses": [{"house_id": k, "label": v} for k, v in HOUSES.items()],
    }


@app.get("/api/addon/download/{filename}")
def api_addon_download(filename: str):
    import io, re, zipfile
    from fastapi.responses import Response

    if filename == "ForeverTicker.exe":
        exe_path = os.path.join(BASE_DIR, "addon", "ForeverTicker.exe")
        if not os.path.isfile(exe_path):
            raise HTTPException(status_code=404, detail="ForeverTicker.exe not found")
        return FileResponse(exe_path, media_type="application/octet-stream", filename="ForeverTicker.exe")

    if filename == "ForeverTickerApp.cs":
        cs_path = os.path.join(BASE_DIR, "addon", "ForeverTickerApp.cs")
        if not os.path.isfile(cs_path):
            raise HTTPException(status_code=404, detail="ForeverTickerApp.cs not found")
        return FileResponse(cs_path, media_type="text/plain; charset=utf-8", filename="ForeverTickerApp.cs")

    m_zip = re.match(r"^ForeverTicker-(\d+)\.zip$", filename)
    if m_zip:
        house_id = int(m_zip.group(1))
        if house_id not in HOUSES:
            raise HTTPException(status_code=404, detail="Unknown house_id")

        lua_resp = api_addon_lua(house_id)
        data_lua_bytes = lua_resp.body if hasattr(lua_resp, "body") else str(lua_resp.body).encode("utf-8")

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for fname in ("ForeverTicker.toc", "Core.lua", "icon.tga"):
                fpath = os.path.join(BASE_DIR, "addon", fname)
                if os.path.isfile(fpath):
                    zf.write(fpath, f"ForeverTicker/{fname}")
            zf.writestr("ForeverTicker/Data.lua", data_lua_bytes)

        buf.seek(0)
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        return Response(content=buf.getvalue(), media_type="application/zip", headers=headers)

    raise HTTPException(status_code=404, detail="Download file not found")


@app.get("/transparency", response_class=HTMLResponse)
async def transparency_page():
    return """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>ForeverTicker — Transparency, Privacy &amp; Verification</title>
  <style>
    body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#0f1115;color:#e6e8ee;max-width:820px;margin:40px auto;padding:0 20px;line-height:1.6}
    h1,h2{color:#f5c451} a{color:#6cb6ff} code,pre{background:#181c24;padding:2px 6px;border-radius:4px;font-size:0.92em}
    pre{padding:14px;overflow-x:auto;border:1px solid #282e3b} .card{background:#151922;border:1px solid #262c3a;border-radius:8px;padding:18px 22px;margin:18px 0}
  </style>
</head>
<body>
  <h1>ForeverTicker — Transparency, Privacy &amp; Verification</h1>
  <p>ForeverTicker is a free, ad-free, tracker-free hobby project built to give everyday World of Warcraft players and raiders fast access to real market and crafting data without paywalls or bloat.</p>
  <div class="card">
    <h2>Data Sources &amp; Live Market Vision</h2>
    <p><strong>Current Baseline (Blizzard API &amp; TSM):</strong> Server economy stats are currently populated at intervals using official <strong>Blizzard Auction House API</strong> snapshots and <strong>TradeSkillMaster (TSM)</strong> price feeds. Because external feeds only update on fixed intervals, there is always a natural lag between data dumps.</p>
    <p><strong>The End Goal (Opt-In Crowdsourced Live Feed):</strong> As more players opt in to sharing anonymized AH scan and buy/sold trade data, ForeverTicker bridges the gap between periodic dumps to deliver a near-live market tool—completely free, with zero tracking, zero ads, and no account registration.</p>
  </div>
  <div class="card">
    <h2>Current Status &amp; Public Roadmap (Alpha)</h2>
    <p><strong>In Active Testing:</strong> Live-priced <strong>Profession Leveling</strong> groundwork is complete and currently undergoing bug testing across skill brackets and vendor recipes, alongside ongoing tuning for opt-in crowd scan aggregation and multi-yield craft trees.</p>
    <ul>
      <li><strong>Near-Live Crowdsourced Ticker:</strong> Bridging the gap between scheduled Blizzard API / TSM dumps as more players opt in.</li>
      <li><strong>Sales Velocity &amp; Liquidity Ratings:</strong> Measuring daily sell-through speed from opt-in realized trade data so you avoid dead markets.</li>
      <li><strong>Raid Prep &amp; Shuffle EV Calculators:</strong> One-click raid consumable cost breakdowns plus disenchanting/milling/prospecting expected value math.</li>
      <li><strong>Personal Profit Ledger &amp; Watchlists:</strong> Zero-config margin tracking and deal alerts without complex operation strings.</li>
    </ul>
  </div>
  <div class="card">
    <h2>How It Was Built</h2>
    <p>ForeverTicker spans <strong>9,543 lines of active production code across 26 files and four tech stacks</strong> (Python/FastAPI backend, JS market terminal, WoW Lua addon, and C# Windows companion). Writing and debugging a multi-language system of that size solo by hand takes roughly <strong>5 to 8 months of full-time 8-hour workdays</strong>. Using AI tools as a coding co-pilot made it possible for one player to build this entire ecosystem on personal time and keep it 100% free without ads or paywalls—while every formula, server pipeline, and in-game test is designed and owned directly by the project creator.</p>
    <p>All client-side source code (<code>addon/Core.lua</code> and <code>addon/ForeverTickerApp.cs</code>) is public on <a href="https://github.com/ForeverTicker/ForeverTicker">GitHub</a>, and official Windows releases are compiled directly on GitHub's public runners with SHA-256 checksums and cryptographic build provenance attestations.</p>
  </div>
  <div class="card">
    <h2>Privacy &amp; Blizzard Policy Compliance</h2>
    <ul>
      <li><strong>No ads, no trackers, no accounts:</strong> No Google Analytics, ad pixels, or third-party tracking cookies.</li>
      <li><strong>Crowd sharing is OFF by default:</strong> Nothing leaves your PC unless you explicitly opt in inside <code>/ft</code> and run the companion app.</li>
      <li><strong>Disenchant results (separate opt-in):</strong> Only the disenchanted item's ID and the enchanting materials + quantities it gave. They're used to replace provisional Classic disenchant odds with real WoW Forever odds (<a href="/api/disenchant/observed">see how much data backs each band</a>).</li>
      <li><strong>Zero PII sent:</strong> BattleTags, character names, account names, gold balances, and Windows paths are never transmitted.</li>
      <li><strong>Strict file-only boundary:</strong> <code>ForeverTicker.exe</code> never reads WoW memory, injects DLLs, or automates inputs. It only reads/writes plain <code>.lua</code> files inside <code>SavedVariables</code> and <code>Interface\\AddOns\\ForeverTicker</code>.</li>
    </ul>
  </div>
  <div class="card">
    <h2>Verify <code>ForeverTicker.exe</code> Before Running</h2>
    <pre>Get-FileHash .\ForeverTicker.exe -Algorithm SHA256
gh attestation verify .\ForeverTicker.exe -R ForeverTicker/ForeverTicker</pre>
  </div>
  <p><a href="/">&larr; Back to ForeverTicker Market Terminal</a></p>
</body>
</html>"""
