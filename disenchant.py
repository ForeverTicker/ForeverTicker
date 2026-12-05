"""Disenchanting tables and expected-value / batch-risk math for WoW Forever (single source of truth).

Used by:
  * /api/ticker            -> "disenchant" block on the item screen (real iLvl/quality/class from the
                              Blizzard WoW Forever item API, static-forever namespace)
  * /api/disenchant/...    -> the Leveling-page DE Shuffle calculator
  * leveling.py            -> Smart-mode DE recovery estimate

DE ODDS SOURCE: WoW Forever's disenchant tables are not published by Blizzard's API, and as of Dec 2026 no
Forever-specific source had verified ones (community guides reuse Classic numbers). Real Forever results
logged by the opt-in addon (crowd_de_events) are the source of truth. Until a band has enough of them, the
Classic 1.12 table stands in as a weak, clearly-labelled prior (PRIOR_STRENGTH = 20 virtual DEs), so
Forever data is 80% of the odds after 80 logged DEs. Forever has no Enchanting skill requirement to
disenchant. Arcane Salvager bonus is not separated out.
"""
from __future__ import annotations

import bisect
import math
import random
from typing import Any

AH_CUT = 0.05
MIN_BATCH = 10          # baseline: below ~10 DEs the result is mostly luck
MAX_BATCH = 1000
SEED = 1337             # fixed seed -> stable numbers between refreshes

TABLE_SOURCE = "Classic 1.12 disenchant tables (Warcraft Wiki) — provisional for WoW Forever"
TABLE_WARNING = ("WoW Forever is new, so its disenchant odds aren't verified yet. These use the Classic 1.12 "
                 "tables and don't include the Arcane Salvager bonus. Estimates will get more accurate as "
                 "Forever data comes in.")

ITEM_NAMES: dict[int, str] = {
    10940: "Strange Dust", 11083: "Soul Dust", 11137: "Vision Dust", 11176: "Dream Dust", 16204: "Illusion Dust",
    10938: "Lesser Magic Essence", 10939: "Greater Magic Essence",
    10998: "Lesser Astral Essence", 11082: "Greater Astral Essence",
    11134: "Lesser Mystic Essence", 11135: "Greater Mystic Essence",
    11174: "Lesser Nether Essence", 11175: "Greater Nether Essence",
    16202: "Lesser Eternal Essence", 16203: "Greater Eternal Essence",
    10978: "Small Glimmering Shard", 11084: "Large Glimmering Shard",
    11138: "Small Glowing Shard", 11139: "Large Glowing Shard",
    11177: "Small Radiant Shard", 11178: "Large Radiant Shard",
    14343: "Small Brilliant Shard", 14344: "Large Brilliant Shard",
    20725: "Nexus Crystal",
}

Outcome = tuple[int, float, int, int]          # (item_id, prob, qty_min, qty_max)
Band = tuple[int, int, list[Outcome]]          # (ilvl_min, ilvl_max, outcomes)

ARMOR_BANDS: list[Band] = [
    (5, 15,  [(10940, 0.80, 1, 2), (10938, 0.20, 1, 2)]),
    (16, 20, [(10940, 0.75, 2, 3), (10939, 0.20, 1, 2), (10978, 0.05, 1, 1)]),
    (21, 25, [(10940, 0.75, 4, 6), (10998, 0.15, 1, 2), (10978, 0.10, 1, 1)]),
    (26, 30, [(11083, 0.75, 1, 2), (11082, 0.20, 1, 2), (11084, 0.05, 1, 1)]),
    (31, 35, [(11083, 0.75, 2, 5), (11134, 0.20, 1, 2), (11138, 0.05, 1, 1)]),
    (36, 40, [(11137, 0.75, 1, 2), (11135, 0.20, 1, 2), (11139, 0.05, 1, 1)]),
    (41, 45, [(11137, 0.75, 2, 5), (11174, 0.20, 1, 2), (11177, 0.05, 1, 1)]),
    (46, 50, [(11176, 0.75, 1, 2), (11175, 0.20, 1, 2), (11178, 0.05, 1, 1)]),
    (51, 55, [(11176, 0.75, 2, 5), (16202, 0.20, 1, 2), (14343, 0.05, 1, 1)]),
    (56, 60, [(16204, 0.75, 1, 2), (16203, 0.20, 1, 2), (14344, 0.05, 1, 1)]),
    (61, 65, [(16204, 0.75, 2, 5), (16203, 0.20, 2, 3), (14344, 0.05, 1, 1)]),
]

