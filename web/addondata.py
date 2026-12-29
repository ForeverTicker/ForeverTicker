"""The addon's per-realm data file, Interface/AddOns/ForeverTicker/Data.lua.

The companion app downloads it from GET /api/addon/{house}.lua and writes it into
the addon folder; WoW loads it on the next /reload or login. Pure: rows in, Lua
text out, so the format is tested without a database.

Format 2 (the addon checks `format` and ignores files it doesn't understand):

    ForeverTickerData = {
      format = 2, house = 110, realm = "US PvP - Alliance", updated = <unix>, snapshot = <unix>,
      fields = { "market", "p5", "min", "qty", "region", "avg7", "perDay", "sellThrough", "craft", "farm" },
      items = { [itemId] = { <one value per field, nil when unknown> }, ... },
      de = { ahCut =, salvager =, reqOffset =, kinds = { armor = { {lo, hi, { {mat, prob, min, max}, ... }}, ... } } },
      -- added in addon 2.1 (older addons ignore them):
      names = { [itemId] = "Name", ... },          -- search in game without the item cache
      profs = { "Alchemy", "Blacksmithing", ... },
      recipes = { [recipeId] = { out|0, prof index, cost, yield, learn, yellow, green, gray, flags,
                                 { mat, qty, mat, qty, ... }, "name" (only when out is 0) }, ... },
      -- added in addon 2.2: the 7-day ticker
      histStart = <unix>, histStep = 21600,         -- 28 points, 6 hours apart, oldest first
      hist = { [itemId] = { base, p1, ..., p28, v1, ..., v7 }, ... },
      -- added in addon 2.4: the cheapest 1-300 leveling route per profession (web/leveling.py)
      routes = { ["Tailoring"] = { { from, to, recipeId, crafts, "Trainer|Vendor|AH|Trainer?", patternItem|nil,
                                     "name" (only when the recipe isn't in `recipes`) }, ... }, ... },
      routeVendor = { [itemId] = copper, ... },     -- vendor goods those routes buy (thread, vials), each
      -- added in addon 2.3 beta.11: how the engine gets each material, so the addon can re-price the
      -- engine's own choices at the newest prices (a 12th recipe field, one letter per material:
      -- b = buy on the AH, v = vendor, c = craft it, f = farmed/soulbound), and vendor prices
      recipes[id][12] = "bvc...",  matVendor = { [itemId] = copper, ... },
    }

hist: the typical listing price (5th percentile) per 6 hours as per-mille of base
(1000 = base, 0 = no data that window), then units sold per day for the last 7 days,
oldest first. Only the most traded items (HIST_MAX) to keep the file small.

A recipe's cost is the engine's typical craft cost for one craft (all materials,
its own choices); yield is the average made per craft; the skill numbers are
where it turns yellow / green / gray (0 when not known); flags: 1 = cooldown,
2 = leaves out soulbound materials to farm.

Copper everywhere. `farm` = 1 when the craft cost leaves out soulbound materials
the player has to farm. Nothing here comes from anywhere but ForeverTicker's own
tables (AGENTS.md rule 1).
"""
from __future__ import annotations

import datetime as dt
import math

FORMAT = 2
ADDON_INTERFACE = "16001"     # WoW: Forever's interface number, for ForeverTicker_Data.toc
HIST_POINTS, HIST_STEP_S, HIST_MAX = 28, 6 * 3600, 3000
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


HOW_CODE = {"buy": "b", "vendor": "v", "craft": "c", "farm": "f"}


