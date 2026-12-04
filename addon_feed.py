import hashlib, io, os, re, zipfile
from fastapi import Request, Response

from datetime import datetime, timezone

def _ensure_dl_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS addon_downloads (
            day      TEXT NOT NULL,
            kind     TEXT NOT NULL,
            house_id INTEGER NOT NULL DEFAULT 0,
            count    INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day, kind, house_id)
        )
    """)

def record_addon_download(get_db, kind: str, house_id: int = 0):
    try:
        conn = get_db()
        _ensure_dl_table(conn)
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        conn.execute(
            """INSERT INTO addon_downloads (day, kind, house_id, count)
               VALUES (?, ?, ?, 1)
               ON CONFLICT(day, kind, house_id) DO UPDATE SET count = count + 1""",
            (day, kind, int(house_id or 0)),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass

def get_addon_download_stats(conn, days: int = 7, houses: dict = None):
    _ensure_dl_table(conn)
    rows = conn.execute(
        """SELECT kind, SUM(count) AS total
           FROM addon_downloads
           WHERE day >= date('now', ?)
           GROUP BY kind""",
        (f"-{max(1, int(days))} days",),
    ).fetchall()
    by_kind = {r[0]: int(r[1] or 0) for r in rows}
    zips = conn.execute(
        """SELECT house_id, SUM(count) AS total
           FROM addon_downloads
           WHERE kind = 'zip' AND day >= date('now', ?)
           GROUP BY house_id
           ORDER BY total DESC
           LIMIT 10""",
        (f"-{max(1, int(days))} days",),
    ).fetchall()
    top_zips = [
        {"house_id": int(r[0]), "house_name": (houses or {}).get(int(r[0]), f"House {r[0]}"), "downloads": int(r[1] or 0)}
        for r in zips
    ]
    exe_n = by_kind.get("exe", 0)
    zip_n = by_kind.get("zip", 0)
    return {"total": exe_n + zip_n, "exe": exe_n, "zip": zip_n, "top_zip_houses": top_zips}

ADDON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "addon")
ALLOWED_FILES = {"ForeverTicker.toc", "Core.lua"}

def _pick(d, *keys, default=0):
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default

def _house_meta(conn, house_id, reg):
    max_ts = int(conn.execute("SELECT MAX(ts) FROM hourly_ticks WHERE house_id=?", (house_id,)).fetchone()[0] or 0)
    rm_upd = conn.execute("SELECT MAX(updated_at) FROM tsm_realm WHERE house_id=?", (house_id,)).fetchone()[0] or ""
    rg_upd = conn.execute("SELECT MAX(updated_at) FROM tsm_region WHERE region=?", (reg,)).fetchone()[0] or ""
    return max_ts, rm_upd, rg_upd, f'"v2-{house_id}-{max_ts}-{rm_upd}-{rg_upd}"'

def _build_data_lua(conn, house_id, houses, reg, max_ts, rm_upd, rg_upd, eval_recipe, latest_price_map):
    live = {}
    if max_ts:
        for r in conn.execute("SELECT item_id, p5_copper, min_copper, total_qty FROM hourly_ticks WHERE house_id=? AND ts=?", (house_id, max_ts)):
            live[int(r[0])] = (int(r[1] or 0), int(r[2] or 0), int(r[3] or 0))
    realm = {int(r[0]): (int(r[1] or 0), int(r[2] or 0)) for r in conn.execute("SELECT item_id, market_value, historical FROM tsm_realm WHERE house_id=?", (house_id,))}
    region = {int(r[0]): (int(r[1] or 0), round(float(r[2] or 0.0), 2), int(round(float(r[3] or 0.0) * 100))) for r in conn.execute("SELECT item_id, avg_sale_price, sold_per_day, sale_rate FROM tsm_region WHERE region=?", (reg,))}
    crafts = {}
    if eval_recipe and latest_price_map and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recipes'").fetchone():
        prices = latest_price_map(conn, house_id)
        vendors = {r["name"].strip().lower(): r["price_copper"] for r in conn.execute("SELECT name, price_copper FROM vendor_prices")}
        name_to_id = {r["name"].strip().lower(): int(r["item_id"]) for r in conn.execute("SELECT item_id, name FROM items") if r["name"]}
        from forever_data import forever_recipe_filter
        _in_forever = forever_recipe_filter(conn)
        for rec in conn.execute("SELECT * FROM recipes"):
            if not _in_forever(rec):
                continue  # output or a reagent doesn't exist in WoW Forever
            ev = eval_recipe(rec, prices, vendors, name_to_id)
            if not isinstance(ev, dict):
                continue
            rd = dict(rec)
            oname = str(_pick(ev, "name", "item_name", "output_name", default=_pick(rd, "name", "item_name", default=""))).strip().lower()
            oid = int(_pick(ev, "item_id", "output_item_id", "result_item_id", default=_pick(rd, "item_id", "output_item_id", "result_item_id", default=name_to_id.get(oname, 0))) or 0)
            cost = int(round(float(_pick(ev, "craft_cost_c", "mat_cost_c", "reagent_cost_c", "mats_cost_c", "reagents_cost_c", "cost_c", "total_cost_c", default=0))))
            profit = int(round(float(_pick(ev, "net_profit_c", "profit_c", default=0))))
            if oid <= 0 or cost <= 0:
                continue
            roi = int(round((profit / cost) * 100))
            yld = int(_pick(ev, "yield_qty", "output_qty", "qty", default=_pick(rd, "yield_qty", "output_qty", "qty", default=1)) or 1)
            prof = str(_pick(ev, "profession", default=_pick(rd, "profession", default=""))).replace('"', "")
            part = 1 if _pick(ev, "missing_mats", "missing_reagents", "missing", "incomplete", default=False) else 0
            prev = crafts.get(oid)
            if not prev or (prev[5] > part) or (prev[5] == part and profit > prev[1]):
                r_list = []
                for key in ("reagents", "mats", "ingredients", "materials", "items"):
                    raw_r = _pick(ev, key, default=_pick(rd, key, default=None))
                    if isinstance(raw_r, (list, tuple)):
                        for m in raw_r:
                            if isinstance(m, dict):
                                mid = int(_pick(m, "item_id", "id", default=0) or 0)
                                mname = str(_pick(m, "name", "item_name", default="")).strip().lower()
                                if mid <= 0 and mname:
                                    mid = name_to_id.get(mname, 0)
                                mqty = int(_pick(m, "qty", "count", "quantity", "amount", default=1) or 1)
                                mcost = int(round(float(_pick(m, "unit_cost_c", "cost_c", "price_c", default=0))))
                                if mcost <= 0 and mid > 0:
                                    mcost = int(round(float(prices.get(mid) or 0)))
                                if mid > 0 and mqty > 0:
                                    r_list.append((mid, mqty, mcost))
                        if r_list:
                            break
                crafts[oid] = (cost, profit, roi, yld, prof, part, tuple(r_list[:8]))
    label = houses[house_id].replace('"', "")
    lines = [
        "-- ForeverTicker.com + TradeSkillMaster (tradeskillmaster.com)",
        "ForeverTickerData = {",
        f'  house_id = {house_id}, house_name = "{label}", region = "{reg}",',
        f'  updated = {max_ts}, tsm_realm_updated = "{rm_upd}", tsm_region_updated = "{rg_upd}",',
        "  items = {",
    ]
    for iid in sorted(set(live) | set(realm) | set(region)):
        p5, mn, qty = live.get(iid, (0, 0, 0))
        mv, hist = realm.get(iid, (0, 0))
        avg_s, spd, sr = region.get(iid, (0, 0.0, 0))
        lines.append(f"    [{iid}]={{{p5},{mn},{qty},{mv},{hist},{avg_s},{spd},{sr}}},")
    lines += ["  },", "  crafts = {"]
    for oid, row in sorted(crafts.items()):
        cost, profit, roi, yld, prof, part = row[:6]
        lines.append(f'    [{oid}]={{{cost},{profit},{roi},{yld},"{prof}",{part}}},')
    lines += ["  },", "  craft_reagents = {"]
    for oid, row in sorted(crafts.items()):
        r_list = row[6] if len(row) > 6 else ()
        if r_list:
            inner = ",".join(f"{{{mid},{mqty},{mcost}}}" for mid, mqty, mcost in r_list)
            lines.append(f"    [{oid}]={{{inner}}},")
    lines += ["  },", "  leveling = {"]
    try:
        import leveling as _lvl
        for _prof in ("Alchemy", "Blacksmithing", "Cooking", "Enchanting", "Engineering", "First Aid", "Leatherworking", "Tailoring"):
            _res = _lvl.solve_leveling(conn, house_id, reg, _prof, start=1, target=300, max_overpay_pct=25.0, mode="cheapest")
            _tot = int(_res.get("total_live_c") or 0)
            lines.append(f'    ["{_prof}"]={{ total_c = {_tot}, brackets = {{')
            for _b in _res.get("brackets", []):
                _bn = (_b["name"] or "").replace("\\", "\\\\").replace('"', '\\"')
                _ps = (_b.get("pattern_source") or "Trainer").replace('"', "")
                lines.append(f'      {{{_b["from_skill"]},{_b["to_skill"]},"{_bn}",{_b["est_crafts"]},"{_ps}",{int(_b["est_live_c"])}}},')
            lines.append("    }},")
    except Exception:
        pass
    lines += ["  },", "  leveling_smart = {"]
    try:
        import leveling as _lvl
        for _prof in ("Alchemy", "Blacksmithing", "Cooking", "Enchanting", "Engineering", "First Aid", "Leatherworking", "Tailoring"):
            _res = _lvl.solve_leveling(conn, house_id, reg, _prof, start=1, target=300, max_overpay_pct=25.0, mode="smart")
            _tot = int(_res.get("total_live_c") or 0)
            _raw = int(_res.get("total_raw_c") or _tot)
            _rec = int(_res.get("total_recovery_c") or 0)
            _roi = float(_res.get("roi_pct") or 0.0)
            lines.append(f'    ["{_prof}"]={{ total_c = {_tot}, raw_c = {_raw}, rec_c = {_rec}, roi_pct = {_roi:.1f}, brackets = {{')
            for _b in _res.get("brackets", []):
                _bn = (_b["name"] or "").replace("\\", "\\\\").replace('"', '\\"')
                _ps = (_b.get("pattern_source") or "Trainer").replace('"', "")
                _rt = (_b.get("recovery_tag") or "").replace('"', "")
                _rc = int(_b.get("est_recovery_c") or 0)
                _br = int(_b.get("est_raw_c") or _b["est_live_c"])
                lines.append(f'      {{{_b["from_skill"]},{_b["to_skill"]},"{_bn}",{_b["est_crafts"]},"{_ps}",{int(_b["est_live_c"])},{_rc},"{_rt}",{_br}}},')
            lines.append("    }},")
    except Exception:
        pass
    lines += ["  },", "  crowd = {"]
    try:
        import crowd as _crowd
        _crowd.init_crowd_schema(conn)
        for _cr in conn.execute(
            """
            SELECT item_id, live_p5_c, live_min_c, live_qty,
                   avg_24h_c, avg_3d_c, avg_7d_c, avg_30d_c,
                   sold_7d_qty, sold_avg_7d_c, last_scan_ts
            FROM crowd_item_stats
            WHERE house_id = ?
            """,
            (house_id,),
        ):
            lines.append(
                f"    [{int(_cr[0])}]={{{int(_cr[1])},{int(_cr[2])},{int(_cr[3])},{int(_cr[4])},{int(_cr[5])},{int(_cr[6])},{int(_cr[7])},{int(_cr[8])},{int(_cr[9])},{int(_cr[10])}}},"
            )
    except Exception:
        pass
    lines += ["  },", "}"]
    return "\n".join(lines) + "\n"

def register_addon_route(app, get_db, houses, house_region, eval_recipe=None, latest_price_map=None):
    import crowd as _crowd_mod
    _crowd_mod.register_crowd_routes(app, get_db, houses)
    @app.get("/api/addon/file/{filename}")
    def addon_static_file(filename: str):
        if filename not in ("Core.lua", "ForeverTicker.toc", "icon.tga"):
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="Not found")
        fp = os.path.join(ADDON_DIR, filename)
        if filename.endswith(".tga"):
            from fastapi.responses import Response
            return Response(content=open(fp, "rb").read(), media_type="application/octet-stream")
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(open(fp, encoding="utf-8").read())

    @app.get("/api/addon/info")
    def addon_info():
        toc_p = os.path.join(ADDON_DIR, "ForeverTicker.toc")
        exe_p = os.path.join(ADDON_DIR, "ForeverTicker.exe")
        src_p = os.path.join(ADDON_DIR, "ForeverTickerApp.cs")
        ver, iface = "1.1.0", "16001"
        if os.path.isfile(toc_p):
            txt = open(toc_p, encoding="utf-8", errors="ignore").read()
            m1 = re.search(r"##\s*Version:\s*(.+)", txt)
            m2 = re.search(r"##\s*Interface:\s*(.+)", txt)
            if m1: ver = m1.group(1).strip()
            if m2: iface = m2.group(1).strip()
        exe_ok = os.path.isfile(exe_p)
        exe_raw = open(exe_p, "rb").read() if exe_ok else b""
        return {
            "version": ver, "interface": iface,
            "exe_available": exe_ok, "exe_size": len(exe_raw),
            "exe_sha256": hashlib.sha256(exe_raw).hexdigest() if exe_ok else "",
            "source_available": os.path.isfile(src_p),
        }

    @app.get("/api/addon/files/{filename}")
    def addon_static_file(filename: str, request: Request):
        if filename not in ALLOWED_FILES:
            return Response("Not found\n", status_code=404, media_type="text/plain")
        path = os.path.join(ADDON_DIR, filename)
        if not os.path.isfile(path):
            return Response("Missing addon file\n", status_code=404, media_type="text/plain")
        raw = open(path, "rb").read()
        etag = f'"sha256-{hashlib.sha256(raw).hexdigest()[:16]}"'
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "no-cache"})
        return Response(content=raw, media_type="text/plain; charset=utf-8", headers={"ETag": etag, "Cache-Control": "no-cache"})

    @app.get("/api/addon/download/ForeverTicker.exe")
    def download_exe():
        path = os.path.join(ADDON_DIR, "ForeverTicker.exe")
        if not os.path.isfile(path):
            return Response("ForeverTicker.exe not uploaded yet\n", status_code=404, media_type="text/plain")
        record_addon_download(get_db, "exe", 0)
        return Response(content=open(path, "rb").read(), media_type="application/octet-stream", headers={"Content-Disposition": 'attachment; filename="ForeverTicker.exe"', "Cache-Control": "no-cache"})

    @app.get("/api/addon/download/ForeverTickerApp.cs")
    def download_source():
        path = os.path.join(ADDON_DIR, "ForeverTickerApp.cs")
        if not os.path.isfile(path):
            return Response("Source not uploaded yet\n", status_code=404, media_type="text/plain")
        return Response(content=open(path, "rb").read(), media_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-cache"})

    @app.get("/api/addon/download/ForeverTicker-{house_id}.zip")
    def download_zip(house_id: int):
        if house_id not in houses:
            return Response("Invalid house_id\n", status_code=404, media_type="text/plain")
        conn = get_db()
        reg = house_region(house_id)
        max_ts, rm_upd, rg_upd, _ = _house_meta(conn, house_id, reg)
        lua_txt = _build_data_lua(conn, house_id, houses, reg, max_ts, rm_upd, rg_upd, eval_recipe, latest_price_map)
        conn.close()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for fn in ("ForeverTicker.toc", "Core.lua"):
                fp = os.path.join(ADDON_DIR, fn)
                if os.path.isfile(fp):
                    zf.write(fp, f"ForeverTicker/{fn}")
            zf.writestr("ForeverTicker/Data.lua", lua_txt.encode("utf-8"))
            icon_p = os.path.join(ADDON_DIR, "icon.tga")
            if os.path.isfile(icon_p):
                zf.writestr("ForeverTicker/icon.tga", open(icon_p, "rb").read())
        record_addon_download(get_db, "zip", house_id)
        return Response(content=buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="ForeverTicker-{house_id}.zip"', "Cache-Control": "no-cache"})

    @app.get("/api/addon/{house_id}.lua")
    def addon_lua_export(house_id: int, request: Request):
        if house_id not in houses:
            return Response("-- Invalid house_id\n", status_code=404, media_type="text/plain")
        conn = get_db()
        reg = house_region(house_id)
        max_ts, rm_upd, rg_upd, etag = _house_meta(conn, house_id, reg)
        if request.headers.get("if-none-match") == etag:
            conn.close()
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "no-cache"})
        lua_txt = _build_data_lua(conn, house_id, houses, reg, max_ts, rm_upd, rg_upd, eval_recipe, latest_price_map)
        conn.close()
        return Response(lua_txt, media_type="text/plain; charset=utf-8", headers={"ETag": etag, "Cache-Control": "no-cache"})