WEAPON_BANDS: list[Band] = [
    (6, 15,  [(10940, 0.20, 1, 2), (10938, 0.80, 1, 2)]),
    (16, 20, [(10940, 0.20, 2, 3), (10939, 0.75, 1, 2), (10978, 0.05, 1, 1)]),
    (21, 25, [(10940, 0.15, 4, 6), (10998, 0.75, 1, 2), (10978, 0.10, 1, 1)]),
    (26, 30, [(11083, 0.20, 1, 2), (11082, 0.75, 1, 2), (11084, 0.05, 1, 1)]),
    (31, 35, [(11083, 0.20, 2, 5), (11134, 0.75, 1, 2), (11138, 0.05, 1, 1)]),
    (36, 40, [(11137, 0.20, 1, 2), (11135, 0.75, 1, 2), (11139, 0.05, 1, 1)]),
    (41, 45, [(11137, 0.20, 2, 5), (11174, 0.75, 1, 2), (11177, 0.05, 1, 1)]),
    (46, 50, [(11176, 0.20, 1, 2), (11175, 0.75, 1, 2), (11178, 0.05, 1, 1)]),
    (51, 55, [(11176, 0.22, 2, 5), (16202, 0.75, 1, 2), (14343, 0.03, 1, 1)]),
    (56, 60, [(16204, 0.22, 1, 2), (16203, 0.75, 1, 2), (14344, 0.03, 1, 1)]),
    (61, 65, [(16204, 0.22, 2, 5), (16203, 0.75, 2, 3), (14344, 0.03, 1, 1)]),
]

RARE_BANDS: list[Band] = [
    (1, 25,  [(10978, 1.0, 1, 1)]),
    (26, 30, [(11084, 1.0, 1, 1)]),
    (31, 35, [(11138, 1.0, 1, 1)]),
    (36, 40, [(11139, 1.0, 1, 1)]),
    (41, 45, [(11177, 1.0, 1, 1)]),
    (46, 50, [(11178, 1.0, 1, 1)]),
    (51, 55, [(14343, 1.0, 1, 1)]),
    (56, 65, [(14344, 0.995, 1, 1), (20725, 0.005, 1, 1)]),
]

EPIC_BANDS: list[Band] = [
    (40, 45, [(11177, 1.0, 2, 4)]),
    (46, 50, [(11178, 1.0, 2, 4)]),
    (51, 55, [(14343, 1.0, 2, 4)]),
    (56, 60, [(20725, 1.0, 1, 1)]),
    (61, 88, [(20725, 1.0, 1, 2)]),
]

KINDS: dict[str, list[Band]] = {"armor": ARMOR_BANDS, "weapon": WEAPON_BANDS, "rare": RARE_BANDS, "epic": EPIC_BANDS}
KIND_LABELS = {"armor": "Uncommon Armor", "weapon": "Uncommon Weapon", "rare": "Rare", "epic": "Epic"}
ALL_MAT_IDS: list[int] = sorted(ITEM_NAMES)

# Blizzard item_class ids
CLASS_WEAPON, CLASS_ARMOR = 2, 4
# inventory types that are armor-class but never disenchant
NON_DE_INVENTORY = {"BODY", "TABARD", "NON_EQUIP", "AMMO", "BAG", "QUIVER"}
QUALITY_RANK = {"POOR": 0, "COMMON": 1, "UNCOMMON": 2, "RARE": 3, "EPIC": 4, "LEGENDARY": 5, "ARTIFACT": 6}


