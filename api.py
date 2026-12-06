#!/usr/bin/env python3
"""ForeverTicker API: market terminal, crafting/enchant costs, leveling, addon feed."""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import math
import os
import queue
import re
import secrets
import sqlite3
import threading
import time
import zipfile

import requests
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

import bis_enchants
import crowd
import disenchant as _disenchant
import pricing
from forever_data import forever_recipe_filter
from leveling import _is_cooldown_recipe, solve_leveling
from netutil import client_ip
from pricing import house_region, table_exists

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("FT_DB_PATH") or os.path.join(BASE_DIR, "foreverticker.db")
ENV_PATH = os.path.join(BASE_DIR, ".env")
STATIC_DIR = os.path.join(BASE_DIR, "static")
ADDON_DIR = os.path.join(BASE_DIR, "addon")


def _load_env(path: str = ENV_PATH) -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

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
DEFAULT_HOUSE = int(os.environ.get("DEFAULT_HOUSE_ID", "110"))

GITHUB_REPO = "ForeverTicker/ForeverTicker"
RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
RELEASE_EXE_URL = f"{RELEASES_URL}/download/ForeverTicker.exe"
SOURCE_CS_URL = f"https://github.com/{GITHUB_REPO}/blob/main/addon/ForeverTickerApp.cs"

ADDON_PROFESSIONS = [
    "Alchemy", "Blacksmithing", "Cooking", "Enchanting",
    "Engineering", "First Aid", "Leatherworking", "Tailoring",
]

# Analytics settings. The salt must be secret, otherwise the daily visitor hash
# can be reversed by hashing every IPv4 address. Without STATS_SALT a random
# per-process salt is used (unique-visitor counts then reset on restart).
_STATS_SALT = os.environ.get("STATS_SALT", "").strip()
if not _STATS_SALT:
    _STATS_SALT = secrets.token_hex(32)
    print("[foreverticker] WARNING: STATS_SALT not set in .env; using a random per-process salt.")
_EXCLUDED_IPS = {ip.strip() for ip in os.environ.get("ANALYTICS_EXCLUDED_IPS", "").split(",") if ip.strip()}
VISIT_RETENTION_DAYS = max(1, int(os.environ.get("VISIT_RETENTION_DAYS", "30")))
CROWD_MIN_CONTRIBUTORS = max(1, int(os.environ.get("CROWD_MIN_CONTRIBUTORS", "2")))
CACHE_TTL_S = 600
MAX_POST_BYTES = 2 * 1024 * 1024


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _init_schema() -> None:
    conn = get_db()
    try:
        conn.executescript(
            """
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
            CREATE TABLE IF NOT EXISTS addon_downloads (
                day      TEXT NOT NULL,
                kind     TEXT NOT NULL,
                house_id INTEGER NOT NULL DEFAULT 0,
                count    INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (day, kind, house_id)
            );
            """
        )
        if table_exists(conn, "items"):
            cols = {r[1] for r in conn.execute("PRAGMA table_info(items)")}
            if "meta_json" not in cols:
                conn.execute("ALTER TABLE items ADD COLUMN meta_json TEXT")
        conn.commit()
    finally:
        conn.close()


_init_schema()

app = FastAPI(title="ForeverTicker API")

# ---------------------------------------------------------------------------
# Analytics: hashed, buffered, with retention
# ---------------------------------------------------------------------------
_visit_queue: "queue.Queue[tuple]" = queue.Queue(maxsize=50000)


def _daily_visitor_token(ip: str, ts: int) -> str:
    day_str = time.strftime("%Y-%m-%d", time.gmtime(ts))
    h = hashlib.sha256(f"{_STATS_SALT}:{day_str}:{ip}".encode("utf-8")).hexdigest()[:16]
    return f"h:{h}"


def _visit_flusher() -> None:
    last_prune = 0.0
    while True:
        time.sleep(5)
        batch = []
        try:
            while len(batch) < 5000:
                batch.append(_visit_queue.get_nowait())
        except queue.Empty:
            pass
        now = time.time()
        if not batch and now - last_prune < 3600:
            continue
        try:
            conn = get_db()
            try:
                if batch:
                    conn.executemany(
                        "INSERT INTO visit_logs (ts, ip, method, path, query_str, house_id, item_id, user_agent, referer, cf_country)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
                        batch,
                    )
                if now - last_prune >= 3600:
                    conn.execute("DELETE FROM visit_logs WHERE ts < ?", (int(now) - VISIT_RETENTION_DAYS * 86400,))
                    last_prune = now
                conn.commit()
            finally:
                conn.close()
        except Exception as exc:  # never let analytics take the site down
            print(f"[foreverticker] analytics flush failed: {exc}")




@app.on_event("startup")
def _start_background_jobs() -> None:
    # Only when serving, so scripts that `import api` don't start threads.
    threading.Thread(target=_visit_flusher, name="visit-flusher", daemon=True).start()
    threading.Thread(target=crowd.initial_rollup, args=(get_db, HOUSES), name="crowd-rollup", daemon=True).start()


def _record_visit(request: Request, path: str) -> None:
    raw_ip = client_ip(request)
    if not raw_ip or raw_ip in _EXCLUDED_IPS:
        return
    if path.startswith("/static") or path == "/favicon.ico":
        return
    ts = int(time.time())
    q_str = str(request.url.query or "")
    qp = request.query_params
    house_id = item_id = None
    for key in ("house_id", "house"):
        if qp.get(key, "").isdigit():
            house_id = int(qp[key])
            break
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 3 and parts[0] == "api" and parts[1] in ("ticker", "crafts", "enchants", "leveling") and parts[2].isdigit():
        house_id = int(parts[2])
    if len(parts) >= 4 and parts[0] == "api" and parts[1] == "ticker" and parts[3].isdigit():
        item_id = int(parts[3])
    if not item_id and qp.get("item_id", "").isdigit():
        item_id = int(qp["item_id"])
    ua = (request.headers.get("user-agent") or "")[:255]
    try:
        _visit_queue.put_nowait((ts, _daily_visitor_token(raw_ip, ts), request.method, path[:255], q_str[:255], house_id, item_id, ua))
    except queue.Full:
        pass


CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data: https:; "
    "connect-src 'self'; "
    "font-src 'self' data:; "
    "media-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


@app.middleware("http")
async def site_middleware(request: Request, call_next):
    path = request.url.path
    if request.method == "POST":
        try:
            body_len = int(request.headers.get("content-length") or 0)
        except ValueError:
            body_len = 0
        if body_len > MAX_POST_BYTES:
            return PlainTextResponse("Payload too large", status_code=413)
    response = await call_next(request)
    if path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Content-Security-Policy"] = CSP
    try:
        _record_visit(request, path)
    except Exception:
        pass
    return response


os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Crowd upload + rollup routes (median rollups, outlier clamp, salted hashes).
crowd.register_crowd_routes(app, get_db, HOUSES)