def recipes_block(recipes: list[dict], profs: list[str]) -> list[str]:
    """recipes: rows with recipe_id, out, profession, cost_c, mats (calc.craft), skill_* -> Lua lines."""
    idx = {p: i + 1 for i, p in enumerate(profs)}
    lines = ["  profs = {" + ",".join(lua_str(p) for p in profs) + "},", "  recipes = {"]
    vendor = {}
    for r in sorted(recipes, key=lambda x: x["recipe_id"]):
        m = r["mats"] or {}
        flat, how = [], ""
        for g in m.get("reagents") or []:
            if g.get("qty") and g.get("item_id"):
                flat += [str(int(g["item_id"])), str(int(g["qty"]))]
                h = HOW_CODE.get(g.get("how"), "b")
                how += h
                if h == "v" and g.get("unit_c"):
                    vendor[int(g["item_id"])] = int(g["unit_c"])
        flags = (1 if m.get("cooldown") else 0) | (2 if m.get("farm") else 0)
        vals = [lua_num(r.get("out") or 0), str(idx[r["profession"]]), lua_num(r["cost_c"]),
                lua_num(float(m.get("avg_yield") or 1)),
                lua_num(r.get("skill_learn") or 0), lua_num(r.get("skill_yellow") or 0),
                lua_num(r.get("skill_green") or 0), lua_num(r.get("skill_gray") or 0), str(flags),
                "{" + ",".join(flat) + "}"]
        vals.append(lua_str(r["name"]) if not r.get("out") else "nil")
        vals.append(lua_str(how))
        lines.append(f"    [{int(r['recipe_id'])}]={{{','.join(vals)}}},")
    lines.append("  },")
    if vendor:
        lines.append("  matVendor = {" + ",".join(f"[{i}]={c}" for i, c in sorted(vendor.items())) + "},")
    return lines


def routes_block(routes: dict[str, list[dict]], recipe_ids: set[int]) -> list[str]:
    """{profession: leveling.plan() brackets} -> Lua lines. One row per step, in skill order."""
    lines = ["  routes = {"]
    for prof in sorted(routes):
        rows = []
        for b in sorted(routes[prof], key=lambda x: x["from_skill"]):
            vals = [str(int(b["from_skill"])), str(int(b["to_skill"])), str(int(b["recipe_id"])),
                    str(max(1, math.ceil(float(b["est_crafts"]) - 1e-9))), lua_str(b.get("pattern_source") or ""),
                    lua_num(b.get("pattern_item_id"))]
            if int(b["recipe_id"]) not in recipe_ids:
                vals.append(lua_str(b.get("name") or ""))
            while vals[-1] == "nil":
                vals.pop()
            rows.append("{" + ",".join(vals) + "}")
        if rows:
            lines.append(f"    [{lua_str(prof)}]={{{','.join(rows)}}},")
    lines.append("  },")
    vendor = {int(m["item_id"]): int(m["unit_live_c"]) for bs in routes.values() for b in bs
              for m in b.get("mats") or [] if m.get("source") == "Vendor" and m.get("unit_live_c")}
    if vendor:
        lines.append("  routeVendor = {" + ",".join(f"[{i}]={c}" for i, c in sorted(vendor.items())) + "},")
    return lines


def hist_rows(points: dict[int, list], volumes: dict[int, list]) -> dict[int, str]:
    """points {item: [28 prices or None]}, volumes {item: [7 units]} -> {item: Lua row}.
    base = the latest known price; each point as per-mille of it."""
    out = {}
    for iid, ps in points.items():
        known = [p for p in ps if p]
        if len(known) < 4:
            continue
        base = int(known[-1])
        if base <= 0:
            continue
        vals = [str(int(round(1000 * p / base))) if p else "0" for p in ps]
        vols = [str(int(v or 0)) for v in (volumes.get(iid) or [0] * 7)]
        out[iid] = "{" + ",".join([str(base)] + vals + vols) + "}"
    return out


