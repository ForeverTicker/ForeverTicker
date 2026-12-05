"""WoW Forever game facts that Blizzard's API doesn't publish, learned from opt-in addon logs.

Players who enable "Share game data" in /ft log three kinds of facts from their own game UI:

  skill   — a recipe's difficulty color at the player's current skill (profession window)
            -> the recipe's yellow / green / gray skill thresholds
  trainer — a recipe a profession trainer teaches, the skill it needs and its training cost
            -> which recipes are trainer-taught (vs patterns), learn skill, training cost
  vendor  — an item a vendor sells and its price
            -> which reagents can be bought from vendors in WoW Forever, at what price
  vsale   — an item the player sold TO a vendor: item, quantity, sell price per unit
            -> the "vendor rate": how many of each item players vendor per day (like the AH
               sell rate, but for supply that leaves the game through vendors)

No names of characters, guilds or accounts are ever sent; rows hold game data only. Uploads go
through crowd.py (same salted, daily-rotating contributor ID and rate limit as AH scans).

apply_to_db() turns the raw observations into:
  * master_recipes learn/yellow/green/gray (skill_src = 'forever')
  * forever_trainer_recipes (profession, name, learn_skill, cost_c)
  * forever_vendor_items (item_id, unit_price_c, limited)
"""
from __future__ import annotations

import statistics
import time
from typing import Any

PROFESSIONS = {
    "alchemy", "blacksmithing", "cooking", "enchanting", "engineering", "first aid", "fishing",
    "herbalism", "leatherworking", "mining", "skinning", "tailoring",
}
MAX_SKILL = 300
MAX_VENDOR_SELL_C = 10_000_000  # 1,000g per unit sanity ceiling
VENDOR_RATE_DAYS = 7
APPLY_TTL_S = 600
_last_apply = {"at": 0.0}

SCHEMA = """
CREATE TABLE IF NOT EXISTS forever_skill_obs (
    profession TEXT NOT NULL, recipe_name TEXT NOT NULL, out_item_id INTEGER NOT NULL DEFAULT 0,
    skill INTEGER NOT NULL, color INTEGER NOT NULL,          -- 0 orange, 1 yellow, 2 green, 3 gray
    contrib_hash TEXT NOT NULL, obs_ts INTEGER NOT NULL, received_at INTEGER NOT NULL,
    UNIQUE (profession, recipe_name, skill, color, contrib_hash)
);
CREATE TABLE IF NOT EXISTS forever_trainer_obs (
    profession TEXT NOT NULL, recipe_name TEXT NOT NULL, req_skill INTEGER NOT NULL, cost_c INTEGER NOT NULL,
    contrib_hash TEXT NOT NULL, obs_ts INTEGER NOT NULL, received_at INTEGER NOT NULL,
    UNIQUE (profession, recipe_name, req_skill, cost_c, contrib_hash)
);
CREATE TABLE IF NOT EXISTS forever_vendor_obs (
    item_id INTEGER NOT NULL, price_c INTEGER NOT NULL, stack INTEGER NOT NULL, limited INTEGER NOT NULL,
    contrib_hash TEXT NOT NULL, obs_ts INTEGER NOT NULL, received_at INTEGER NOT NULL,
    UNIQUE (item_id, price_c, stack, limited, contrib_hash)
);
CREATE TABLE IF NOT EXISTS forever_vendor_sales (
    house_id INTEGER NOT NULL, item_id INTEGER NOT NULL, qty INTEGER NOT NULL, unit_c INTEGER NOT NULL,
    contrib_hash TEXT NOT NULL, obs_ts INTEGER NOT NULL, received_at INTEGER NOT NULL,
    UNIQUE (house_id, item_id, qty, unit_c, obs_ts, contrib_hash)
);
CREATE INDEX IF NOT EXISTS idx_fvs_item ON forever_vendor_sales (house_id, item_id, obs_ts);
CREATE TABLE IF NOT EXISTS forever_trainer_recipes (
    profession TEXT NOT NULL, name TEXT NOT NULL, learn_skill INTEGER NOT NULL, cost_c INTEGER NOT NULL,
    n INTEGER NOT NULL, PRIMARY KEY (profession, name)
);
CREATE TABLE IF NOT EXISTS forever_vendor_items (
    item_id INTEGER PRIMARY KEY, unit_price_c INTEGER NOT NULL, limited INTEGER NOT NULL, n INTEGER NOT NULL
);
"""


def init_schema(conn) -> None:
    conn.executescript(SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(master_recipes)")} if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='master_recipes'").fetchone() else set()
    if cols and "skill_src" not in cols:
        conn.execute("ALTER TABLE master_recipes ADD COLUMN skill_src TEXT")
    conn.commit()


def _clean(s: Any, n: int = 80) -> str:
    return " ".join(str(s or "").split())[:n]