def find_band(kind: str, ilvl: int) -> Band | None:
    for band in KINDS.get(kind, []):
        if band[0] <= ilvl <= band[1]:
            return band
    return None


def classify(meta: dict[str, Any]) -> tuple[str | None, str]:
    """From Blizzard item meta -> (kind or None, reason). Needs ilvl/quality/class_id from get_item_details."""
    ilvl = int(meta.get("ilvl") or 0)
    q = QUALITY_RANK.get(str(meta.get("quality_type") or meta.get("quality") or "").upper(), -1)
    cls = meta.get("class_id")
    inv = str(meta.get("inventory_type") or "").upper()
    if meta.get("src") == "forever_404":
        return None, "Not in the WoW Forever item database"
    if not ilvl or q < 0 or cls is None:
        return None, "No Blizzard item level/quality data yet"
    if cls not in (CLASS_WEAPON, CLASS_ARMOR) or inv in NON_DE_INVENTORY:
        return None, "Only weapons and armor can be disenchanted"
    if q < 2:
        return None, "Only Uncommon (green) or better items can be disenchanted"
    if q > 4:
        return None, "Legendary items cannot be disenchanted"
    kind = "epic" if q == 4 else "rare" if q == 3 else ("weapon" if cls == CLASS_WEAPON else "armor")
    if not find_band(kind, ilvl):
        return None, f"No disenchant table row for {KIND_LABELS[kind]} iLvl {ilvl}"
    return kind, ""


def allowed_outcomes(kind: str, band_lo: int) -> dict[int, int]:
    """Materials (and a generous max quantity) a real disenchant in this band can produce.

    The band's own Classic materials plus those of the neighbouring bands of the same kind, so
    Forever-specific shifts are still learned, but impossible uploads (e.g. a Nexus Crystal from a
    level-20 green, or 40 dust from one item) are thrown out.
    """
    bands = KINDS.get(kind, [])
    idx = next((i for i, b in enumerate(bands) if b[0] == band_lo), None)
    if idx is None:
        return {}
    allowed: dict[int, int] = {}
    for b in bands[max(0, idx - 1): idx + 2]:
        for iid, _p, _qmin, qmax in b[2]:
            allowed[iid] = max(allowed.get(iid, 0), qmax * 2)
    return allowed


def plausible_event(kind: str, band_lo: int, results: list[tuple[int, int]], forever_mats=()) -> bool:
    """Classic materials must fit the band (or a neighbour). Enchanting materials that exist only in
    WoW Forever (no Classic tier to check against) are accepted in any band, up to 12 per DE."""
    allowed = allowed_outcomes(kind, band_lo)
    if not results or len(results) > 3:
        return False
    for m, q in results:
        if m in allowed:
            if not 1 <= q <= allowed[m]:
                return False
        elif m in forever_mats and m not in ITEM_NAMES:
            if not 1 <= q <= 12:
                return False
        else:
            return False
    return True


def approx_ilvl_from_skill(skill: int) -> int:
    """Fallback only (no Forever item meta): crafted gear iLvl ≈ 3 + skill/5 (mean error ~3 iLvl on known recipes)."""
    return max(5, min(65, int(round(3 + max(0, skill) / 5.0))))