def build(house_id: int, realm: str, updated: dt.datetime | None, items: dict[int, dict], de_table: dict,
          names: dict[int, str] | None = None, recipes: list[dict] | None = None,
          hist: dict[int, str] | None = None, hist_start: int | None = None,
          snapshot: dt.datetime | None = None, routes: dict[str, list[dict]] | None = None) -> str:
    """The whole Data.lua text. `items`: {item_id: row dict with the item_row() keys}."""
    ts = int(updated.timestamp()) if updated else 0
    stamp = updated.strftime("%Y-%m-%d %H:%M UTC") if updated else "never"
    lines = [
        f"-- ForeverTicker Floor data for {lua_str(realm)[1:-1]}, prices as of {stamp}.",
        "-- Written by the ForeverTicker app. Don't edit: the next sync replaces it.",
        "ForeverTickerData = {",
        f"  format = {FORMAT}, house = {int(house_id)}, realm = {lua_str(realm)}, updated = {ts},"
        + (f" snapshot = {int(snapshot.timestamp())}," if snapshot else ""),
        "  fields = {" + ",".join(lua_str(f) for f in FIELDS) + "},",
        "  items = {",
    ]
    for iid in sorted(items):
        row = _row_lua(item_row(items[iid]))
        if row != "{}":
            lines.append(f"    [{int(iid)}]={row},")
    lines.append("  },")
    lines.append("  de = " + de_block(de_table) + ",")
    if names:
        lines.append("  names = {")
        for iid in sorted(names):
            lines.append(f"    [{int(iid)}]={lua_str(names[iid])},")
        lines.append("  },")
    if recipes:
        profs = sorted({r["profession"] for r in recipes})
        lines += recipes_block(recipes, profs)
    if routes:
        lines += routes_block(routes, {int(r["recipe_id"]) for r in recipes or []})
    if hist and hist_start:
        lines.append(f"  histStart = {int(hist_start)}, histStep = {HIST_STEP_S},")
        lines.append("  hist = {")
        for iid in sorted(hist):
            lines.append(f"    [{int(iid)}]={hist[iid]},")
        lines.append("  },")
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


def data_zip(lua_text: str) -> bytes:
    """ForeverTicker_Data as a zip: unpack into Interface/AddOns for players without the app (Mac, or just
    once). The same folder and files the app writes."""
    import io
    import zipfile
    toc = ("## Interface: " + ADDON_INTERFACE + "\r\n## Title: ForeverTicker Data\r\n"
           "## Notes: Prices for ForeverTicker, written by the ForeverTicker app. Don't delete: the app keeps it fresh.\r\n"
           "## Author: ForeverTicker\r\n## Version: 1\r\n\r\nData.lua\r\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("ForeverTicker_Data/ForeverTicker_Data.toc", toc)
        z.writestr("ForeverTicker_Data/Data.lua", lua_text)
    return buf.getvalue()


# v1's app (User-Agent "ForeverTicker/0.x") still downloads this file into the v1 addon,
# which loads it as Lua. The v1 addon can't read format 2, so the file also says, once per
# login, how to move to v2. v2 addons never load this copy (their .toc has no Data.lua).
V1_NOTICE = """
-- For ForeverTicker v1 (the old addon): it can't read these prices. Say how to update.
if not FOREVERTICKER_V1_NOTICE then
  FOREVERTICKER_V1_NOTICE = true
  local f = CreateFrame("Frame")
  f:RegisterEvent("PLAYER_ENTERING_WORLD")
  local done = false
  f:SetScript("OnEvent", function(self)
    self:UnregisterAllEvents()
    if done then return end
    done = true
    local function say()
      DEFAULT_CHAT_FRAME:AddMessage("|cfff59e0bForever|r|cff38bdf8Ticker|r has a new version. Open the ForeverTicker app "
        .. "and press |cff38bdf8Check for updates|r, or get it at |cff38bdf8foreverticker.com|r.")
    end
    if C_Timer and C_Timer.After then C_Timer.After(8, say) else say() end
  end)
end
"""


def is_v1_app(user_agent: str | None) -> bool:
    """v1's companion app: 'ForeverTicker/0.1.0-alpha.65'. v2's is 'ForeverTicker-Floor/2.x'."""
    return bool(user_agent) and user_agent.startswith("ForeverTicker/0.")