def parse_row(row, now_ts: int):
    """['skill'|'trainer'|'vendor'|'vsale', ts, fields...] -> (table, values) or None. Strict: anything odd is dropped."""
    if not isinstance(row, (list, tuple)) or len(row) < 2:
        return None
    kind = str(row[0])
    try:
        ts = int(row[1])
    except (TypeError, ValueError):
        return None
    if ts > now_ts + 300 or ts < now_ts - 30 * 86400:
        return None
    f = list(row[2:])
    try:
        if kind == "skill" and len(f) == 5:
            prof, skill, out_id, color, name = _clean(f[0]).lower(), int(f[1]), int(f[2]), int(f[3]), _clean(f[4])
            if prof in PROFESSIONS and 1 <= skill <= MAX_SKILL and 0 <= color <= 3 and name and 0 <= out_id < 10_000_000:
                return "forever_skill_obs", (prof, name, out_id, skill, color, ts)
        elif kind == "trainer" and len(f) == 4:
            prof, req, cost, name = _clean(f[0]).lower(), int(f[1]), int(f[2]), _clean(f[3])
            if prof in PROFESSIONS and 0 <= req <= MAX_SKILL and 0 <= cost <= 10_000_000 and name:
                return "forever_trainer_obs", (prof, name, req, cost, ts)
        elif kind == "vendor" and len(f) == 4:
            item_id, price, stack, limited = int(f[0]), int(f[1]), int(f[2]), int(f[3])
            if 0 < item_id < 10_000_000 and 0 < price <= 100_000_000 and 1 <= stack <= 1000 and limited in (0, 1):
                return "forever_vendor_obs", (item_id, price, stack, limited, ts)
        elif kind == "vsale" and len(f) == 3:
            item_id, qty, unit = int(f[0]), int(f[1]), int(f[2])
            if 0 < item_id < 10_000_000 and 1 <= qty <= 1000 and 0 < unit <= MAX_VENDOR_SELL_C:
                return "forever_vendor_sales", (item_id, qty, unit, ts)
    except (TypeError, ValueError):
        return None
    return None


def store_rows(conn, rows, contrib_hash: str, now_ts: int, house_id: int = 0) -> int:
    saved = 0
    for row in rows:
        parsed = parse_row(row, now_ts)
        if not parsed:
            continue
        table, vals = parsed
        if table == "forever_vendor_sales":
            if house_id <= 0:
                continue  # vendor rate is per realm
            vals = (house_id, *vals)
        cols = {
            "forever_skill_obs": "(profession, recipe_name, out_item_id, skill, color, obs_ts, contrib_hash, received_at)",
            "forever_trainer_obs": "(profession, recipe_name, req_skill, cost_c, obs_ts, contrib_hash, received_at)",
            "forever_vendor_obs": "(item_id, price_c, stack, limited, obs_ts, contrib_hash, received_at)",
            "forever_vendor_sales": "(house_id, item_id, qty, unit_c, obs_ts, contrib_hash, received_at)",
        }[table]
        cur = conn.execute(
            f"INSERT OR IGNORE INTO {table} {cols} VALUES ({','.join('?' * (len(vals) + 2))})",
            (*vals, contrib_hash, now_ts),
        )
        saved += max(0, cur.rowcount)
    return saved


def _threshold(obs: list[tuple[int, int]], color: int) -> int | None:
    """Skill at which a recipe turns `color` or above, from (skill, color) observations.

    Lower bound L = highest skill seen below that color, upper bound U = lowest skill seen at it or above.
    Exact when a player was right at the change (U = L + 1); otherwise the middle of the gap.
    """
    below = [s for s, c in obs if c < color]
    at = [s for s, c in obs if c >= color]
    if not at:
        return None
    u = min(at)
    lows = [s for s in below if s < u]
    if not lows:
        return u
    lo = max(lows)
    return u if u - lo <= 1 else (lo + 1 + u) // 2


def infer_skill_levels(conn) -> dict[tuple[str, str], dict[str, int | None]]:
    by_recipe: dict[tuple[str, str], list[tuple[int, int]]] = {}
    for prof, name, skill, color in conn.execute(
        "SELECT profession, recipe_name, skill, color FROM forever_skill_obs"
    ):
        by_recipe.setdefault((prof, name.lower()), []).append((int(skill), int(color)))
    out = {}
    for key, obs in by_recipe.items():
        out[key] = {"yellow": _threshold(obs, 1), "green": _threshold(obs, 2), "gray": _threshold(obs, 3),
                    "n": len(obs)}
    return out