# ---------------------------------------------------------------------------
# Small caches keyed on the house's data version
# ---------------------------------------------------------------------------
_cache: dict = {}
_cache_lock = threading.Lock()
_build_lock = threading.Lock()


def _house_version(conn: sqlite3.Connection, house_id: int) -> tuple:
    """Changes whenever new AH ticks or TSM data land for this house."""
    max_ts = 0
    if table_exists(conn, "latest_ticks"):
        max_ts = conn.execute("SELECT MAX(ts) FROM latest_ticks WHERE house_id = ?", (house_id,)).fetchone()[0] or 0
    if not max_ts and table_exists(conn, "hourly_ticks"):
        max_ts = conn.execute("SELECT MAX(ts) FROM hourly_ticks WHERE house_id = ?", (house_id,)).fetchone()[0] or 0
    rm = rg = ""
    if table_exists(conn, "tsm_realm"):
        rm = conn.execute("SELECT MAX(updated_at) FROM tsm_realm WHERE house_id = ?", (house_id,)).fetchone()[0] or ""
    if table_exists(conn, "tsm_region"):
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tsm_region)")}
        if "region" in cols:
            rg = conn.execute("SELECT MAX(updated_at) FROM tsm_region WHERE region = ?", (house_region(house_id),)).fetchone()[0] or ""
    return (int(max_ts), str(rm), str(rg))


def _cached(key: tuple, version, builder):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] == version and now - hit[1] < CACHE_TTL_S:
            return hit[2]
    value = builder()
    with _cache_lock:
        if len(_cache) > 512:
            _cache.clear()
        _cache[key] = (version, now, value)
    return value


def _price_book(conn, house_id: int, use_min: bool = False) -> pricing.PriceBook:
    version = _house_version(conn, house_id)
    return _cached(("book", house_id, use_min), version, lambda: pricing.load_price_book(conn, house_id, use_min))


def _recipes(conn) -> list[dict]:
    """Rows of `recipes` that can be crafted in WoW Forever (output and every reagent exist there),
    cached for CACHE_TTL_S. Every recipe surface (crafts, item screen, Data.lua) uses this."""
    if not table_exists(conn, "recipes"):
        return []
    count = conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0]

    def build():
        in_forever = forever_recipe_filter(conn)
        return [dict(r) for r in conn.execute("SELECT * FROM recipes") if in_forever(r)]

    return _cached(("recipes",), count, build)


def _icon_map(conn) -> dict[int, str | None]:
    count = conn.execute("SELECT COUNT(*) FROM items WHERE icon_url IS NOT NULL").fetchone()[0] if table_exists(conn, "items") else 0

    def build():
        if not table_exists(conn, "items"):
            return {}
        return {int(r[0]): (None if r[1] == "NONE" else r[1]) for r in conn.execute("SELECT item_id, icon_url FROM items")}

    return _cached(("icons",), count, build)


def _tsm_region_stats(conn, house_id: int) -> tuple[dict, dict]:
    """item_id -> stats and lower(name) -> stats for this house's region."""
    version = _house_version(conn, house_id)

    def build():
        by_id, by_name = {}, {}
        if not table_exists(conn, "tsm_region"):
            return by_id, by_name
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tsm_region)")}
        where, args = ("WHERE region = ?", (house_region(house_id),)) if "region" in cols else ("", ())
        for tr in conn.execute(f"SELECT item_id, name, avg_sale_price, sold_per_day, sale_rate FROM tsm_region {where}", args):
            d = {"avg_sale_price": tr["avg_sale_price"] or 0, "sold_per_day": tr["sold_per_day"] or 0.0, "sale_rate": tr["sale_rate"] or 0.0}
            if tr["item_id"]:
                by_id[int(tr["item_id"])] = d
            if tr["name"]:
                by_name[tr["name"].strip().lower()] = d
        return by_id, by_name

    return _cached(("tsm_region", house_id), version, build)


# ---------------------------------------------------------------------------
# Health check (for an uptime monitor)
# ---------------------------------------------------------------------------
HEALTH_MAX_TICK_AGE_S = int(os.environ.get("HEALTH_MAX_TICK_AGE_S", str(45 * 60)))


