#!/usr/bin/env python3
"""Anonymous crowdsourced AH scan & trade ingestion + 24h/3d/7d/30d rollups."""
import hashlib
import json
import secrets
import sqlite3
import statistics
import time
from collections import defaultdict
from typing import Any

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

import forever_obs
from netutil import client_ip

# Daily rotated salt kept strictly in RAM (zero IPs written to disk/DB)
_SALT_DAY = int(time.time() // 86400)
_SALT_BYTES = secrets.token_bytes(32)
_RATE_WINDOW: dict[str, list[float]] = defaultdict(list)

MAX_UPLOADS_PER_HOUR = 12
MAX_SCANS_PER_UPLOAD = 25000
MAX_TRADES_PER_UPLOAD = 2000
MAX_UNIT_COPPER = 50_000_000  # 5,000g per unit sanity ceiling
MAX_DE_PER_UPLOAD = 1000
MAX_GAME_DATA_PER_UPLOAD = 5000

# Set by api.py: called as ON_NEW_DISENCHANTS(conn, {src_item_id, ...}) after DE results are stored.
ON_NEW_DISENCHANTS = None


def _anon_contributor_hash(request: Request) -> str:
    global _SALT_DAY, _SALT_BYTES
    today = int(time.time() // 86400)
    if today != _SALT_DAY:
        _SALT_DAY = today
        _SALT_BYTES = secrets.token_bytes(32)
        _RATE_WINDOW.clear()
    client = client_ip(request)
    return hashlib.sha256(_SALT_BYTES + client.encode("utf-8")).hexdigest()[:16]


def _check_rate_limit(contrib_hash: str) -> None:
    now = time.time()
    recent = [t for t in _RATE_WINDOW[contrib_hash] if now - t < 3600.0]
    if len(recent) >= MAX_UPLOADS_PER_HOUR:
        raise HTTPException(status_code=429, detail="Rate limit exceeded (max 12 uploads/hour).")
    recent.append(now)
    _RATE_WINDOW[contrib_hash] = recent


def init_crowd_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS crowd_scans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            house_id INTEGER NOT NULL,
            item_id INTEGER NOT NULL,
            min_c INTEGER NOT NULL,
            p5_c INTEGER NOT NULL,
            qty INTEGER NOT NULL,
            scanned_at INTEGER NOT NULL,
            received_at INTEGER NOT NULL,
            contrib_hash TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_crowd_scans_house_item_ts
            ON crowd_scans(house_id, item_id, scanned_at DESC);
        CREATE INDEX IF NOT EXISTS idx_crowd_scans_ts
            ON crowd_scans(scanned_at DESC);

        CREATE TABLE IF NOT EXISTS crowd_trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            house_id INTEGER NOT NULL,
            item_id INTEGER NOT NULL,
            event_type TEXT NOT NULL, -- 'buy', 'sell', 'post'
            qty INTEGER NOT NULL,
            unit_c INTEGER NOT NULL,
            gross_c INTEGER NOT NULL,
            ah_cut_c INTEGER NOT NULL,
            net_c INTEGER NOT NULL,
            trade_ts INTEGER NOT NULL,
            received_at INTEGER NOT NULL,
            contrib_hash TEXT NOT NULL,
            dedupe_key TEXT NOT NULL UNIQUE
        );
        CREATE INDEX IF NOT EXISTS idx_crowd_trades_house_item_ts
            ON crowd_trades(house_id, item_id, trade_ts DESC);

        CREATE TABLE IF NOT EXISTS crowd_item_stats (
            house_id INTEGER NOT NULL,
            item_id INTEGER NOT NULL,
            live_min_c INTEGER NOT NULL DEFAULT 0,
            live_p5_c INTEGER NOT NULL DEFAULT 0,
            live_qty INTEGER NOT NULL DEFAULT 0,
            avg_24h_c INTEGER NOT NULL DEFAULT 0,
            avg_3d_c INTEGER NOT NULL DEFAULT 0,
            avg_7d_c INTEGER NOT NULL DEFAULT 0,
            avg_30d_c INTEGER NOT NULL DEFAULT 0,
            sold_24h_qty INTEGER NOT NULL DEFAULT 0,
            sold_7d_qty INTEGER NOT NULL DEFAULT 0,
            sold_avg_7d_c INTEGER NOT NULL DEFAULT 0,
            buy_7d_qty INTEGER NOT NULL DEFAULT 0,
            contributors_24h INTEGER NOT NULL DEFAULT 0,
            last_scan_ts INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (house_id, item_id)
        );
        CREATE INDEX IF NOT EXISTS idx_crowd_stats_house
            ON crowd_item_stats(house_id, last_scan_ts DESC);

        CREATE TABLE IF NOT EXISTS crowd_de_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            house_id INTEGER NOT NULL,
            src_item_id INTEGER NOT NULL,
            results TEXT NOT NULL,          -- JSON [[mat_item_id, qty], ...] (enchanting mats only)
            cast_ts INTEGER NOT NULL,
            received_at INTEGER NOT NULL,
            contrib_hash TEXT NOT NULL,      -- salted, daily-rotating; never an IP
            dedupe_key TEXT NOT NULL UNIQUE
        );
        CREATE INDEX IF NOT EXISTS idx_crowd_de_src ON crowd_de_events(src_item_id);
        """
    )
    conn.commit()


class CrowdUploadPayload(BaseModel):
    house_id: int = Field(..., ge=1, le=99999)
    scan_ts: int = Field(default=0, ge=0)
    # Compact rows: [item_id, min_c, p5_c, qty]
    scans: list[list[int]] = Field(default_factory=list)
    # Compact rows: [ts, event_type ("buy"|"sell"|"post"), item_id, qty, unit_c, gross_c, ah_cut_c, net_c]
    trades: list[list[Any]] = Field(default_factory=list)
    # Compact rows: [cast_ts, src_item_id, mat1, qty1, (mat2, qty2, mat3, qty3)]
    disenchants: list[list[Any]] = Field(default_factory=list)
    # WoW Forever game facts (opt-in "Share game data"): see forever_obs.py for the row formats
    game_data: list[list[Any]] = Field(default_factory=list)


def _parse_de_row(row, now_ts: int):
    """[cast_ts, src_item_id, mat1, qty1, ...] -> (ts, src, [(mat, qty)]) or None."""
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
        # Any item ID: WoW Forever has enchanting materials Classic doesn't. disenchant.refresh_observations
        # only counts results whose materials are Forever enchanting trade goods that fit the item's band.
        if not 0 < mat < 10_000_000 or not 1 <= qty <= 20:
            return None
        pairs.append((mat, qty))
    return ts, src, sorted(pairs)


def recompute_crowd_rollups(
    conn: sqlite3.Connection,
    house_id: int,
    item_ids: set[int] | None = None,
) -> int:
    now = int(time.time())
    t24 = now - 86400
    t3d = now - 3 * 86400
    t7d = now - 7 * 86400
    t30d = now - 30 * 86400

    if item_ids is None:
        rows = conn.execute(
            """
            SELECT DISTINCT item_id FROM crowd_scans WHERE house_id = ? AND scanned_at >= ?
            UNION
            SELECT DISTINCT item_id FROM crowd_trades WHERE house_id = ? AND trade_ts >= ?
            """,
            (house_id, t30d, house_id, t30d),
        ).fetchall()
        target_ids = {int(r[0]) for r in rows}
    else:
        target_ids = {int(i) for i in item_ids if int(i) > 0}

    if not target_ids:
        return 0

    # Outlier anchor: the official Blizzard AH price when we have one (can't be
    # poisoned by uploads), otherwise the crowd's own previous 7d median.
    existing_7d: dict[int, int] = {}
    for r in conn.execute(
        "SELECT item_id, avg_7d_c FROM crowd_item_stats WHERE house_id = ? AND avg_7d_c > 0",
        (house_id,),
    ):
        existing_7d[int(r[0])] = int(r[1])
    try:
        import pricing
        for iid, (p5, mn, _qty, _ts) in pricing.latest_ticks(conn, house_id).items():
            if iid in target_ids and (p5 or mn) > 0:
                existing_7d[iid] = int(p5 or mn)
    except Exception:
        pass

    updated = 0
    for iid in target_ids:
        scan_rows = conn.execute(
            """
            SELECT min_c, p5_c, qty, scanned_at, contrib_hash
            FROM crowd_scans
            WHERE house_id = ? AND item_id = ? AND scanned_at >= ?
            ORDER BY scanned_at DESC
            """,
            (house_id, iid, t30d),
        ).fetchall()

        trade_rows = conn.execute(
            """
            SELECT event_type, qty, unit_c, trade_ts
            FROM crowd_trades
            WHERE house_id = ? AND item_id = ? AND trade_ts >= ?
            ORDER BY trade_ts DESC
            """,
            (house_id, iid, t30d),
        ).fetchall()

        base_7d = existing_7d.get(iid, 0)
        p24, p3d, p7d, p30d = [], [], [], []
        contribs_24h: set[str] = set()
        latest_bucket: list[tuple[int, int, int, int, str]] = []
        last_scan_ts = 0

        for mn, p5, qty, ts, ch in scan_rows:
            eff = int(p5 or mn)
            if eff <= 0:
                continue
            # Outlier clamp vs established 7d average to resist spoofed uploads
            if base_7d > 0 and (eff > base_7d * 5 or eff < max(1, int(base_7d * 0.2))):
                continue
            if ts > last_scan_ts:
                last_scan_ts = ts
            if last_scan_ts - ts <= 1800:  # 30-min live window
                latest_bucket.append((int(mn), eff, int(qty), int(ts), str(ch)))
            p30d.append(eff)
            if ts >= t7d:
                p7d.append(eff)
            if ts >= t3d:
                p3d.append(eff)
            if ts >= t24:
                p24.append(eff)
                contribs_24h.add(str(ch))

        live_min_c = int(statistics.median([x[0] for x in latest_bucket])) if latest_bucket else 0
        live_p5_c = int(statistics.median([x[1] for x in latest_bucket])) if latest_bucket else 0
        live_qty = int(statistics.median([x[2] for x in latest_bucket])) if latest_bucket else 0

        sold_24h_qty = 0
        sold_7d_qty = 0
        sold_7d_weighted_sum = 0
        buy_7d_qty = 0

        for etype, qty, unit_c, ts in trade_rows:
            q = max(1, int(qty))
            uc = int(unit_c)
            if uc <= 0:
                continue
            if etype == "sell":
                if ts >= t7d:
                    sold_7d_qty += q
                    sold_7d_weighted_sum += uc * q
                if ts >= t24:
                    sold_24h_qty += q
            elif etype == "buy" and ts >= t7d:
                buy_7d_qty += q

        sold_avg_7d_c = int(sold_7d_weighted_sum / sold_7d_qty) if sold_7d_qty > 0 else 0
        avg_24h_c = int(statistics.median(p24)) if p24 else (sold_avg_7d_c or live_p5_c)
        avg_3d_c = int(statistics.median(p3d)) if p3d else avg_24h_c
        avg_7d_c = int(statistics.median(p7d)) if p7d else avg_3d_c
        avg_30d_c = int(statistics.median(p30d)) if p30d else avg_7d_c

        conn.execute(
            """
            INSERT INTO crowd_item_stats (
                house_id, item_id, live_min_c, live_p5_c, live_qty,
                avg_24h_c, avg_3d_c, avg_7d_c, avg_30d_c,
                sold_24h_qty, sold_7d_qty, sold_avg_7d_c, buy_7d_qty,
                contributors_24h, last_scan_ts, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(house_id, item_id) DO UPDATE SET
                live_min_c = excluded.live_min_c,
                live_p5_c = excluded.live_p5_c,
                live_qty = excluded.live_qty,
                avg_24h_c = excluded.avg_24h_c,
                avg_3d_c = excluded.avg_3d_c,
                avg_7d_c = excluded.avg_7d_c,
                avg_30d_c = excluded.avg_30d_c,
                sold_24h_qty = excluded.sold_24h_qty,
                sold_7d_qty = excluded.sold_7d_qty,
                sold_avg_7d_c = excluded.sold_avg_7d_c,
                buy_7d_qty = excluded.buy_7d_qty,
                contributors_24h = excluded.contributors_24h,
                last_scan_ts = excluded.last_scan_ts,
                updated_at = excluded.updated_at
            """,
            (
                house_id, iid, live_min_c, live_p5_c, live_qty,
                avg_24h_c, avg_3d_c, avg_7d_c, avg_30d_c,
                sold_24h_qty, sold_7d_qty, sold_avg_7d_c, buy_7d_qty,
                len(contribs_24h), last_scan_ts, now,
            ),
        )
        updated += 1

    conn.execute("DELETE FROM crowd_scans WHERE scanned_at < ?", (now - 35 * 86400,))
    try:  # raw vendor sales: only the last week feeds the vendor rate; keep 35 days like scans
        conn.execute("DELETE FROM forever_vendor_sales WHERE obs_ts < ?", (now - 35 * 86400,))
    except sqlite3.OperationalError:
        pass
    conn.commit()
    return updated


def initial_rollup(get_db, houses) -> None:
    """Build crowd_item_stats for scans uploaded before rollups were wired in."""
    try:
        conn = get_db()
        try:
            for hid in houses:
                recompute_crowd_rollups(conn, hid, None)
        finally:
            conn.close()
    except Exception as exc:
        print(f"[crowd] initial rollup failed: {exc}")


def register_crowd_routes(app, get_db, houses) -> None:
    conn = get_db()
    try:
        init_crowd_schema(conn)
        forever_obs.init_schema(conn)
    finally:
        conn.close()

    @app.post("/api/crowd/upload")
    def upload_crowd_data(payload: CrowdUploadPayload, request: Request):
        if payload.house_id not in houses:
            raise HTTPException(status_code=400, detail="Invalid or missing house_id")
        contrib_hash = _anon_contributor_hash(request)
        _check_rate_limit(contrib_hash)

        if (len(payload.scans) > MAX_SCANS_PER_UPLOAD or len(payload.trades) > MAX_TRADES_PER_UPLOAD
                or len(payload.disenchants) > MAX_DE_PER_UPLOAD
                or len(payload.game_data) > MAX_GAME_DATA_PER_UPLOAD):
            raise HTTPException(status_code=413, detail="Payload exceeds max items/trades per upload.")

        now = int(time.time())
        scan_ts = int(payload.scan_ts or now)
        if scan_ts > now + 300 or scan_ts < now - 86400:
            scan_ts = now

        conn = get_db()
        try:
            touched_items: set[int] = set()
            scans_saved = 0
            trades_saved = 0

            scan_batch = []
            for row in payload.scans:
                if not isinstance(row, list) or len(row) < 4:
                    continue
                iid, mn, p5, qty = int(row[0]), int(row[1]), int(row[2]), int(row[3])
                if iid <= 0 or mn <= 0 or p5 <= 0 or qty <= 0 or mn > MAX_UNIT_COPPER or p5 > MAX_UNIT_COPPER or mn > p5:
                    continue
                scan_batch.append((payload.house_id, iid, mn, p5, min(qty, 100000), scan_ts, now, contrib_hash))
                touched_items.add(iid)

            if scan_batch:
                dup = conn.execute(
                    "SELECT 1 FROM crowd_scans WHERE house_id = ? AND contrib_hash = ? AND scanned_at = ? LIMIT 1",
                    (payload.house_id, contrib_hash, scan_ts),
                ).fetchone()
                if not dup:
                    conn.executemany(
                        """
                        INSERT INTO crowd_scans (house_id, item_id, min_c, p5_c, qty, scanned_at, received_at, contrib_hash)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        scan_batch,
                    )
                    scans_saved = len(scan_batch)

            for trow in payload.trades:
                if not isinstance(trow, list) or len(trow) < 8:
                    continue
                try:
                    tts = int(trow[0] or now)
                    etype = str(trow[1] or "").lower()
                    iid = int(trow[2] or 0)
                    qty = int(trow[3] or 0)
                    unit_c = int(trow[4] or 0)
                    gross_c = int(trow[5] or (unit_c * qty))
                    ah_cut_c = int(trow[6] or 0)
                    net_c = int(trow[7] or max(0, gross_c - ah_cut_c))
                except (TypeError, ValueError):
                    continue
                if etype not in ("buy", "sell", "post"):
                    continue
                if iid <= 0 or qty <= 0 or qty > 100000 or unit_c <= 0 or unit_c > MAX_UNIT_COPPER:
                    continue
                if gross_c < 0 or ah_cut_c < 0 or net_c < 0 or gross_c > unit_c * qty * 2:
                    continue
                if tts > now + 300 or tts < now - 30 * 86400:
                    continue
                dkey = hashlib.sha256(
                    f"{payload.house_id}:{contrib_hash}:{tts}:{etype}:{iid}:{qty}:{gross_c}".encode()
                ).hexdigest()[:24]
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO crowd_trades
                    (house_id, item_id, event_type, qty, unit_c, gross_c, ah_cut_c, net_c, trade_ts, received_at, contrib_hash, dedupe_key)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (payload.house_id, iid, etype, qty, unit_c, gross_c, ah_cut_c, net_c, tts, now, contrib_hash, dkey),
                )
                if cur.rowcount > 0:
                    trades_saved += 1
                    touched_items.add(iid)

            des_saved = 0
            new_src_ids: set[int] = set()
            for drow in payload.disenchants:
                parsed = _parse_de_row(drow, now)
                if not parsed:
                    continue
                ts, src, pairs = parsed
                results_json = json.dumps(pairs, separators=(",", ":"))
                dkey = hashlib.sha256(f"{payload.house_id}:{ts}:{src}:{results_json}".encode("utf-8")).hexdigest()
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO crowd_de_events
                        (house_id, src_item_id, results, cast_ts, received_at, contrib_hash, dedupe_key)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (payload.house_id, src, results_json, ts, now, contrib_hash, dkey),
                )
                if cur.rowcount > 0:
                    des_saved += 1
                    new_src_ids.add(src)
                    new_src_ids.update(m for m, _q in pairs)  # fetch Forever meta for new materials too

            gd_saved = (forever_obs.store_rows(conn, payload.game_data, contrib_hash, now, house_id=payload.house_id)
                        if payload.game_data else 0)

            conn.commit()
            rolled = recompute_crowd_rollups(conn, payload.house_id, touched_items) if touched_items else 0
            if gd_saved:
                try:
                    forever_obs.apply_to_db(conn)
                except Exception as exc:
                    print(f"[crowd] game data post-processing failed: {exc}")
            if new_src_ids and ON_NEW_DISENCHANTS:
                try:
                    ON_NEW_DISENCHANTS(conn, new_src_ids)
                except Exception as exc:
                    print(f"[crowd] disenchant post-processing failed: {exc}")
            return {
                "ok": True,
                "house_id": payload.house_id,
                "scans_accepted": scans_saved,
                "trades_accepted": trades_saved,
                "disenchants_accepted": des_saved,
                "game_data_accepted": gd_saved,
                "items_rolled_up": rolled,
                # field names used by companions up to alpha.59
                "scans_inserted": scans_saved,
                "trades_inserted": trades_saved,
                "disenchants_inserted": des_saved,
            }
        finally:
            conn.close()

    @app.get("/api/crowd/stats/{house_id}/{item_id}")
    def get_crowd_item_stats(house_id: int, item_id: int):
        conn = get_db()
        try:
            conn.row_factory = sqlite3.Row
            r = conn.execute(
                "SELECT * FROM crowd_item_stats WHERE house_id = ? AND item_id = ?",
                (house_id, item_id),
            ).fetchone()
            out = dict(r) if r else {"house_id": house_id, "item_id": item_id, "found": False}
            out["vendor_rate"] = forever_obs.vendor_rate(conn, house_id, item_id)
            return out
        finally:
            conn.close()

    @app.get("/api/crowd/movers/{house_id}")
    def get_crowd_movers(house_id: int, limit: int = 15):
        limit = max(1, min(50, int(limit)))
        conn = get_db()
        try:
            conn.row_factory = sqlite3.Row
            hot = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT c.item_id, COALESCE(i.name, 'Item #' || c.item_id) AS name,
                           c.live_p5_c, c.avg_7d_c, c.sold_24h_qty, c.sold_7d_qty, c.sold_avg_7d_c
                    FROM crowd_item_stats c
                    LEFT JOIN items i ON i.item_id = c.item_id
                    WHERE c.house_id = ? AND c.sold_7d_qty > 0
                    ORDER BY c.sold_7d_qty DESC, c.sold_24h_qty DESC
                    LIMIT ?
                    """,
                    (house_id, limit),
                )
            ]
            dropping = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT c.item_id, COALESCE(i.name, 'Item #' || c.item_id) AS name,
                           c.live_p5_c, c.avg_7d_c, c.live_qty,
                           ROUND(((c.live_p5_c - c.avg_7d_c) * 100.0) / c.avg_7d_c, 1) AS pct_vs_7d
                    FROM crowd_item_stats c
                    LEFT JOIN items i ON i.item_id = c.item_id
                    WHERE c.house_id = ? AND c.live_p5_c > 0 AND c.avg_7d_c > 0 AND c.live_p5_c < c.avg_7d_c
                    ORDER BY pct_vs_7d ASC
                    LIMIT ?
                    """,
                    (house_id, limit),
                )
            ]
            rising = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT c.item_id, COALESCE(i.name, 'Item #' || c.item_id) AS name,
                           c.live_p5_c, c.avg_7d_c, c.live_qty,
                           ROUND(((c.live_p5_c - c.avg_7d_c) * 100.0) / c.avg_7d_c, 1) AS pct_vs_7d
                    FROM crowd_item_stats c
                    LEFT JOIN items i ON i.item_id = c.item_id
                    WHERE c.house_id = ? AND c.live_p5_c > 0 AND c.avg_7d_c > 0 AND c.live_p5_c > c.avg_7d_c
                    ORDER BY pct_vs_7d DESC
                    LIMIT ?
                    """,
                    (house_id, limit),
                )
            ]
            return {"house_id": house_id, "hot_selling": hot, "dropping_7d": dropping, "rising_7d": rising}
        finally:
            conn.close()

    @app.get("/api/crowd/summary")
    def get_crowd_summary():
        conn = get_db()
        try:
            now = int(time.time())
            t24 = now - 86400
            scans_24h = conn.execute("SELECT COUNT(*) FROM crowd_scans WHERE scanned_at >= ?", (t24,)).fetchone()[0]
            trades_total = conn.execute("SELECT COUNT(*) FROM crowd_trades").fetchone()[0]
            items_tracked = conn.execute("SELECT COUNT(*) FROM crowd_item_stats").fetchone()[0]
            latest_ts = conn.execute("SELECT MAX(last_scan_ts) FROM crowd_item_stats").fetchone()[0] or 0
            return {
                "scans_24h": int(scans_24h),
                "trades_total": int(trades_total),
                "items_tracked": int(items_tracked),
                "latest_crowd_ts": int(latest_ts),
                "privacy": "No personal data, no cookies, no tracking, no ads, no logins.",
            }
        finally:
            conn.close()
