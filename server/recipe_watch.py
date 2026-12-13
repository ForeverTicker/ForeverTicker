#!/usr/bin/env python3
"""Recipe changes reach the site when they go LIVE (ft-recipewatch.timer, every 15 minutes, role ftapp).

Each run:
  1. Hotfix notes. Reads Blizzard's WoW: Forever hotfix thread(s) (game.hotfix_source)
     and stores every "X now requires N Y (was M)" line as an ANNOUNCEMENT. Text never
     changes a recipe (web/recipechange.py).
  2. Blizzard's recipe data. Re-reads every recipe from the Game Data API when a hotfix
     was just announced, while an announced change isn't live in our data yet (for
     3 days), or at least once an hour otherwise. Changes go through
     recipechange.sync_from_api; new recipes run the full game-data sync.
  3. The live game. Applies materials 2+ Floor players' profession windows agree on
     (recipechange.sync_from_floor), even while Blizzard's API is behind.
  4. Marks announcements live once our data matches them.
  5. Optionally tells Discord (FT_DISCORD_WEBHOOK in /etc/foreverticker/collector.env).

Craft costs, profits, leveling routes and Raid Consumes follow at the next engine
run (every 10 minutes). Every change is listed on the site under "What changed".

    recipe_watch.py            normal run
    recipe_watch.py --api      also re-read Blizzard's recipe data now
    recipe_watch.py --dry-run  show what the hotfix thread announces; write nothing
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time

import psycopg
import requests
from psycopg.types.json import Jsonb

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.environ.get("FT_WEB_DIR") or os.path.join(HERE, "..", "web")
sys.path.insert(0, WEB)
sys.path.insert(0, os.environ.get("FT_GAMESYNC_DIR") or os.path.join(HERE, "..", "gamesync"))
sys.path.insert(0, HERE)
import recipechange as R  # noqa: E402

DSN = os.environ.get("FT_DSN", "dbname=forever")
UA = "ForeverTicker/2 recipe watch (+https://v2.foreverticker.com)"
API_EVERY_MIN = 60
PENDING_DAYS = 3
SITE = "https://v2.foreverticker.com"


def log(msg: str) -> None:
    print(f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ} {msg}", flush=True)


# ---------------------------------------------------------------------------
# 1. Hotfix notes
# ---------------------------------------------------------------------------
def fetch_staff_posts(topic_json_url: str) -> list[str]:
    """Cooked HTML of the first post plus Blizzard staff replies among the latest 20."""
    s = requests.Session()
    s.headers["User-Agent"] = UA
    r = s.get(topic_json_url, timeout=30)
    r.raise_for_status()
    topic = r.json()
    posts = topic.get("post_stream", {}).get("posts", [])
    cooked = [posts[0]["cooked"]] if posts else []
    stream = topic.get("post_stream", {}).get("stream", [])
    loaded = {p["id"] for p in posts}
    tail = [i for i in stream[-20:] if i not in loaded]
    if tail:
        base = topic_json_url.rsplit(".json", 1)[0]
        q = "&".join(f"post_ids[]={i}" for i in tail)
        more = s.get(f"{base}/posts.json?{q}", timeout=30)
        if more.ok:
            posts = posts + more.json().get("post_stream", {}).get("posts", [])
    for p in posts[1:]:
        if p.get("staff") or p.get("admin") or p.get("moderator"):
            cooked.append(p.get("cooked") or "")
    return cooked


def check_hotfixes(conn, dry_run=False) -> int:
    """Store newly announced recipe changes. -> how many new lines."""
    names = {n.lower(): rid for rid, n in conn.execute("SELECT recipe_id, name FROM game.recipe WHERE in_forever")}
    new_lines = 0
    for url, last_hash in conn.execute("SELECT url, last_hash FROM game.hotfix_source").fetchall():
        try:
            cooked = fetch_staff_posts(url)
        except Exception as e:  # a forum hiccup must never stop the rest of the run
            log(f"hotfix thread {url}: {e}")
            continue
        h = hashlib.sha256((R.PARSER_VERSION + "\n" + "\n".join(cooked)).encode()).hexdigest()
        if not dry_run:
            conn.execute("UPDATE game.hotfix_source SET checked_at = now() WHERE url = %s", (url,))
        if h == last_hash and not dry_run:
            continue
        cutoff = dt.date.today() - dt.timedelta(days=30)
        for post in cooked:
            for ln in R.parse_hotfix_post(post):
                try:
                    day = dt.datetime.strptime(ln["date"], "%B %d, %Y").date()
                except ValueError:
                    continue
                if day < cutoff:
                    continue
                if dry_run:
                    log(f"  {ln['date']}: {ln['text']}  -> {ln['mats'] or ln['yield'] or 'text only'}")
                    continue
                cur = conn.execute(
                    "INSERT INTO game.hotfix_line (source_url, hotfix_date, recipe_name, recipe_id, text, mats, status) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (hotfix_date, text) DO UPDATE "
                    "SET mats = EXCLUDED.mats, status = 'announced' "
                    "WHERE game.hotfix_line.mats IS NULL AND EXCLUDED.mats IS NOT NULL",   # a better read of an old line
                    (url, day, ln["recipe"], names.get(ln["recipe"].lower()), ln["text"],
                     Jsonb({k: list(v) for k, v in ln["mats"].items()}) if ln["mats"] else None,
                     "announced" if ln["mats"] else "unclear"))
                new_lines += cur.rowcount
        if not dry_run:
            conn.execute("UPDATE game.hotfix_source SET last_hash = %s, changed_at = now() WHERE url = %s", (h, url))
    return new_lines


def update_statuses(conn) -> list[tuple]:
    """Mark announced lines live once our recipe data matches. -> [(recipe name, text)] newly live."""
    lines = conn.execute(
        "SELECT line_id, recipe_id, recipe_name, text, mats FROM game.hotfix_line "
        "WHERE status <> 'live' AND recipe_id IS NOT NULL AND mats IS NOT NULL").fetchall()
    if not lines:
        return []
    rids = [l[1] for l in lines]
    stored, item_ids = {}, set()
    for rid, iid, q in conn.execute("SELECT recipe_id, item_id, qty FROM game.recipe_reagent WHERE recipe_id = ANY(%s)",
                                    (rids,)):
        stored.setdefault(rid, {})[iid] = q
        item_ids.add(iid)
    names = {i: n for i, n in conn.execute("SELECT item_id, name FROM game.item WHERE item_id = ANY(%s)",
                                           (list(item_ids),))}
    live = []
    for lid, rid, rname, text, mats in lines:
        st = R.line_status({k: tuple(v) for k, v in mats.items()}, stored.get(rid, {}), names)
        conn.execute("UPDATE game.hotfix_line SET status = %s, live_at = CASE WHEN %s = 'live' THEN now() END "
                     "WHERE line_id = %s", (st, st, lid))
        if st == "live":
            live.append((rname, text))
    return live


# ---------------------------------------------------------------------------
# 2. Blizzard's recipe data
# ---------------------------------------------------------------------------
def api_due(conn, new_lines: int, forced: bool) -> str | None:
    if forced:
        return "asked to"
    if new_lines:
        return f"{new_lines} new hotfix line(s)"
    pending = conn.execute(
        "SELECT count(*) FROM game.hotfix_line WHERE status = 'announced' AND recipe_id IS NOT NULL "
        "AND first_seen > now() - make_interval(days => %s)", (PENDING_DAYS,)).fetchone()[0]
    if pending:
        return f"{pending} announced change(s) not live in our data yet"
    last = conn.execute("SELECT last_check_at FROM ops.feed_state WHERE feed_key = 'recipes-api'").fetchone()
    if not last or not last[0] or last[0] < dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=API_EVERY_MIN):
        return "hourly check"
    return None


def sync_api(conn) -> tuple[list, bool]:
    import gamesync
    profs, recipes = gamesync.fetch_recipes(gamesync.Bnet())
    if len(recipes) < 500:      # a partial answer from Blizzard must never look like "recipes removed"
        raise RuntimeError(f"only {len(recipes)} recipes returned; not trusting this run")
    known = {x for (x,) in conn.execute("SELECT recipe_id FROM game.recipe")}
    changes = R.sync_from_api(conn, recipes)
    conn.execute(
        "INSERT INTO ops.feed_state (feed_key, last_check_at, last_change_at) VALUES ('recipes-api', now(), "
        "CASE WHEN %s THEN now() END) ON CONFLICT (feed_key) DO UPDATE SET last_check_at = now(), "
        "last_change_at = COALESCE(EXCLUDED.last_change_at, ops.feed_state.last_change_at)", (bool(changes),))
    return changes, any(r["id"] not in known for r in recipes)


# ---------------------------------------------------------------------------
# Owner confirmation: the site owner saw announced changes live in game
# ---------------------------------------------------------------------------
def confirm_announced(conn, write: bool) -> list[str]:
    """Apply every announced, readable hotfix line (newest hotfix date first) whose
    materials are still at their old amounts here. Kept against Blizzard's lagging
    data like a Floor-confirmed change. -> what was (or would be) done, as lines."""
    lines = [(l, r, t, {k: tuple(v) for k, v in (m or {}).items()} or None) for l, r, t, m in conn.execute(
        "SELECT line_id, recipe_id, text, mats FROM game.hotfix_line WHERE status <> 'live' "
        "ORDER BY hotfix_date, line_id").fetchall()]
    rids = [x[1] for x in lines if x[1]]
    stored = {}
    for rid, iid, q in conn.execute("SELECT recipe_id, item_id, qty FROM game.recipe_reagent WHERE recipe_id = ANY(%s)",
                                    (rids,)):
        stored.setdefault(rid, {})[iid] = q
    want = {n.lower() for _, _, _, m in lines if m for n in m}
    ids_by_name = {}
    for iid, name in conn.execute("SELECT item_id, name FROM game.item WHERE lower(name) = ANY(%s) "
                                  "ORDER BY in_forever DESC, item_id", (list(want),)):
        ids_by_name.setdefault(name.lower(), iid)
    plans, skipped = R.planned_from_lines(lines, stored, ids_by_name)
    names = item_names(conn, {i for o, n, _ in plans.values() for i in list(o) + list(n)})
    rname = {rid: n for rid, n in conn.execute("SELECT recipe_id, name FROM game.recipe WHERE recipe_id = ANY(%s)",
                                               (list(plans),))}
    out = []
    for rid, (old, new, lids) in plans.items():
        what = R.describe(old, new, names) or "already matches"
        out.append(f"{'applied' if write else 'would apply'}: {rname.get(rid, rid)}: {what}")
        if write:
            if R.canon(old) != R.canon(new):
                conn.execute(
                    "INSERT INTO game.recipe_observed (recipe_id, reagents, api_reagents, installs) VALUES (%s, %s, %s, 0) "
                    "ON CONFLICT (recipe_id) DO UPDATE SET reagents = EXCLUDED.reagents, confirmed_at = now()",
                    (rid, Jsonb([list(x) for x in R.canon(new)]), Jsonb([list(x) for x in R.canon(old)])))
                R.apply(conn, rid, new, "confirmed", old=old)
            conn.execute("UPDATE game.hotfix_line SET status = 'live', live_at = now() WHERE line_id = ANY(%s)", (lids,))
    for lid, text, why in skipped:
        out.append(f"skipped ({why}): {text}")
    return out


# ---------------------------------------------------------------------------
# 5. Discord (optional)
# ---------------------------------------------------------------------------
def discord(lines: list[str]) -> None:
    hook = os.environ.get("FT_DISCORD_WEBHOOK")
    if not hook or not lines:
        return
    text = "\n".join(lines)
    for i in range(0, len(text), 1900):           # Discord's 2,000-character limit
        try:
            requests.post(hook, json={"content": text[i:i + 1900], "allowed_mentions": {"parse": []}}, timeout=15)
        except requests.RequestException as e:
            log(f"discord: {e}")


def item_names(conn, ids) -> dict:
    return {i: n for i, n in conn.execute("SELECT item_id, name FROM game.item WHERE item_id = ANY(%s)", (list(ids),))}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", action="store_true", help="re-read Blizzard's recipe data now")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--confirm", action="store_true",
                    help="you saw the announced changes live in game: show what would be applied")
    ap.add_argument("--yes", action="store_true", help="with --confirm: apply them")
    args = ap.parse_args()
    with psycopg.connect(DSN) as conn:
        if args.confirm:
            for line in confirm_announced(conn, write=args.yes):
                log(line)
            if args.yes:
                conn.commit()
                log("done: craft costs update at the next engine run (within 10 minutes)")
            else:
                log("nothing written. Add --yes to apply.")
            return 0
        if args.dry_run:
            check_hotfixes(conn, dry_run=True)
            return 0
        run_id = conn.execute("INSERT INTO ops.job_run (job) VALUES ('recipewatch') RETURNING run_id").fetchone()[0]
        conn.commit()
        try:
            new_lines = check_hotfixes(conn)
            conn.commit()
            if new_lines:
                log(f"hotfix notes: {new_lines} new recipe line(s) announced")
            api_changes, has_new = [], False
            why = api_due(conn, new_lines, args.api)
            if why:
                log(f"reading Blizzard's recipe data ({why})")
                api_changes, has_new = sync_api(conn)
            floor_changes = R.sync_from_floor(conn)
            live = update_statuses(conn)
            ids = {i for c in api_changes for i in list(c[1]) + list(c[2])} | \
                  {i for c in floor_changes for i in list(c[1]) + list(c[2])}
            names = item_names(conn, ids)
            rname = {rid: n for rid, n in conn.execute("SELECT recipe_id, name FROM game.recipe WHERE recipe_id = ANY(%s)",
                                                       ([c[0] for c in floor_changes],))}
            msgs = []
            for r, old, new, yo, yn in api_changes:
                what = R.describe(old, new, names) or f"makes {yn[0]}-{yn[1]} (was {yo[0]}-{yo[1]})"
                log(f"  ~ {r['name']} (Blizzard data): {what}")
                msgs.append(f"• **{r['name']}**: {what}")
            for rid, old, new, n in floor_changes:
                what = R.describe(old, new, names)
                log(f"  ~ {rname.get(rid, rid)} (seen in game by {n} Floor players): {what}")
                msgs.append(f"• **{rname.get(rid, rid)}**: {what} (seen in game by {n} Floor players)")
            for nm, text in live:
                log(f"  live: {text}")
            conn.execute("UPDATE ops.job_run SET ended_at = now(), status = 'ok', rows = %s WHERE run_id = %s",
                         (len(api_changes) + len(floor_changes), run_id))
            conn.commit()
            if msgs:
                discord([f"🛠️ **Recipe changes now live on ForeverTicker** ({len(msgs)}). "
                         f"Craft costs update within 10 minutes: <{SITE}/?tab=crafts>"] + msgs[:40] +
                        ([f"…and {len(msgs) - 40} more on the site."] if len(msgs) > 40 else []))
            if has_new:
                log("new recipes in Blizzard's data: running the full game-data sync")
                import gamesync
                return gamesync.main()
            return 0
        except Exception as e:
            conn.rollback()
            conn.execute("UPDATE ops.job_run SET ended_at = now(), status = 'failed', error = %s WHERE run_id = %s",
                         (str(e)[:500], run_id))
            conn.commit()
            log(f"ERROR {e}")
            return 1


if __name__ == "__main__":
    sys.exit(main())