# ---------------------------------------------------------------------------------------------
# Observed WoW Forever DE results (opt-in addon logging) blended with the Classic table prior.
#
# Each DE's value distribution is a MIXTURE:  (1 - w) * Classic-table model  +  w * observed events
# with w = N / (PRIOR_STRENGTH + N): the Classic table counts as PRIOR_STRENGTH virtual DEs per band.
# Observed events enter as whole outcomes (every material + quantity received), so Forever-specific
# materials, quantities or multi-material drops are captured without assuming the Classic shape.
# ---------------------------------------------------------------------------------------------
# Forever first: the Classic table only counts as 20 virtual DEs per band, so logged WoW Forever results
# are 50% of the odds after 20 DEs and 80% ("Forever data") after 80.
PRIOR_STRENGTH = 20
FOREVER_TRUST_WEIGHT = 0.80   # at/above this observed weight the odds are labelled "Forever data"
# Per band, per contributor ID. Contributor IDs are anonymous and change daily, so this caps one
# player at ~25 results per band per day rather than for all time.
MAX_EVENTS_PER_CONTRIBUTOR = 25
OBS_MAX_AGE_DAYS = 180              # older results are dropped (and can't accumulate forever)
OBS_TTL_S = 600

_OBS: dict[str, Any] = {"at": 0.0, "bands": {}, "events_total": 0, "unclassified": 0, "rejected": 0,
                        "forever_mats": set(), "names": {}}


def known_mat_ids() -> list[int]:
    """Classic enchanting materials plus any WoW Forever enchanting material in the catalog/results."""
    return sorted(set(ALL_MAT_IDS) | set(_OBS.get("forever_mats") or ()))


def mat_name(iid: int) -> str:
    return ITEM_NAMES.get(iid) or (_OBS.get("names") or {}).get(iid) or f"#{iid}"


def refresh_observations(conn, max_age_s: int = OBS_TTL_S, force: bool = False) -> None:
    """Aggregate crowd_de_events into per-(kind, band) observations. Cheap no-op inside the TTL."""
    import json as _json
    import time as _time
    now = _time.time()
    if not force and now - _OBS["at"] < max_age_s:
        return
    _OBS["at"] = now
    try:
        rows = conn.execute(
            "SELECT e.src_item_id, e.results, e.contrib_hash, i.meta_json "
            "FROM crowd_de_events e LEFT JOIN items i ON i.item_id = e.src_item_id "
            "WHERE e.cast_ts >= ? ORDER BY e.cast_ts DESC",
            (int(now) - OBS_MAX_AGE_DAYS * 86400,),
        ).fetchall()
    except Exception:  # table not created yet
        rows = []
    # Every item WoW Forever classes as an enchanting trade good (catalog meta), incl. Forever-only ones
    forever_mats: set[int] = set()
    names: dict[int, str] = {}
    try:
        for iid, nm in conn.execute(
            "SELECT item_id, name FROM items WHERE json_valid(meta_json) "
            "AND json_extract(meta_json, '$.src') = 'bnet_forever' "
            "AND json_extract(meta_json, '$.class_id') = 7 AND json_extract(meta_json, '$.subclass') = 'Enchanting'"
        ):
            forever_mats.add(int(iid))
            names[int(iid)] = nm
    except Exception:
        pass
    _OBS["forever_mats"], _OBS["names"] = forever_mats, names
    bands: dict[tuple[str, int], dict[str, Any]] = {}
    per_contrib: dict[tuple, int] = {}
    unclassified = 0
    rejected = 0
    for src_id, results_json, contrib, meta_json in rows:
        try:
            meta = _json.loads(meta_json or "{}")
            results = [(int(m), int(q)) for m, q in _json.loads(results_json or "[]")]
        except Exception:
            continue
        kind, _ = classify(meta if isinstance(meta, dict) else {})
        band = find_band(kind, int(meta.get("ilvl") or 0)) if kind else None
        if not band or not results:
            unclassified += 1
            continue
        if not plausible_event(kind, band[0], results, forever_mats):
            rejected += 1   # materials or quantities this band can't produce: bad upload, ignore
            continue
        key = (kind, band[0])
        ck = (key, contrib)
        if per_contrib.get(ck, 0) >= MAX_EVENTS_PER_CONTRIBUTOR:
            continue
        per_contrib[ck] = per_contrib.get(ck, 0) + 1
        ev = tuple(sorted(results))
        b = bands.setdefault(key, {"n": 0, "events": {}})
        b["n"] += 1
        b["events"][ev] = b["events"].get(ev, 0) + 1
    _OBS["bands"] = bands
    _OBS["events_total"] = sum(b["n"] for b in bands.values())
    _OBS["unclassified"] = unclassified
    _OBS["rejected"] = rejected


