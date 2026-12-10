"""The addon's per-realm data file, Interface/AddOns/ForeverTicker/Data.lua.

The companion app downloads it from GET /api/addon/{house}.lua and writes it into
the addon folder; WoW loads it on the next /reload or login. Pure: rows in, Lua
text out, so the format is tested without a database.

Format 2 (the addon checks `format` and ignores files it doesn't understand):

    ForeverTickerData = {
      format = 2, house = 110, realm = "US PvP - Alliance", updated = <unix>,
      fields = { "market", "p5", "min", "qty", "region", "avg7", "perDay", "sellThrough", "craft", "farm" },
      items = { [itemId] = { <one value per field, nil when unknown> }, ... },
      de = { ahCut =, salvager =, reqOffset =, kinds = { armor = { {lo, hi, { {mat, prob, min, max}, ... }}, ... } } },
    }

Copper everywhere. `farm` = 1 when the craft cost leaves out soulbound materials
the player has to farm. Nothing here comes from anywhere but ForeverTicker's own
tables (AGENTS.md rule 1).
"""
from __future__ import annotations

import datetime as dt
import math

FORMAT = 2
FIELDS = ("market", "p5", "min", "qty", "region", "avg7", "perDay", "sellThrough", "craft", "farm")


def lua_str(s: str) -> str:
    """A Lua string literal. Only printable ASCII goes out, so the file is valid in any client."""
    s = str(s).replace("•", "-")
    out = []
    for ch in s:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif 32 <= ord(ch) < 127:
            out.append(ch)
        else:
            out.append("?")
    return '"' + "".join(out) + '"'


def lua_num(v) -> str:
    if v is None:
        return "nil"
    if isinstance(v, bool):
        return "1" if v else "nil"
    if isinstance(v, float):
        if not math.isfinite(v):
            return "nil"
        if v == int(v) and abs(v) < 2 ** 53:
            return str(int(v))
        return f"{v:.3f}".rstrip("0").rstrip(".")
    return str(int(v))


def item_row(r: dict) -> tuple:
    """One item's values, in FIELDS order."""
    return (r.get("market_c"), r.get("p5_c"), r.get("min_c"), r.get("qty"), r.get("region_c"),
            r.get("avg7_c"), r.get("sold_per_day"), r.get("sell_through"), r.get("craft_c"),
            True if r.get("farm") else None)


def _row_lua(values: tuple) -> str:
    vals = [lua_num(v) for v in values]
    while vals and vals[-1] == "nil":        # trailing nils add nothing
        vals.pop()
    return "{" + ",".join(vals) + "}"


def de_block(table: dict) -> str:
    """The disenchant tables (web/disenchant.py table_json()), compact."""
    kinds = []
    for kind, bands in sorted(table["kinds"].items()):
        rows = []
        for b in bands:
            outs = ",".join("{%d,%s,%d,%d}" % (o["item_id"], lua_num(float(o["prob"])), o["qty_min"], o["qty_max"])
                            for o in b["outcomes"])
            rows.append("{%d,%d,{%s}}" % (b["ilvl_min"], b["ilvl_max"], outs))
        kinds.append("%s={%s}" % (kind, ",".join(rows)))
    return ("{ahCut=%s,salvager=%s,reqOffset=%d,kinds={%s}}"
            % (lua_num(float(table["ah_cut"])), lua_num(float(table["salvager_dust_bonus"])),
               int(table["req_offset"]), ",".join(kinds)))


def build(house_id: int, realm: str, updated: dt.datetime | None, items: dict[int, dict], de_table: dict) -> str:
    """The whole Data.lua text. `items`: {item_id: row dict with the item_row() keys}."""
    ts = int(updated.timestamp()) if updated else 0
    stamp = updated.strftime("%Y-%m-%d %H:%M UTC") if updated else "never"
    lines = [
        f"-- ForeverTicker Floor data for {lua_str(realm)[1:-1]}, prices as of {stamp}.",
        "-- Written by the ForeverTicker app. Don't edit: the next sync replaces it.",
        "ForeverTickerData = {",
        f"  format = {FORMAT}, house = {int(house_id)}, realm = {lua_str(realm)}, updated = {ts},",
        "  fields = {" + ",".join(lua_str(f) for f in FIELDS) + "},",
        "  items = {",
    ]
    for iid in sorted(items):
        row = _row_lua(item_row(items[iid]))
        if row != "{}":
            lines.append(f"    [{int(iid)}]={row},")
    lines.append("  },")
    lines.append("  de = " + de_block(de_table) + ",")
    lines.append("}")
    return "\n".join(lines) + "\n"


def craft_costs(rows: list[dict]) -> dict[int, tuple[int, bool]]:
    """calc.craft rows (output item, cost, mats) -> {item: (cost per item made, leaves out farm mats)}.

    The cheapest recipe anyone can repeat (no cooldown), per item made, the same
    choice the item page shows."""
    best: dict[int, tuple[float, bool]] = {}
    for r in rows:
        mats = r["mats"] or {}
        if mats.get("cooldown"):
            continue
        per = r["cost_c"] / float(mats.get("avg_yield") or 1)
        if r["out"] not in best or per < best[r["out"]][0]:
            best[r["out"]] = (per, bool(mats.get("farm")))
    return {i: (int(round(c)), f) for i, (c, f) in best.items()}
