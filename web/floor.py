"""ForeverTicker Floor uploads: the shape the companion app sends, and the checks
every upload passes before anything is stored. Pure (no database), shared by the
site (web/api.py, which only queues uploads) and server/floor_ingest.py (which
files them into the crowd tables).

What is sent is listed field by field in PRIVACY.md section 3; change both together.

Upload format 1 (JSON, UTF-8):

    {
      "v": 1,
      "install": "<random UUID made by the app on first run>",
      "house": 110,                       # realm + faction auction house
      "app": "2.0.0", "addon": "2.0.0",
      "scans":        [ {"at": <unix>, "items": [[item, min_c, p5_c, qty], ...]} ],
      "trades":       [ [at, "buy"|"sell"|"post", item, qty, unit_c] ],
      "disenchants":  [ [at, src_item, [[mat_item, qty], ...], camp?] ],   -- camp (addon 2.3 beta.12+):
                      1 Arcane Salvager on, 0 off, 2 unsure; missing from older addons
      "skills":       [ [at, profession, skill, color, recipe_id|0, item_id|0, recipe_name] ],
      "trainers":     [ [at, profession, cost_c, skill_req, recipe_id|0, item_id|0, recipe_name] ],
      "vendors":      [ [at, item, price_c, stack, limited] ],
      "vendor_sales": [ [at, item, qty, unit_c] ]
    }

Every list is optional. color: 0 orange, 1 yellow, 2 green, 3 gray. Rows that
fail a check are dropped one by one (counted, not stored); an envelope that fails
rejects the whole upload.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid

FORMAT = 1
MAX_BODY = 2_000_000             # a full AH scan of every item is ~400 KB
MAX_UPLOADS_PER_HOUR = 12        # per install; the app syncs every 10 minutes at most
MAX_BACKLOG = 5000               # inbox rows waiting for floor_ingest.py
MAX_ROWS = 50_000                # per list

MAX_AGE_S = 30 * 86400           # trades, disenchants, game facts: last 30 days
SCAN_MAX_AGE_S = 86400           # AH scans older than a day are no longer news
FUTURE_SLACK_S = 600             # clocks drift
MAX_COPPER = 10 ** 11            # 10 million gold
MAX_ITEM = 10_000_000
PROFESSIONS = {"Alchemy", "Blacksmithing", "Cooking", "Enchanting", "Engineering", "First Aid",
               "Fishing", "Herbalism", "Leatherworking", "Mining", "Skinning", "Tailoring"}

KINDS = ("scan", "trade", "disenchant", "skill", "trainer", "vendor", "vendor_sale", "recipe")
_VERSION = re.compile(r"^[0-9A-Za-z.+_-]{1,32}$")


class Rejected(ValueError):
    pass


def check_envelope(body: bytes) -> dict:
    """The parts of an upload the site checks before queueing it."""
    try:
        up = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Rejected("Not JSON.")
    if not isinstance(up, dict) or up.get("v") != FORMAT:
        raise Rejected("Unknown upload format; update the ForeverTicker app.")
    try:
        install = uuid.UUID(str(up.get("install")))
    except ValueError:
        raise Rejected("Missing install ID.")
    if install.version != 4:
        raise Rejected("Install ID must be a random (version 4) UUID.")
    house = up.get("house")
    if not isinstance(house, int) or isinstance(house, bool):
        raise Rejected("Missing realm.")
    out = {"install": str(install), "house": house}
    for k in ("app", "addon"):
        v = up.get(k)
        if v is not None and (not isinstance(v, str) or not _VERSION.match(v)):
            raise Rejected(f"Bad {k} version.")
        out[k] = v
    for k in ("scans", "trades", "disenchants", "skills", "trainers", "vendors", "vendor_sales", "recipes"):
        if k in up and not isinstance(up[k], list):
            raise Rejected(f"{k} must be a list.")
    return out


def _int(v, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v):
        return None
    v = int(v)
    return v if lo <= v <= hi else None


def _when(v, now: int, max_age: int):
    return _int(v, now - max_age, now + FUTURE_SLACK_S)


def _name(v):
    return v.strip()[:120] if isinstance(v, str) and v.strip() else None


def dedupe(install: str, kind: str, row) -> str:
    """Same in-game event uploaded twice (app restarts, retries) -> same key."""
    return hashlib.sha256(f"{install}|{kind}|{json.dumps(row, separators=(',', ':'))}".encode()).hexdigest()[:32]


def parse(up: dict, now: int) -> dict:
    """{kind: {"rows": [clean tuples], "sent": n}} for every kind present."""
    out = {}

    def take(kind, raw, clean):
        rows = []
        raw = raw[:MAX_ROWS] if isinstance(raw, list) else []
        for r in raw:
            c = clean(r)
            if c is not None:
                rows.append(c)
        if raw:
            out.setdefault(kind, {"rows": [], "sent": 0})
            out[kind]["rows"] += rows
            out[kind]["sent"] += len(raw)

    # AH scans: (at, item, min_c, p5_c, qty)
    for scan in (up.get("scans") or [])[:20]:
        if not isinstance(scan, dict):
            continue
        at = _when(scan.get("at"), now, SCAN_MAX_AGE_S)

        def clean_scan(r, at=at):
            if at is None or not isinstance(r, list) or len(r) != 4:
                return None
            item, lo, p5, qty = _int(r[0], 1, MAX_ITEM), _int(r[1], 1, MAX_COPPER), _int(r[2], 1, MAX_COPPER), _int(r[3], 1, 10 ** 6)
            if None in (item, lo, p5, qty) or lo > p5:
                return None
            return (at, item, lo, p5, qty)
        take("scan", scan.get("items"), clean_scan)

    def clean_trade(r):
        if not isinstance(r, list) or len(r) != 5 or r[1] not in ("buy", "sell", "post"):
            return None
        at, item, qty, unit = _when(r[0], now, MAX_AGE_S), _int(r[2], 1, MAX_ITEM), _int(r[3], 1, 10_000), _int(r[4], 1, MAX_COPPER)
        return None if None in (at, item, qty, unit) else (at, r[1], item, qty, unit)
    take("trade", up.get("trades"), clean_trade)

    def clean_de(r):
        if not isinstance(r, list) or len(r) not in (3, 4) or not isinstance(r[2], list) or not 1 <= len(r[2]) <= 4:
            return None
        camp = None
        if len(r) == 4:
            camp = _int(r[3], 0, 2)
            if camp is None:
                return None
        at, src = _when(r[0], now, MAX_AGE_S), _int(r[1], 1, MAX_ITEM)
        mats = []
        for m in r[2]:
            if not isinstance(m, list) or len(m) != 2:
                return None
            mat, q = _int(m[0], 1, MAX_ITEM), _int(m[1], 1, 20)
            if None in (mat, q):
                return None
            mats.append((mat, q))
        return None if None in (at, src) else (at, src, tuple(sorted(mats)), camp)
    take("disenchant", up.get("disenchants"), clean_de)

    def clean_skill(r):
        if not isinstance(r, list) or len(r) != 7 or r[1] not in PROFESSIONS:
            return None
        at, skill, color = _when(r[0], now, MAX_AGE_S), _int(r[2], 1, 450), _int(r[3], 0, 3)
        rid, item, name = _int(r[4], 0, MAX_ITEM), _int(r[5], 0, MAX_ITEM), _name(r[6])
        if None in (at, skill, color, rid, item) or not (rid or item or name):
            return None
        return (at, r[1], skill, color, rid, item, name)
    take("skill", up.get("skills"), clean_skill)

    def clean_trainer(r):
        if not isinstance(r, list) or len(r) != 7 or r[1] not in PROFESSIONS:
            return None
        at, cost, req = _when(r[0], now, MAX_AGE_S), _int(r[2], 0, MAX_COPPER), _int(r[3], 0, 450)
        rid, item, name = _int(r[4], 0, MAX_ITEM), _int(r[5], 0, MAX_ITEM), _name(r[6])
        if None in (at, cost, req, rid, item) or not (rid or item or name):
            return None
        return (at, r[1], cost, req, rid, item, name)
    take("trainer", up.get("trainers"), clean_trainer)

    def clean_vendor(r):
        if not isinstance(r, list) or len(r) != 5 or r[4] not in (0, 1, True, False):
            return None
        at, item, price, stack = _when(r[0], now, MAX_AGE_S), _int(r[1], 1, MAX_ITEM), _int(r[2], 1, MAX_COPPER), _int(r[3], 1, 1000)
        return None if None in (at, item, price, stack) else (at, item, price, stack, bool(r[4]))
    take("vendor", up.get("vendors"), clean_vendor)

    def clean_vsale(r):
        if not isinstance(r, list) or len(r) != 4:
            return None
        at, item, qty, unit = _when(r[0], now, MAX_AGE_S), _int(r[1], 1, MAX_ITEM), _int(r[2], 1, 10_000), _int(r[3], 1, MAX_COPPER)
        return None if None in (at, item, qty, unit) else (at, item, qty, unit)
    take("vendor_sale", up.get("vendor_sales"), clean_vsale)

    # What a recipe takes, as a player's profession window shows it:
    # (at, profession, recipe_id|0, item_id|0, name, ((item, qty), ...))
    def clean_recipe(r):
        if not isinstance(r, list) or len(r) != 6 or r[1] not in PROFESSIONS or not isinstance(r[5], list):
            return None
        at, rid, item, name = _when(r[0], now, MAX_AGE_S), _int(r[2], 0, MAX_ITEM), _int(r[3], 0, MAX_ITEM), _name(r[4])
        if None in (at, rid, item) or not (rid or item or name) or not 1 <= len(r[5]) <= 8:
            return None
        mats = {}
        for m in r[5]:
            if not isinstance(m, list) or len(m) != 2:
                return None
            mat, q = _int(m[0], 1, MAX_ITEM), _int(m[1], 1, 100)
            if None in (mat, q) or mat in mats:
                return None
            mats[mat] = q
        return (at, r[1], rid, item, name, tuple(sorted(mats.items())))
    take("recipe", up.get("recipes"), clean_recipe)
    return out


def changed_scan_rows(rows: list[tuple], latest: dict[int, tuple[int, int, int]]) -> list[tuple]:
    """Scan rows whose price or quantity differs from market.price_latest {item: (min, p5, qty)};
    unchanged items in a full scan are not stored again. Newest row per item wins."""
    newest: dict[int, tuple] = {}
    for r in rows:
        if r[1] not in newest or r[0] > newest[r[1]][0]:
            newest[r[1]] = r
    return [r for item, r in sorted(newest.items()) if latest.get(item) != (r[2], r[3], r[4])]


def check_disenchant(row: tuple, kind: str | None, allowed: dict[int, int], forever_mats=frozenset()) -> bool:
    """A disenchant result is kept only when the source can be disenchanted and every
    material (and quantity) is one a disenchant of that kind and level can give. Enchanting
    materials that exist only in WoW: Forever (Malleable Essence...) have no Classic tier to check
    against: they're accepted in any band, up to 12 a disenchant, so the tables can learn them."""
    if kind is None:
        return False
    for mat, q in row[2]:
        if mat in allowed:
            if q > allowed[mat]:
                return False
        elif mat in forever_mats:
            if q > 12:
                return False
        else:
            return False
    return True