def band_model(kind: str, ilvl: int) -> dict[str, Any] | None:
    band = find_band(kind, ilvl)
    if not band:
        return None
    lo, hi, prior = band
    obs = _OBS["bands"].get((kind, lo), {"n": 0, "events": {}})
    n = int(obs["n"])
    w = n / (PRIOR_STRENGTH + n) if n else 0.0
    if n == 0:
        source, label = "classic", "Classic 1.12 odds — no Forever DE results logged yet"
        warning = TABLE_WARNING
    elif w < FOREVER_TRUST_WEIGHT:
        source = "blended"
        label = f"Blended: {n} logged Forever DEs ({w:.0%}) + Classic 1.12 odds ({1 - w:.0%})"
        warning = (f"Early data: only {n} Forever disenchants logged for this band, so odds are still "
                   f"{1 - w:.0%} Classic 1.12 table. They sharpen automatically as more players share results.")
    else:
        source = "forever"
        label = f"Forever data: {n} logged DEs ({w:.0%}), Classic odds as a light prior"
        warning = ""
    return {"kind": kind, "band": (lo, hi), "prior": prior, "events": obs["events"], "n": n, "w": w,
            "source": source, "label": label, "warning": warning}


def _atoms(model: dict[str, Any], unit_net: dict[int, float]) -> list[tuple[float, float]]:
    """(value_copper, prob) atoms of a single DE under the blended model."""
    w, n = model["w"], model["n"]
    atoms: list[tuple[float, float]] = []
    if w < 1.0:
        for iid, p, qmin, qmax in model["prior"]:
            k = qmax - qmin + 1
            for q in range(qmin, qmax + 1):
                atoms.append((q * unit_net.get(iid, 0.0), (1 - w) * p / k))
    if n:
        for ev, cnt in model["events"].items():
            atoms.append((sum(q * unit_net.get(m, 0.0) for m, q in ev), w * cnt / n))
    return atoms


def _material_rows(model: dict[str, Any]) -> dict[int, dict[str, float]]:
    """Per material: P(it drops), E[qty | drops], qty range — under the blended model."""
    w, n = model["w"], model["n"]
    mats: dict[int, dict[str, float]] = {}
    for iid, p, qmin, qmax in model["prior"]:
        r = mats.setdefault(iid, {"p": 0.0, "eq": 0.0, "qmin": qmin, "qmax": qmax, "seen": 0})
        r["p"] += (1 - w) * p
        r["eq"] += (1 - w) * p * (qmin + qmax) / 2       # accumulate E[qty * 1{drop}]
    for ev, cnt in model["events"].items():
        for m, q in ev:
            r = mats.setdefault(m, {"p": 0.0, "eq": 0.0, "qmin": q, "qmax": q, "seen": 0})
            r["p"] += w * cnt / n
            r["eq"] += w * cnt / n * q
            r["qmin"], r["qmax"] = min(r["qmin"], q), max(r["qmax"], q)
            r["seen"] += cnt
    return mats


def per_de_moments(model: dict[str, Any], unit_net: dict[int, float]) -> tuple[float, float]:
    atoms = _atoms(model, unit_net)
    m1 = sum(v * p for v, p in atoms)
    m2 = sum(v * v * p for v, p in atoms)
    return m1, math.sqrt(max(0.0, m2 - m1 * m1))


def model_mat_ids(kind: str, ilvl: int) -> list[int]:
    model = band_model(kind, ilvl)
    return sorted(_material_rows(model)) if model else []