@app.get("/api/health")
def health():
    """200 when the API, database and price collector are healthy; 503 otherwise.
    Point an uptime monitor at this URL (docs/DEPLOY.md, section 5)."""
    problems = []
    newest = 0
    try:
        conn = get_db()
        try:
            conn.execute("SELECT 1").fetchone()
            if table_exists(conn, "latest_ticks"):
                newest = conn.execute("SELECT MAX(ts) FROM latest_ticks").fetchone()[0] or 0
            elif table_exists(conn, "hourly_ticks"):
                newest = conn.execute("SELECT MAX(ts) FROM hourly_ticks").fetchone()[0] or 0
        finally:
            conn.close()
    except Exception as exc:
        problems.append(f"database: {type(exc).__name__}")
    age = int(time.time()) - int(newest) if newest else None
    if age is None:
        problems.append("no price data")
    elif age > HEALTH_MAX_TICK_AGE_S:
        problems.append(f"price data is {age // 60} minutes old (collector may be stopped)")
    body = {"ok": not problems, "problems": problems, "newest_tick_age_s": age}
    if problems:
        return JSONResponse(body, status_code=503)
    return body


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def serve_index():
    index_path = os.path.join(STATIC_DIR, "index.html")
    if not os.path.isfile(index_path):
        raise HTTPException(status_code=404, detail="index.html not found.")
    with open(index_path, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


_ROOT_ICONS = {"favicon.ico": "image/x-icon", "apple-touch-icon.png": "image/png"}


@app.get("/favicon.ico")
@app.get("/apple-touch-icon.png")
def serve_root_icon(request: Request):
    """Browsers and phones ask for these at the site root, whatever the page's <link> tags say."""
    name = request.url.path.lstrip("/")
    return FileResponse(os.path.join(STATIC_DIR, name), media_type=_ROOT_ICONS[name],
                        headers={"Cache-Control": "public, max-age=604800"})


# ---------------------------------------------------------------------------
# Search & item details
# ---------------------------------------------------------------------------
def _like_pattern(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@app.get("/api/search")
def search_items(q: str = Query(..., min_length=2, max_length=80), house_id: int = DEFAULT_HOUSE):
    conn = get_db()
    try:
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
            WHERE i.name LIKE ? ESCAPE '\\'
            ORDER BY (p5_copper IS NULL), length(i.name), i.name
            LIMIT 16
            """,
            (house_id, house_id, _like_pattern(q)),
        ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        if d["icon_url"] == "NONE":
            d["icon_url"] = None
        out.append(d)
    return out


@app.get("/api/items")
def lookup_items(q: str = Query(..., min_length=2, max_length=80)):
    """Name -> item_id lookup used by the Leveling Guide click-through."""
    conn = get_db()
    try:
        rows = conn.execute(
            """
            SELECT item_id, name FROM items
            WHERE name LIKE ? ESCAPE '\\'
            ORDER BY (lower(name) = lower(?)) DESC, length(name), name
            LIMIT 10
            """,
            (_like_pattern(q), q),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


_BNET_TOKEN_CACHE = {"token": None, "expires_at": 0.0}

# Short in-memory negative cache so a Blizzard outage doesn't add network timeouts to every page load.
_BNET_BACKOFF_S = 600
_BNET_BACKOFF: dict = {}


def _bnet_backoff(key) -> None:
    _BNET_BACKOFF[key] = time.time() + _BNET_BACKOFF_S


def _bnet_backoff_active(key) -> bool:
    until = _BNET_BACKOFF.get(key)
    if until is None:
        return False
    if time.time() >= until:
        _BNET_BACKOFF.pop(key, None)
        return False
    return True


def _cache_write(conn, sql: str, params: tuple) -> None:
    """Best-effort cache write: a busy DB (collector/backfill holding the lock) must never break a page."""
    try:
        conn.execute(sql, params)
        conn.commit()
    except sqlite3.OperationalError:
        conn.rollback()


def get_bnet_token():
    now = time.time()
    if _BNET_TOKEN_CACHE["token"] and now < _BNET_TOKEN_CACHE["expires_at"] - 60:
        return _BNET_TOKEN_CACHE["token"]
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
            if tok:
                _BNET_TOKEN_CACHE["token"] = tok
                _BNET_TOKEN_CACHE["expires_at"] = now + int(body.get("expires_in") or 3600)
                return tok
    except Exception:
        pass
    _bnet_backoff("token")  # credentials present but OAuth failed: don't retry on every request
    return None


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
                "subclass_id": (data.get("item_subclass") or {}).get("id"),
                "inventory_type": (data.get("inventory_type") or {}).get("type") or "",
                "ilvl": int(data.get("level") or 0),
                "required_level": int(data.get("required_level") or 0),
                "sell_price": int(data.get("sell_price") or 0),  # vendor sell price (AH deposit basis)
                "src": "bnet_forever",
            }
        except (ValueError, AttributeError, TypeError):
            continue
    if not_found == len(namespaces):
        return {"quality": "Common", "item_class": "Item", "subclass": "", "src": "forever_404"}
    return None


def get_item_details(conn, item_id: int) -> dict:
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


# ---------------------------------------------------------------------------
# Market terminal
# ---------------------------------------------------------------------------
def _reagent_index(conn) -> tuple[dict, dict]:
    """reagent item_id / lower(name) -> list of recipe row indexes that use it."""
    recs = _recipes(conn)

    def build():
        by_id: dict[int, list[int]] = {}
        by_name: dict[str, list[int]] = {}
        for idx, rec in enumerate(recs):
            try:
                regs = json.loads(rec.get("reagents_json") or "[]")
            except Exception:
                regs = []
            for reg in regs:
                if reg.get("item_id"):
                    by_id.setdefault(int(reg["item_id"]), []).append(idx)
                if reg.get("name"):
                    by_name.setdefault(str(reg["name"]).strip().lower(), []).append(idx)
        return by_id, by_name

    return _cached(("reagent_index",), len(recs), build)


@app.get("/api/ticker/{house_id}/{item_id}")
def get_ticker(house_id: int, item_id: int, days: int = Query(14, ge=1, le=365)):
    conn = get_db()
    try:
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
        # Check for data BEFORE any Blizzard API lookups, so random item IDs
        # can't be used to burn the API quota.
        if not hourly:
            raise HTTPException(status_code=404, detail="No price data for this item on this house.")
        hourly = [dict(r) for r in reversed(hourly)]

        details = get_item_details(conn, item_id)
        name = details["name"]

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

        latest = hourly[-1]
        now_ts = latest["ts"]
        last_24h = [h for h in hourly if h["ts"] >= now_ts - 86400] or hourly
        last_7d = [h for h in hourly if h["ts"] >= now_ts - 7 * 86400] or hourly
        last_14d = [h for h in hourly if h["ts"] >= now_ts - 14 * 86400] or hourly

        avg_7d_price = sum(h["p5_copper"] for h in last_7d) / len(last_7d)
        avg_7d_qty = sum(h["total_qty"] for h in last_7d) / len(last_7d)
        day_open = last_24h[0]["p5_copper"]
        change_c = latest["p5_copper"] - day_open

        # Recipes that craft this item, or use it as a reagent
        book = _price_book(conn, house_id)
        recs = _recipes(conn)
        lname = name.strip().lower()
        this_recipe = None
        for rec in recs:
            if rec.get("item_id") == item_id or (rec.get("name") or "").strip().lower() == lname:
                ev = pricing.cost_recipe(rec, book)
                if this_recipe is None or (this_recipe["missing_price"] and not ev["missing_price"]):
                    this_recipe = ev
        by_id, by_name = _reagent_index(conn)
        rel_idx = set(by_id.get(item_id, [])) | set(by_name.get(lname, []))
        tsm_by_id, tsm_by_name = _tsm_region_stats(conn, house_id)
        vendor_sell = _vendor_sell_map(conn)
        related_crafts = [_with_liquidity(pricing.cost_recipe(recs[i], book), tsm_by_id, tsm_by_name, vendor_sell)
                          for i in rel_idx]
        related_crafts.sort(key=pricing.craft_sort_key)
        if this_recipe:
            _with_liquidity(this_recipe, tsm_by_id, tsm_by_name, vendor_sell)
        tsm_info = tsm_by_id.get(item_id) or tsm_by_name.get(lname) or {"avg_sale_price": 0, "sold_per_day": 0.0, "sale_rate": 0.0}

        try:
            disenchant_info = item_disenchant_block(
                conn, house_id, item_id, details, buy_c=int(latest["p5_copper"] or 0),
                # A recipe with an unpriced reagent understates craft cost — skip it.
                craft_c=int((this_recipe or {}).get("craft_cost_c") or 0)
                if this_recipe and this_recipe.get("status") != "NO DATA" else 0,
            )
        except Exception as e:  # never let DE math break the price screen
            disenchant_info = {"can_de": False, "reason": f"DE estimate unavailable ({type(e).__name__})"}
    finally:
        conn.close()

    return {
        "house_id": house_id,
        "house_name": HOUSES.get(house_id, f"House {house_id}"),
        "item_id": item_id,
        "name": name,
        "icon_url": details["icon_url"],
        "quality": details.get("quality", "Common"),
        "item_class": details.get("item_class", "Item"),
        "subclass": details.get("subclass", ""),
        "latest": latest,
        "change_copper": change_c,
        "change_pct": round(change_c / day_open * 100, 2) if day_open > 0 else 0.0,
        "day_low": min(h["p5_copper"] for h in last_24h),
        "day_high": max(h["p5_copper"] for h in last_24h),
        "d14_low": min(h["p5_copper"] for h in last_14d),
        "d14_high": max(h["p5_copper"] for h in last_14d),
        "avg_7d_copper": int(avg_7d_price),
        "vs_7d_pct": round((latest["p5_copper"] - avg_7d_price) / avg_7d_price * 100, 2) if avg_7d_price > 0 else 0.0,
        "supply_vs_7d_pct": round((latest["total_qty"] - avg_7d_qty) / avg_7d_qty * 100, 1) if avg_7d_qty > 0 else 0.0,
        "hourly": hourly,
        "daily": daily,
        "this_recipe": this_recipe,
        "tsm": tsm_info,
        "related_crafts": related_crafts[:12],
        "ilvl": details.get("ilvl"),
        "disenchant": disenchant_info,
    }


def _vendor_sell_map(conn) -> dict[int, int]:
    """item_id -> vendor sell price (copper) from Forever item meta, where known."""
    if not table_exists(conn, "items"):
        return {}
    count = conn.execute("SELECT COUNT(*) FROM items WHERE meta_json LIKE '%sell_price%'").fetchone()[0]

    def build():
        out = {}
        for iid, sp in conn.execute(
            "SELECT item_id, json_extract(meta_json, '$.sell_price') FROM items "
            "WHERE json_valid(meta_json) AND json_extract(meta_json, '$.sell_price') > 0"
        ):
            out[int(iid)] = int(sp)
        return out

    return _cached(("vendor_sell",), count, build)


def _with_liquidity(ev: dict, tsm_by_id: dict, tsm_by_name: dict, vendor_sell: dict) -> dict:
    """Add sales speed (TSM region), SLOW status and the cooldown flag to a cost_recipe() result.
    Used by every craft list (Crafting Profits and the item page) so they agree."""
    td = tsm_by_id.get(ev["item_id"]) or tsm_by_name.get((ev.get("name") or "").strip().lower()) or {}
    ev["sold_per_day"] = td.get("sold_per_day", 0.0)
    ev["sale_rate"] = td.get("sale_rate", 0.0)
    ev["avg_sale_price"] = td.get("avg_sale_price", 0)
    pricing.apply_liquidity(ev, ev["sold_per_day"], ev["sale_rate"], vendor_sell.get(ev["item_id"]))
    ev["cooldown"] = _is_cooldown_recipe(ev.get("name") or "")
    return ev


@app.get("/api/crafts/{house_id}")
def list_crafts(house_id: int, profession: str = "All"):
    if house_id not in HOUSES:
        raise HTTPException(status_code=404, detail="Unknown realm.")
    conn = get_db()
    try:
        version = _house_version(conn, house_id)

        def build():
            book = _price_book(conn, house_id)
            icons = _icon_map(conn)
            tsm_by_id, tsm_by_name = _tsm_region_stats(conn, house_id)
            vendor_sell = _vendor_sell_map(conn)
            results = []
            for rec in _recipes(conn):
                ev = pricing.cost_recipe(rec, book)
                ev["icon_url"] = icons.get(ev["item_id"]) if ev["item_id"] else None
                results.append(_with_liquidity(ev, tsm_by_id, tsm_by_name, vendor_sell))
            results.sort(key=pricing.craft_sort_key)
            return results

        results = _cached(("crafts", house_id), (version, len(_recipes(conn))), build)
    finally:
        conn.close()
    if profession and profession != "All":
        return [r for r in results if r.get("profession") == profession]
    return results


@app.get("/api/enchants/{house_id}")
def list_enchants(house_id: int, raw: bool = False):
    if house_id not in HOUSES:
        raise HTTPException(status_code=404, detail="Unknown realm.")
    conn = get_db()
    try:
        if not table_exists(conn, "enchants"):
            return []
        version = _house_version(conn, house_id)

        def build():
            book = _price_book(conn, house_id, use_min=raw)
            icons = _icon_map(conn)
            out = []
            for er in conn.execute("SELECT name, slot, skill, reagents_json, note FROM enchants ORDER BY name").fetchall():
                total_c, missing, breakdown = pricing.cost_reagents(json.loads(er["reagents_json"]), book)
                for b in breakdown:
                    b["icon_url"] = icons.get(b["item_id"]) if b["item_id"] else None
                out.append({
                    "name": er["name"], "slot": er["slot"], "skill": er["skill"],
                    "note": er["note"], "total_cost_c": total_c, "missing_price": missing, "breakdown": breakdown,
                    # Which roles want this enchant, so the page can say which of 170 are worth buying.
                    "bis": bis_enchants.for_enchant(er["name"]),
                })
            return out

        return _cached(("enchants", house_id, raw), version, build)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Public stats
# ---------------------------------------------------------------------------
@app.get("/api/stats")
def public_stats(days: int = Query(default=7, ge=1, le=30), limit: int = Query(default=10, ge=1, le=25)):
    now = int(time.time())
    since = now - (days * 86400)
    conn = get_db()
    try:
        totals = conn.execute(
            "SELECT COUNT(*) AS hits, COUNT(DISTINCT ip) AS unique_hits FROM visit_logs WHERE ts >= ?", (since,)
        ).fetchone()
        active_24h = conn.execute(
            "SELECT COUNT(*) AS hits, COUNT(DISTINCT ip) AS unique_hits FROM visit_logs WHERE ts >= ?", (now - 86400,)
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
    finally:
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
    cutoff = int(time.time()) - (hours * 3600)
    conn = get_db()
    try:
        rows = conn.execute(
            """
            SELECT v.item_id,
                   COALESCE(i.name, 'Item #' || v.item_id) AS name,
                   COUNT(*) AS views,
                   COUNT(DISTINCT v.ip) AS unique_ips
            FROM visit_logs v
            LEFT JOIN items i ON v.item_id = i.item_id
            WHERE v.ts >= ? AND v.item_id IS NOT NULL AND v.item_id > 0
            GROUP BY v.item_id
            ORDER BY unique_ips DESC, views DESC
            LIMIT ?
            """,
            (cutoff, limit),
        ).fetchall()
    finally:
        conn.close()
    return {
        "window_hours": hours,
        "items": [
            {"item_id": r["item_id"], "name": r["name"], "views": r["views"], "unique_ips": r["unique_ips"]}
            for r in rows
        ],
    }


try:
    import local_admin as _local_admin  # private, not in the public repo

    _local_admin.register(app, get_db)
except ImportError:
    pass


# ---------------------------------------------------------------------------
# Leveling
# ---------------------------------------------------------------------------
@app.get("/api/leveling/{house_id}/{profession}")
def get_leveling_route(
    house_id: int,
    profession: str,
    start: int = Query(1, ge=1, le=300),
    target: int = Query(300, ge=1, le=300),
    max_overpay_pct: float = Query(25.0, ge=0, le=500),
    baseline: str = Query("realm", max_length=20),
    rng_buffer_pct: float = Query(15.0, ge=0, le=100),
    mode: str = Query("cheapest", max_length=10),
):
    if house_id not in HOUSES:
        raise HTTPException(status_code=404, detail="Unknown house_id")
    if mode not in ("cheapest", "smart") or not re.fullmatch(r"[a-z_]{1,20}", baseline):
        raise HTTPException(status_code=400, detail="Invalid mode or baseline")
    if len(profession) > 40:
        raise HTTPException(status_code=400, detail="Unknown profession")
    if start > target:
        raise HTTPException(status_code=400, detail="start must be <= target")
    conn = get_db()
    try:
        version = _house_version(conn, house_id)
        key = ("leveling", house_id, profession, start, target, max_overpay_pct, baseline, rng_buffer_pct, mode)
        return _cached(key, version, lambda: solve_leveling(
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
        ))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Disenchanting
# ---------------------------------------------------------------------------
def de_mat_prices(conn, house_id: int, item_ids) -> dict[int, tuple[int, int]]:
    """{mat_id: (latest clean-floor p5, 7-day average p5)} on this house; TSM value when no ticks;
    (0, 0) only when no price exists anywhere."""
    out: dict[int, tuple[int, int]] = {}
    for iid in item_ids:
        last = conn.execute(
            "SELECT ts, p5_copper FROM hourly_ticks WHERE house_id = ? AND item_id = ? ORDER BY ts DESC LIMIT 1",
            (house_id, iid),
        ).fetchone()
        if not last:
            # No AH ticks on this house: fall back to TSM realm / region value (same chain as pricing.py)
            mv, _src = _price_book(conn, house_id).market(iid)
            out[iid] = (mv, mv)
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
        last = conn.execute(
            "SELECT p5_copper FROM hourly_ticks WHERE house_id = ? AND item_id = ? ORDER BY ts DESC LIMIT 1",
            (house_id, item_id),
        ).fetchone()
        if not last and cost_c is None:
            raise HTTPException(status_code=404, detail="No price data for this item on this house.")
        details = get_item_details(conn, item_id)
        buy_c = cost_c if cost_c is not None else int(last["p5_copper"])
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
    """DE probability/quantity tables (Classic prior blended with logged Forever results; shared with the leveling solver)."""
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


def _on_new_disenchants(conn, new_src_ids: set) -> None:
    """Called by crowd.py after disenchant results are stored: fetch Forever meta for unknown
    source items in the background (so they can be classified) and refresh the blended odds."""
    known = {r[0] for r in conn.execute(
        f"SELECT item_id FROM items WHERE item_id IN ({','.join('?' * len(new_src_ids))}) "
        "AND meta_json LIKE '%bnet_forever%'", tuple(new_src_ids))}
    ids = list(new_src_ids - known)[:50]
    if ids:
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
    _disenchant.refresh_observations(conn, force=True)


crowd.ON_NEW_DISENCHANTS = _on_new_disenchants


# ---------------------------------------------------------------------------
# Companion app (Windows) — official builds live on GitHub Releases
# ---------------------------------------------------------------------------
_EXE_PATH = os.path.join(ADDON_DIR, "ForeverTicker.exe")
_EXE_VERSION_PATH = os.path.join(ADDON_DIR, "ForeverTicker.exe.version")
_exe_hash_cache: dict = {}


def _exe_info() -> dict | None:
    """sha256/size of the server copy of the GitHub release exe (see scripts/fetch_release.py)."""
    if not os.path.isfile(_EXE_PATH):
        return None
    st = os.stat(_EXE_PATH)
    key = (st.st_mtime_ns, st.st_size)
    if _exe_hash_cache.get("key") != key:
        h = hashlib.sha256()
        with open(_EXE_PATH, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        version = ""
        if os.path.isfile(_EXE_VERSION_PATH):
            with open(_EXE_VERSION_PATH, encoding="utf-8") as vf:
                version = vf.read().strip()
        _exe_hash_cache.update(key=key, sha256=h.hexdigest(), size=st.st_size, mtime=int(st.st_mtime), version=version)
    return dict(_exe_hash_cache)


def _source_companion_version() -> str:
    cs_path = os.path.join(ADDON_DIR, "ForeverTickerApp.cs")
    if os.path.isfile(cs_path):
        with open(cs_path, encoding="utf-8", errors="replace") as f:
            m = re.search(r'CompanionVersion\s*=\s*"([^"]+)"', f.read())
            if m:
                return m.group(1)
    return ""


def _toc_fields() -> tuple[str, str]:
    toc_path = os.path.join(ADDON_DIR, "ForeverTicker.toc")
    version, interface = "", ""
    if os.path.isfile(toc_path):
        with open(toc_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"^##\s*(Version|Interface):\s*(.+?)\s*$", line.strip())
                if m and m.group(1) == "Version":
                    version = m.group(2)
                elif m:
                    interface = m.group(2)
    return version, interface


@app.get("/api/companion/version")
def companion_version():
    """Used by companions up to alpha.58 to self-update. Newer builds read
    GitHub Releases directly and verify a signature instead."""
    info = _exe_info()
    if not info:
        raise HTTPException(status_code=404, detail="Companion binary not found.")
    return {
        "version": info["version"] or _source_companion_version(),
        "sha256": info["sha256"],
        "size": info["size"],
        "updated_at": info["mtime"],
        "download_url": "/api/companion/exe",
        "release_url": RELEASES_URL,
    }


@app.get("/api/companion/exe")
def download_companion_exe():
    """Legacy self-update download for old companions. Serves the copy that
    scripts/fetch_release.py mirrored (and verified) from GitHub Releases."""
    if not os.path.isfile(_EXE_PATH):
        raise HTTPException(status_code=404, detail="Companion binary not found.")
    return FileResponse(_EXE_PATH, media_type="application/octet-stream", filename="ForeverTicker.exe")


# ---------------------------------------------------------------------------
# Addon data feed (Data.lua)
# ---------------------------------------------------------------------------
def _lua_str(val) -> str:
    s = "" if val is None else str(val)
    out = ['"']
    for ch in s:
        code = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "[":
            out.append("\\x5b")
        elif ch == "]":
            out.append("\\x5d")
        elif ch == "\n" or ch == "\r" or code < 0x20 or code == 0x7F:
            out.append(" ")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _finite_float(val, default: float = 0.0) -> float:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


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
        net_c = int((res.get("total_live_c") or 0) if mode == "smart" else raw_c)
        roi_pct = _finite_float(res.get("roi_pct"), 0.0) if mode == "smart" else 0.0
        b_lines = []
        for b in res.get("brackets") or []:
            r_name = b.get("recipe_name") or b.get("name") or b.get("pattern_name") or ""
            cost_c = int((b.get("est_live_c") or 0) if mode == "smart" else (b.get("est_raw_c") or 0))
            b_lines.append(
                f"      {{ {int(b.get('from_skill') or 0)}, {int(b.get('to_skill') or 0)}, {_lua_str(r_name)}, "
                f"{int(b.get('est_crafts') or 0)}, {_lua_str(b.get('pattern_source') or 'Trainer')}, {cost_c}, "
                f"{int(b.get('est_recovery_c') or 0) if mode == 'smart' else 0}, {_lua_str(b.get('recovery_tag') or '')}, "
                f"{int(b.get('est_raw_c') or 0)} }},"
            )
        entries.append(
            f"    [{_lua_str(prof)}] = {{ raw_c = {raw_c}, rec_c = {rec_c}, "
            f"total_c = {net_c}, roi_pct = {roi_pct:.1f}, brackets = {{\n" + "\n".join(b_lines) + "\n    } },"
        )
    return "{\n" + "\n".join(entries) + "\n  }"


def _addon_avg7(conn, house_id: int, now_ts: int) -> dict[int, int]:
    """7-day average clean-floor (p5) price per item on this house, from Blizzard AH snapshots."""
    return {int(i): int(a or 0) for i, a in conn.execute(
        "SELECT item_id, AVG(p5_copper) FROM hourly_ticks WHERE house_id = ? AND ts >= ? AND p5_copper > 0 GROUP BY item_id",
        (house_id, now_ts - 7 * 86400),
    )}


def _addon_de_bands(conn, house_id: int) -> dict[str, list[tuple[int, int, int, int]]]:
    """Expected disenchant value per (kind, iLvl band) on this house: [(ilvl_min, ilvl_max, ev_c, forever_odds)].

    ev_c = average copper per disenchant after the 5% AH cut, at live material prices (7-day average when a
    material has no live price). forever_odds = 1 when the band's odds come mostly from logged WoW Forever
    results. The addon classifies items itself (quality, item level, weapon/armor) with GetItemInfo, so one
    small table covers every disenchantable item, listed on the AH or not.
    """
    _disenchant.refresh_observations(conn)
    out: dict[str, list[tuple[int, int, int, int]]] = {}
    for kind, bands in _disenchant.KINDS.items():
        rows = []
        for lo, hi, _outcomes in bands:
            prices = de_mat_prices(conn, house_id, _disenchant.model_mat_ids(kind, lo))
            unit = {i: (p[0] or p[1]) for i, p in prices.items() if (p[0] or p[1])}
            ev, _sd = _disenchant.expected_value(kind, lo, unit)
            model = _disenchant.band_model(kind, lo)
            rows.append((int(lo), int(hi), int(ev), 1 if model and model["source"] == "forever" else 0))
        out[kind] = rows
    return out


def _build_data_lua(conn, house_id: int) -> str:
    reg = house_region(house_id)
    now_ts = int(time.time())
    ticks = pricing.latest_ticks(conn, house_id)

    realm_map = {}
    if table_exists(conn, "tsm_realm"):
        realm_map = {r["item_id"]: r for r in conn.execute(
            "SELECT item_id, market_value, min_buyout, historical FROM tsm_realm WHERE house_id = ?", (house_id,))}
    reg_map = {}
    if table_exists(conn, "tsm_region"):
        reg_map = {r["item_id"]: r for r in conn.execute(
            "SELECT item_id, market_value, historical, sale_rate, sold_per_day FROM tsm_region WHERE region = ?", (reg,))}

    avg7 = _addon_avg7(conn, house_id, now_ts)

    lines = [
        f"-- ForeverTicker market data for house {house_id} ({HOUSES[house_id]})",
        "-- Pricing incorporates TradeSkillMaster (tradeskillmaster.com)",
        f"ForeverTickerData = {{ houseId = {house_id}, updatedAt = {now_ts}, updated = {now_ts}, items = {{",
    ]
    for iid in sorted(set(ticks) | set(realm_map) | set(reg_map)):
        t = ticks.get(iid)
        rm = realm_map.get(iid)
        rg = reg_map.get(iid)
        min_c = t[1] if t else (int(rm["min_buyout"] or 0) if rm else 0)
        p5_c = t[0] if t else (int(rm["market_value"] or 0) if rm and rm["market_value"] else min_c)
        lines.append(
            f"  [{iid}] = {{ min={min_c}, p5={p5_c}, qty={t[2] if t else 0}, ts={t[3] if t else now_ts}, "
            f"rm_mv={int(rm['market_value'] or 0) if rm else 0}, rm_hist={int(rm['historical'] or 0) if rm else 0}, "
            f"rg_mv={int(rg['market_value'] or 0) if rg else 0}, rg_hist={int(rg['historical'] or 0) if rg else 0}, "
            f"rg_rate={float(rg['sale_rate'] or 0.0) if rg else 0.0:.4f}, rg_spd={float(rg['sold_per_day'] or 0.0) if rg else 0.0:.2f}"
            + (f", a7={avg7[iid]}" if avg7.get(iid) else "") + " },"
        )
    lines.append("},")

    # Crafts: same recipes + cost math as the website (pricing.cost_recipe).
    # Row layout read by Core.lua: { batch_cost, batch_profit|nil, roi|nil, yield, 0, partial }
    book = _price_book(conn, house_id)
    best: dict[int, dict] = {}
    for rec in _recipes(conn):
        ev = pricing.cost_recipe(rec, book)
        out_id = ev["item_id"]
        if not out_id or ev["batch_cost_c"] <= 0:
            continue
        prev = best.get(out_id)
        if prev is None or (prev["missing_price"] and not ev["missing_price"]) or (
            prev["missing_price"] == ev["missing_price"] and (ev["batch_profit_c"] or 0) > (prev["batch_profit_c"] or 0)
        ):
            best[out_id] = ev
    lines.append("  crafts = {")
    for out_id in sorted(best):
        ev = best[out_id]
        partial = 1 if ev["missing_price"] else 0
        if ev["batch_profit_c"] is not None:
            roi = int(round(ev["batch_profit_c"] / ev["batch_cost_c"] * 100))
            lines.append(f"  [{out_id}] = {{{ev['batch_cost_c']},{ev['batch_profit_c']},{roi},{ev['yield_qty']},0,{partial}}},")
        else:
            lines.append(f"  [{out_id}] = {{{ev['batch_cost_c']},nil,nil,{ev['yield_qty']},0,{partial}}},")
    lines.append("  },")
    lines.append("  craft_reagents = {")
    for out_id in sorted(best):
        parts = [f"{{{b['item_id']},{b['qty']},{b['unit_copper']}}}" for b in best[out_id]["breakdown"] if b["item_id"]]
        if parts:
            lines.append(f"  [{out_id}] = {{{','.join(parts)}}},")
    lines.append("  },")

    # Crowd: median rollups from crowd.py. Row layout read by Core.lua:
    # { live_p5, live_min, live_qty, avg_24h, avg_3d, avg_7d, avg_30d, sold_7d_qty, sold_avg_7d, last_scan_ts }
    lines.append("  crowd = {")
    if table_exists(conn, "crowd_item_stats"):
        for cr in conn.execute(
            """
            SELECT item_id, live_p5_c, live_min_c, live_qty, avg_24h_c, avg_3d_c, avg_7d_c, avg_30d_c,
                   sold_7d_qty, sold_avg_7d_c, last_scan_ts
            FROM crowd_item_stats
            WHERE house_id = ? AND contributors_24h >= ? AND updated_at >= ?
            """,
            (house_id, CROWD_MIN_CONTRIBUTORS, now_ts - 30 * 86400),
        ):
            vals = ",".join(str(int(v or 0)) for v in tuple(cr)[1:])
            lines.append(f"    [{int(cr['item_id'])}] = {{ {vals} }},")
    lines.append("  },")
    # Disenchant value per (kind, iLvl band). Layout read by Core.lua: de_bands[kind] = { {ilvl_min, ilvl_max, ev_c, forever_odds}, ... }
    try:
        de_bands = _addon_de_bands(conn, house_id)
    except Exception as exc:  # never let the DE estimate break the whole addon feed
        print(f"[foreverticker] Data.lua de_bands failed: {exc}")
        de_bands = {}
    lines.append("  de_bands = {")
    for kind, rows in de_bands.items():
        lines.append(f"    {kind} = {{ " + ", ".join(f"{{{a},{b},{c},{d}}}" for a, b, c, d in rows) + " },")
    lines.append("  },")
    lines.append("  leveling = " + _format_leveling_map(conn, house_id, reg, "cheapest") + ",")
    lines.append("  leveling_smart = " + _format_leveling_map(conn, house_id, reg, "smart") + ",")
    lines.append("}")
    payload = "\n".join(lines) + "\n"
    if not payload.startswith("-- ForeverTicker market data for house ") or "ForeverTickerData = {" not in payload:
        raise ValueError("Generated Data.lua failed structural header check")
    return payload


def _data_lua(conn, house_id: int) -> tuple[str, str, bytes]:
    """(lua_text, etag, gzip_bytes), rebuilt only when the house's data changes."""
    version = _house_version(conn, house_id)
    crowd_ver = 0
    if table_exists(conn, "crowd_item_stats"):
        crowd_ver = conn.execute("SELECT MAX(updated_at) FROM crowd_item_stats WHERE house_id = ?", (house_id,)).fetchone()[0] or 0
    full_version = (version, crowd_ver, len(_recipes(conn)))

    def build():
        with _build_lock:
            txt = _build_data_lua(conn, house_id)
        raw = txt.encode("utf-8")
        return txt, '"' + hashlib.sha256(raw).hexdigest()[:32] + '"', gzip.compress(raw, 6)

    return _cached(("data_lua", house_id), full_version, build)


def _count_download(kind: str, house_id: int) -> None:
    try:
        conn = get_db()
        try:
            conn.execute(
                """
                INSERT INTO addon_downloads (day, kind, house_id, count) VALUES (?, ?, ?, 1)
                ON CONFLICT(day, kind, house_id) DO UPDATE SET count = count + 1
                """,
                (time.strftime("%Y-%m-%d", time.gmtime()), kind, house_id),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


@app.get("/api/addon/{house_id}.lua")
def api_addon_lua(house_id: int, request: Request):
    if house_id not in HOUSES:
        raise HTTPException(status_code=404, detail="Unknown house_id")
    conn = get_db()
    try:
        txt, etag, gz = _data_lua(conn, house_id)
    finally:
        conn.close()
    headers = {"ETag": etag, "Cache-Control": "no-cache", "Vary": "Accept-Encoding", "X-Content-Type-Options": "nosniff"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    _count_download("data_lua", house_id)
    if "gzip" in (request.headers.get("accept-encoding") or "").lower():
        return Response(content=gz, media_type="text/plain; charset=utf-8", headers={**headers, "Content-Encoding": "gzip"})
    return PlainTextResponse(txt, media_type="text/plain; charset=utf-8", headers=headers)


@app.get("/api/addon/file/{filename}")
def api_addon_file(filename: str):
    allowed = {
        "ForeverTicker.toc": "text/plain; charset=utf-8",
        "Core.lua": "text/plain; charset=utf-8",
        "icon.tga": "application/octet-stream",
    }
    if filename not in allowed:
        raise HTTPException(status_code=404, detail="Addon file not allowed")
    fpath = os.path.join(ADDON_DIR, filename)
    if not os.path.isfile(fpath):
        raise HTTPException(status_code=404, detail="Addon file missing")
    return FileResponse(fpath, media_type=allowed[filename], filename=filename)


@app.get("/api/addon/info")
def api_addon_info():
    addon_version, interface = _toc_fields()
    info = _exe_info()
    return {
        "version": addon_version,  # read by the website's addon modal
        "interface": interface,
        "addon_version": addon_version,
        "companion_version": (info or {}).get("version") or _source_companion_version(),
        "exe_available": True,
        "exe_url": RELEASE_EXE_URL,
        "release_url": RELEASES_URL,
        "exe_size": (info or {}).get("size", 0),
        "exe_sha256": (info or {}).get("sha256"),
        "source_available": True,
        "source_url": SOURCE_CS_URL,
        "houses": [{"house_id": k, "label": v} for k, v in HOUSES.items()],
    }


@app.get("/api/addon/download/{filename}")
def api_addon_download(filename: str):
    if filename == "ForeverTicker.exe":
        _count_download("exe", 0)
        return RedirectResponse(RELEASE_EXE_URL, status_code=302)
    if filename == "ForeverTickerApp.cs":
        return RedirectResponse(SOURCE_CS_URL, status_code=302)

    m_zip = re.match(r"^ForeverTicker-(\d+)\.zip$", filename)
    if m_zip:
        house_id = int(m_zip.group(1))
        if house_id not in HOUSES:
            raise HTTPException(status_code=404, detail="Unknown house_id")
        conn = get_db()
        try:
            txt, _etag, _gz = _data_lua(conn, house_id)
        finally:
            conn.close()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for fname in ("ForeverTicker.toc", "Core.lua", "icon.tga"):
                fpath = os.path.join(ADDON_DIR, fname)
                if os.path.isfile(fpath):
                    zf.write(fpath, f"ForeverTicker/{fname}")
            zf.writestr("ForeverTicker/Data.lua", txt.encode("utf-8"))
        _count_download("zip", house_id)
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        return Response(content=buf.getvalue(), media_type="application/zip", headers=headers)

    raise HTTPException(status_code=404, detail="Download file not found")


# ---------------------------------------------------------------------------
# Transparency page
# ---------------------------------------------------------------------------
@app.get("/transparency", response_class=HTMLResponse)
async def transparency_page():
    return r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>ForeverTicker — Transparency, Privacy &amp; Verification</title>
  <link rel="stylesheet" href="/static/transparency.css">
</head>
<body>
  <h1>ForeverTicker — Transparency, Privacy &amp; Verification</h1>
  <p>ForeverTicker is a free, ad-free, tracker-free hobby project built to give everyday World of Warcraft players and raiders fast access to real market and crafting data without paywalls or bloat.</p>
  <div class="card">
    <h2>Data Sources &amp; Live Market Vision</h2>
    <p><strong>Current Baseline (Blizzard API &amp; TSM):</strong> Server economy stats are currently populated at intervals using official <strong>Blizzard Auction House API</strong> snapshots and <strong>TradeSkillMaster (TSM)</strong> price feeds. Because external feeds only update on fixed intervals, there is always a natural lag between data dumps.</p>
    <p><strong>The End Goal (Opt-In Crowdsourced Live Feed):</strong> As more players opt in to sharing anonymized AH scan and buy/sold trade data, ForeverTicker bridges the gap between periodic dumps to deliver a near-live market tool. Crowd prices are medians across several contributors, and uploads far from the live AH price are discarded.</p>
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
    <p>ForeverTicker spans four tech stacks (Python/FastAPI backend, JS market terminal, WoW Lua addon, and C# Windows companion). AI coding tools were used as a co-pilot so one player could build this on personal time and keep it 100% free without ads or paywalls, while every formula, server pipeline, and in-game test is designed and owned directly by the project creator.</p>
    <p>All client-side source code (<code>addon/Core.lua</code> and <code>addon/ForeverTickerApp.cs</code>) is public on <a href="https://github.com/ForeverTicker/ForeverTicker">GitHub</a>. Official Windows releases are compiled only on GitHub's public runners, with SHA-256 checksums, a signed checksum file, and cryptographic build provenance attestations. The companion's self-updater downloads only from GitHub Releases and refuses any file whose signature doesn't match the key built into it.</p>
  </div>
  <div class="card" id="sharing">
    <h2>Exactly What the Addon Shares, and Why</h2>
    <p><strong>One switch, off until you say yes.</strong> In game, the first-time prompt or <code>/ft</code> has a single "Share anonymous market &amp; game data" switch. Nothing leaves your PC unless it's on <em>and</em> the companion app is running. The goal: a WoW Forever market that updates like a live stock ticker, built from what players actually see, instead of waiting for hourly snapshots.</p>
    <table class="share">
      <tr><th>What</th><th>Exactly what is sent</th><th>Why, and what we do with it</th></tr>
      <tr><td>AH prices you scan</td><td>Item ID, lowest price, typical (5th-cheapest) price, quantity listed, time of the scan</td><td>Live prices between Blizzard's hourly snapshots. Combined with other players' scans (median of several) into the 15-minute, 24h, 3d, 7d and 30d prices on the market terminal and in tooltips.</td></tr>
      <tr><td>Your AH buys, sales and posts</td><td>Buy / sell / post, item ID, quantity, price per unit, total, the 5% AH cut, what you received, time</td><td>What things <em>really</em> sell for (not just what they're listed at) and how fast: the "sold per day" sell rate. Used for profit after the AH cut, liquidity warnings ("slow seller"), and how many crafts the leveling guide expects you can resell.</td></tr>
      <tr><td>Items you sell to vendors</td><td>Item ID, quantity, vendor sell price per unit, time</td><td>The <strong>vendor rate</strong>: how many of each item players vendor per day, next to the AH sell rate. Shows how much supply leaves the game through vendors and which items aren't worth posting, and confirms WoW Forever's vendor prices. Shown per realm as units per day over the last 7 days.</td></tr>
      <tr><td>Disenchant results</td><td>The disenchanted item's ID, the enchanting materials and how many of each, time</td><td>Real WoW Forever disenchant odds. No verified Forever table exists, so these replace the old Classic stand-in odds (<a href="/api/disenchant/observed">see how much data backs each item-level band</a>). Used in disenchant value, crafting and the Smart leveling mode.</td></tr>
      <tr><td>Recipe colors at your skill</td><td>Profession, your skill number in it, recipe name, its output item ID, its color (orange / yellow / green / gray), time</td><td>The skill ranges where each recipe stops giving skill-ups. Blizzard doesn't publish these for WoW Forever; the leveling guide needs them to plan the cheapest route.</td></tr>
      <tr><td>Trainer windows</td><td>Profession, recipe name, skill needed, training cost, time</td><td>Which recipes are trainer-taught and what they cost, so routes include training fees instead of guessing.</td></tr>
      <tr><td>Vendor windows</td><td>Item ID, price, stack size, whether stock is limited, time</td><td>Which reagents vendors sell in WoW Forever and for how much, so craft costs use the cheaper of vendor or AH.</td></tr>
    </table>
    <p>Every upload also says which realm and faction (e.g. "US PvP &bull; Alliance") it's from, since prices differ by realm.</p>
    <p class="never"><strong>Never sent or stored:</strong> character, guild or account names, BattleTag, your gold balance, inventory or bank, chat, where you are in the world, NPC or player names, Windows username or file paths, or your IP address.</p>
    <h2>How It Stays Anonymous</h2>
    <ul>
      <li><strong>No accounts, no IDs.</strong> The addon and companion have no user ID, install ID or login. The companion only identifies itself by version number.</li>
      <li><strong>A tag that dies at midnight.</strong> To stop spam and to count how many <em>different</em> players reported something, each upload gets a random tag made from a one-way hash of your connection's IP and a secret key. That key exists only in the server's memory and is replaced every day (and on every restart), and is never written to disk. Once it's replaced, nobody, including us, can link that day's tag to an IP or to any other day's uploads. The IP itself is never stored.</li>
      <li><strong>Only totals are shown.</strong> The website and addon show medians, counts and rates across players, never one player's rows.</li>
      <li><strong>Cleaned before use.</strong> Prices far from the live AH, impossible numbers, and vendor sales at the wrong price are thrown out; one player can't move a median alone.</li>
      <li><strong>Kept:</strong> raw AH scans and vendor sales for 35 days; trades, disenchant results and game facts as long-term market history.</li>
      <li><strong>Turning it off</strong> stops all sharing and deletes anything still waiting on your PC. Because uploads aren't linked to you, there's no way for us to find "your" past rows to delete them; they're already anonymous.</li>
    </ul>
  </div>
  <div class="card">
    <h2>Website Privacy &amp; Blizzard Policy Compliance</h2>
    <ul>
      <li><strong>No ads, no third-party trackers, no accounts:</strong> No Google Analytics, ad pixels, or tracking cookies. The server keeps first-party request logs (page path, user agent, and a daily-rotating salted hash instead of your IP) for 30 days to count visitors and stop abuse.</li>
      <li><strong>Strict file-only boundary:</strong> <code>ForeverTicker.exe</code> never reads WoW memory, injects DLLs, or automates inputs. It only reads/writes plain <code>.lua</code> files inside <code>SavedVariables</code> and <code>Interface\AddOns\ForeverTicker</code>. The addon only reads windows you open yourself; it never clicks, buys, sells or trains anything.</li>
    </ul>
  </div>
  <div class="card">
    <h2>Verify <code>ForeverTicker.exe</code> Before Running</h2>
    <p>Download only from <a href="https://github.com/ForeverTicker/ForeverTicker/releases/latest">GitHub Releases</a>, then:</p>
    <pre>Get-FileHash .\ForeverTicker.exe -Algorithm SHA256
gh attestation verify .\ForeverTicker.exe -R ForeverTicker/ForeverTicker</pre>
  </div>
  <p><a href="/">&larr; Back to ForeverTicker Market Terminal</a></p>
</body>
</html>"""