def apply_to_db(conn, force: bool = False) -> dict[str, int]:
    """Refresh the derived Forever tables from the raw observations (at most every APPLY_TTL_S)."""
    now = time.time()
    if not force and now - _last_apply["at"] < APPLY_TTL_S:
        return {}
    _last_apply["at"] = now
    stats = {"skills": 0, "trainer": 0, "vendor": 0}

    # Trainer recipes: most-reported skill requirement, median cost
    trainer: dict[tuple[str, str], dict[str, list[int]]] = {}
    for prof, name, req, cost in conn.execute(
        "SELECT profession, recipe_name, req_skill, cost_c FROM forever_trainer_obs"
    ):
        t = trainer.setdefault((prof, name), {"req": [], "cost": []})
        t["req"].append(int(req))
        t["cost"].append(int(cost))
    with conn:
        conn.execute("DELETE FROM forever_trainer_recipes")
        for (prof, name), t in trainer.items():
            learn = statistics.mode(t["req"]) if t["req"] else 0
            conn.execute("INSERT INTO forever_trainer_recipes VALUES (?, ?, ?, ?, ?)",
                         (prof, name, learn, int(statistics.median(t["cost"])), len(t["req"])))
            stats["trainer"] += 1

    # Vendor items: median unit price; "limited" if most sightings were limited-stock
    vend: dict[int, dict[str, list]] = {}
    for item_id, price, stack, limited in conn.execute(
        "SELECT item_id, price_c, stack, limited FROM forever_vendor_obs"
    ):
        v = vend.setdefault(int(item_id), {"unit": [], "lim": []})
        v["unit"].append(price / max(1, stack))
        v["lim"].append(int(limited))
    with conn:
        conn.execute("DELETE FROM forever_vendor_items")
        for item_id, v in vend.items():
            conn.execute("INSERT INTO forever_vendor_items VALUES (?, ?, ?, ?)",
                         (item_id, max(1, int(round(statistics.median(v["unit"])))),
                          1 if sum(v["lim"]) * 2 > len(v["lim"]) else 0, len(v["unit"])))
            stats["vendor"] += 1

    # Recipe skill levels from colors (+ learn skill from trainers), written onto master_recipes
    skills = infer_skill_levels(conn)
    learn = {k: v for k, v in ((key, conn.execute(
        "SELECT learn_skill FROM forever_trainer_recipes WHERE profession = ? AND lower(name) = ?", key
    ).fetchone()) for key in set(skills) | {(p, n.lower()) for p, n in trainer})}
    rows = conn.execute(
        "SELECT recipe_id, lower(profession), lower(name), learn_skill, yellow_skill, green_skill, gray_skill "
        "FROM master_recipes"
    ).fetchall()
    updates = []
    for rid, prof, name, l0, y0, g0, gr0 in rows:
        key = (prof, name)
        sk = skills.get(key)
        lr = learn.get(key)
        if not sk and not lr:
            continue
        new = [l0, y0, g0, gr0]
        if lr:
            new[0] = int(lr[0])
        if sk:
            for i, k in ((1, "yellow"), (2, "green"), (3, "gray")):
                if sk[k] is not None:
                    new[i] = sk[k]
        # keep thresholds ordered; a recipe is orange from its learn skill
        if all(v is not None for v in new):
            new[1] = max(new[1], new[0])
            new[2] = max(new[2], new[1])
            new[3] = max(new[3], new[2])
        if new != [l0, y0, g0, gr0]:
            updates.append((*new, rid))
    if updates:
        with conn:
            conn.executemany(
                "UPDATE master_recipes SET learn_skill = ?, yellow_skill = ?, green_skill = ?, gray_skill = ?, "
                "skill_src = 'forever' WHERE recipe_id = ?", updates)
    stats["skills"] = len(updates)
    return stats


def trainer_recipe(conn, profession: str, name: str):
    """(learn_skill, cost_c) if WoW Forever players saw a trainer teach this recipe, else None."""
    try:
        r = conn.execute(
            "SELECT learn_skill, cost_c FROM forever_trainer_recipes WHERE profession = ? AND lower(name) = ?",
            (profession.lower(), name.lower()),
        ).fetchone()
    except Exception:
        return None
    return (int(r[0]), int(r[1])) if r else None


def vendor_items(conn) -> dict[int, int]:
    """item_id -> unit price for items WoW Forever vendors sell in unlimited supply."""
    try:
        return {int(i): int(p) for i, p in conn.execute(
            "SELECT item_id, unit_price_c FROM forever_vendor_items WHERE limited = 0")}
    except Exception:
        return {}


def vendor_rate(conn, house_id: int, item_id: int, now_ts: int | None = None) -> dict:
    """How many of an item players sold to vendors on this realm: units/day over the last 7 days.

    Like the AH sell rate, but for supply leaving the game through vendors. Rows whose unit price differs
    from the most-reported one are ignored (vendor sell prices are fixed), which drops bad or fake uploads.
    `reporters` is the number of distinct daily contributor IDs, so one busy player can't look like a crowd.
    """
    now_ts = int(now_ts or time.time())
    since = now_ts - VENDOR_RATE_DAYS * 86400
    try:
        rows = conn.execute(
            "SELECT qty, unit_c, contrib_hash FROM forever_vendor_sales WHERE house_id = ? AND item_id = ? AND obs_ts >= ?",
            (house_id, item_id, since),
        ).fetchall()
    except Exception:
        rows = []
    if not rows:
        return {"units_per_day": 0.0, "units_7d": 0, "sales_7d": 0, "reporters_7d": 0, "unit_sell_c": None}
    unit = statistics.mode(int(r[1]) for r in rows)
    good = [r for r in rows if int(r[1]) == unit]
    units = sum(int(r[0]) for r in good)
    return {
        "units_per_day": round(units / VENDOR_RATE_DAYS, 2),
        "units_7d": units,
        "sales_7d": len(good),
        "reporters_7d": len({r[2] for r in good}),
        "unit_sell_c": unit,
    }