def expected_value(kind: str, ilvl: int, unit_prices: dict[int, int], ah_cut: float = AH_CUT) -> tuple[float, float]:
    """Per-DE (mean, std-dev) in copper after AH cut, under the blended model (used by the leveling solver)."""
    model = band_model(kind, ilvl)
    if not model:
        return 0.0, 0.0
    return per_de_moments(model, {i: c * (1 - ah_cut) for i, c in unit_prices.items()})


SIM_BUDGET = 200_000        # max single-DE rolls per simulation, so a 1,000-item batch stays fast
_SIM_CACHE: dict = {}


def simulate_batch(atoms: list[tuple[float, float]], n: int, trials: int | None = None) -> list[float]:
    """Monte Carlo the total value of n disenchants (each rolls independently). Sorted totals.
    Fixed seed + cache: the same prices and batch size always give the same answer, computed once."""
    if not atoms:
        return [0.0]
    if trials is None:
        trials = 4000 if n <= 50 else max(200, SIM_BUDGET // n)
    key = (tuple(atoms), n, trials)
    hit = _SIM_CACHE.get(key)
    if hit is not None:
        return hit
    if len(_SIM_CACHE) > 256:
        _SIM_CACHE.clear()
    values = [v for v, _ in atoms]
    cum, acc = [], 0.0
    for _, p in atoms:
        acc += p
        cum.append(acc)
    rng = random.Random(SEED)
    rand, top = rng.random, cum[-1]
    totals = []
    for _ in range(trials):
        s = 0.0
        for _ in range(n):
            s += values[bisect.bisect_left(cum, rand() * top)]
        totals.append(s)
    totals.sort()
    _SIM_CACHE[key] = totals
    return totals


def _pct(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    i = min(len(sorted_vals) - 1, max(0, int(round(q * (len(sorted_vals) - 1)))))
    return sorted_vals[i]


def evaluate(kind: str, ilvl: int, prices: dict[int, tuple[int, int]], batch: int = MIN_BATCH,
             cost_per_item_c: int = 0) -> dict[str, Any] | None:
    """Full DE evaluation under the blended (observed Forever + Classic prior) model.

    prices: {mat_id: (live_c, avg7d_c)} — live = current clean floor (p5), avg7d = 7-day average.
    Expected figures use live prices; "safe" figures use min(live, 7d avg) AND the 10th-percentile
    batch roll (9 in 10 batches of this size do at least this well).
    """
    model = band_model(kind, ilvl)
    if not model:
        return None
    batch = max(MIN_BATCH, min(MAX_BATCH, int(batch or MIN_BATCH)))
    cost_per_item_c = max(0, int(cost_per_item_c or 0))
    lo, hi = model["band"]
    mats = _material_rows(model)
    net_live, net_cons = {}, {}
    for i in mats:
        live, avg = prices.get(i, (0, 0))
        net_live[i] = live * (1 - AH_CUT)
        net_cons[i] = (min(live, avg) if live > 0 and avg > 0 else live) * (1 - AH_CUT)

    ev, sd = per_de_moments(model, net_live)
    ev_cons, _ = per_de_moments(model, net_cons)
    atoms_live = _atoms(model, net_live)
    sims = simulate_batch(atoms_live, batch)
    sims_cons = simulate_batch(_atoms(model, net_cons), batch)
    cost_batch = cost_per_item_c * batch
    gross_p10, gross_p50, gross_p90 = (_pct(sims, q) for q in (0.10, 0.50, 0.90))
    safe_gross = _pct(sims_cons, 0.10)
    prob_profit = (sum(1 for s in sims if s > cost_batch) / len(sims)) if cost_batch > 0 else None

    rows = []
    for iid, r in sorted(mats.items(), key=lambda kv: -kv[1]["p"]):
        if r["p"] <= 0:
            continue
        live, avg = prices.get(iid, (0, 0))
        avg_q = r["eq"] / r["p"]
        rows.append({
            "item_id": iid, "name": mat_name(iid), "prob": round(r["p"], 4),
            "qty_min": int(r["qmin"]), "qty_max": int(r["qmax"]), "avg_qty": round(avg_q, 2),
            "observed": int(r["seen"]),
            "live_c": int(live), "avg7d_c": int(avg), "net_c": int(round(net_live[iid])),
            "ev_per_de_c": int(round(r["eq"] * net_live[iid])),
            "expected_qty_batch": round(r["eq"] * batch, 1),
        })
    missing = [r["name"] for r in rows if not r["live_c"]]
    return {
        "kind": kind, "kind_label": KIND_LABELS[kind], "ilvl": ilvl, "band": [lo, hi],
        "odds_source": model["source"], "odds_label": model["label"],
        "observed_n": model["n"], "observed_weight": round(model["w"], 3), "prior_strength": PRIOR_STRENGTH,
        "table_source": TABLE_SOURCE, "table_warning": model["warning"],
        "batch": batch, "ah_cut": AH_CUT, "cost_per_item_c": cost_per_item_c,
        "outcomes": rows, "missing_prices": missing,
        "ev_per_de_c": int(round(ev)), "sd_per_de_c": int(round(sd)),
        "ev_cons_per_de_c": int(round(ev_cons)),
        "break_even_buy_c": int(round(ev)),                     # pay less than this per item to profit on average
        "safe_max_buy_c": int(round(safe_gross / batch)),       # pay less than this to profit in ~90% of batches
        "batch_gross_ev_c": int(round(ev * batch)),
        "batch_gross_p10_c": int(round(gross_p10)), "batch_gross_p50_c": int(round(gross_p50)),
        "batch_gross_p90_c": int(round(gross_p90)),
        "batch_cost_c": cost_batch,
        "batch_net_ev_c": int(round(ev * batch - cost_batch)),
        "batch_net_p10_c": int(round(gross_p10 - cost_batch)),
        "batch_net_p90_c": int(round(gross_p90 - cost_batch)),
        "batch_safe_net_c": int(round(safe_gross - cost_batch)),
        "prob_profit": None if prob_profit is None else round(prob_profit, 3),
        "single_de_prob_profit": (round(sum(p for v, p in atoms_live if v > cost_per_item_c), 3)
                                  if cost_per_item_c > 0 else None),
    }


def observations_json() -> dict:
    """Transparency: how much Forever DE data backs each band."""
    out = []
    for kind, bs in KINDS.items():
        for lo, hi, _ in bs:
            m = band_model(kind, lo)
            out.append({"kind": kind, "kind_label": KIND_LABELS[kind], "ilvl_min": lo, "ilvl_max": hi,
                        "observed_n": m["n"], "observed_weight": round(m["w"], 3), "odds_source": m["source"]})
    return {"prior_strength": PRIOR_STRENGTH, "events_total": _OBS["events_total"],
            "events_unclassified": _OBS["unclassified"], "events_rejected": _OBS.get("rejected", 0), "bands": out}


def table_json() -> dict:
    def ser(kind, bs):
        res = []
        for lo, hi, outs in bs:
            m = band_model(kind, lo)
            res.append({"ilvl_min": lo, "ilvl_max": hi, "observed_n": m["n"], "odds_source": m["source"],
                        "outcomes": [{"item_id": i, "name": ITEM_NAMES[i], "prob": p, "qty_min": a, "qty_max": b}
                                     for i, p, a, b in outs]})
        return res
    return {"ah_cut": AH_CUT, "min_batch": MIN_BATCH, "max_batch": MAX_BATCH,
            "table_source": TABLE_SOURCE, "table_warning": TABLE_WARNING, "prior_strength": PRIOR_STRENGTH,
            "labels": KIND_LABELS, "kinds": {k: ser(k, v) for k, v in KINDS.items()}}
