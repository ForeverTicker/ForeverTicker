"""Recipe changes: what a recipe takes, and how a hotfix reaches the site once it is LIVE.

Three sources, one rule (AGENTS.md rules 5 and 6): only what the live game shows
changes a recipe; an announcement alone never does.

  Blizzard's Game Data API   gamesync.py (daily) and recipe_watch.py (every 15-60 min)
  The game itself            Floor players' profession windows (addon "recipes" rows):
                             applied when 2+ different installs show the same new materials
  Blizzard's hotfix notes    recipe_watch.py reads the hotfix thread every 15 minutes.
                             A note is only an ANNOUNCEMENT: it makes the watcher look
                             again sooner, and the site shows "announced, not live yet"
                             until the API or the Floor shows the change.

Blizzard's API often catches up with a hotfix hours after the game does. A change
confirmed from the Floor is kept in game.recipe_observed so a later API sync that
still has the old materials can't put them back; the override is dropped once the
API agrees, or when the API shows something newer.

Pure functions here; apply() and its helpers take a connection (role ftapp).
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser

FLOOR_MIN_INSTALLS = 2        # different players whose game shows the same new materials
FLOOR_WINDOW_DAYS = 7         # only each install's latest report from the last week counts

Reagents = dict  # {item_id: qty}


def canon(reagents) -> tuple:
    """A comparable form of a reagent list (dict or [[item, qty], ...])."""
    if reagents is None:
        return ()
    items = reagents.items() if isinstance(reagents, dict) else reagents
    # Blizzard's data sometimes lists a material with quantity 0: it isn't needed
    return tuple(sorted((int(i), int(q)) for i, q in items if q is not None and int(q) > 0))


def as_dict(reagents) -> dict:
    return {i: q for i, q in canon(reagents)}


def decide_api(api, current, observed: dict | None):
    """What an API sync should do with one recipe.
    api, current: reagents; observed: {"reagents", "api_reagents"} from game.recipe_observed or None.
    -> (store, clear_observed): store is the reagents to write (None = keep what's stored)."""
    a, c = canon(api), canon(current)
    if not observed:
        return (as_dict(api) if a != c else None), False
    if a == canon(observed["reagents"]):
        return None, True                      # the API caught up with what players saw
    if a == canon(observed.get("api_reagents")):
        return None, False                     # the API still has the old materials: keep the live ones
    return as_dict(api), True                  # the API shows something newer than both


def consensus(reports, current, min_installs: int = FLOOR_MIN_INSTALLS):
    """reports: [(install_id, seen_at, reagents)], already limited to the window.
    Each install's latest report counts once. -> new reagents (dict) when at least
    min_installs installs show the same materials, more than show any other set,
    and those differ from what's stored; else None."""
    latest = {}
    for inst, at, reag in reports:
        if inst not in latest or at > latest[inst][0]:
            latest[inst] = (at, canon(reag))
    votes = {}
    for _, key in latest.values():
        votes[key] = votes.get(key, 0) + 1
    if not votes:
        return None
    best = max(votes.values())
    winners = [k for k, v in votes.items() if v == best]
    if len(winners) != 1 or best < min_installs:
        return None
    win = winners[0]
    return dict(win) if win and win != canon(current) else None


# ---------------------------------------------------------------------------
# Hotfix notes: Blizzard's hotfix thread (first post, edited for each hotfix)
# ---------------------------------------------------------------------------
MONTHS = ("January|February|March|April|May|June|July|August|September|October|November|December")
DATE_RE = re.compile(rf"^({MONTHS})\s+(\d{{1,2}}),\s+(\d{{4}})$")
REQUIRES_RE = re.compile(r"^(?P<recipe>.+?)\s+now\s+requires\s+(?P<rest>.+?)\.?$", re.I)
PARSER_VERSION = "2"          # part of the thread hash: a better parser re-reads posts already seen
SWAP_RE = re.compile(r"^(?:(?P<n>\d+)|an?)\s+(?P<name>.+?)\s*\(was\s+(?:an?\s+)?(?P<oldname>[A-Za-z][^)0-9]*?)\)\s*$", re.I)
MAT_RE = re.compile(r"^(?:an?\s+)?(?P<new>\d+)\s+(?P<name>.+?)\s*\((?:was|from)\s+(?P<old>\d+)\)\s*$", re.I)
YIELD_RE = re.compile(r"^(?P<recipe>.+?)\s+now\s+(?:creates|makes|produces)\s+(?P<new>\d+)\s*\((?:was|from)\s+(?P<old>\d+)\)", re.I)


class _Lines(HTMLParser):
    """Flattens a Discourse post into ("date", "December 11, 2026") and ("line", text)
    events. Dates are bold paragraphs; every list item is one line (nested lists
    are separate lines)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.events, self.stack, self.buf = [], [], []

    def _flush(self):
        text = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        self.buf = []
        if not text:
            return
        if DATE_RE.match(text):
            self.events.append(("date", text))
        elif "li" in self.stack:
            self.events.append(("line", text))

    def handle_starttag(self, tag, attrs):
        if tag in ("li", "p", "ul", "ol", "h1", "h2", "h3", "hr", "br"):
            self._flush()
        if tag in ("li", "p"):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in ("li", "p", "ul", "ol", "h1", "h2", "h3"):
            self._flush()
        if tag in ("li", "p") and tag in self.stack:
            while self.stack and self.stack.pop() != tag:
                pass

    def handle_data(self, data):
        self.buf.append(data)

    def close(self):
        super().close()
        self._flush()


def _split_mats(rest: str):
    parts = re.split(r",\s*(?:and\s+)?|\s+and\s+", rest)
    mats = {}
    for p in parts:
        m = MAT_RE.match(p.strip())
        if m:
            mats[m.group("name").strip()] = (int(m.group("new")), int(m.group("old")))
            continue
        w = SWAP_RE.match(p.strip())        # "a Crystal Vial (was Imbued Vial)": one item swapped for another
        if not w:
            return None
        n = int(w.group("n") or 1)
        new_name, old_name = w.group("name").strip(), w.group("oldname").strip()
        if new_name.lower() == old_name.lower():
            return None
        mats[new_name] = (n, 0)              # 0 = not in the recipe
        mats[old_name] = (0, n)
    return mats or None


def parse_hotfix_post(cooked: str) -> list[dict]:
    """Recipe changes announced in a hotfix post, newest date first as written.
    -> [{"date": "December 11, 2026", "recipe": name, "mats": {item name: (new, old)} | None,
         "yield": (new, old) | None, "text": the line}]. A line that mentions
    "requires" but can't be read reliably is kept with mats None (shown as text only)."""
    p = _Lines()
    p.feed(cooked or "")
    p.close()
    out, date = [], None
    for kind, text in p.events:
        if kind == "date":
            date = text
            continue
        if date is None:
            continue
        clean = html.unescape(text).replace("’", "'")
        m = REQUIRES_RE.match(clean)
        if m:
            out.append({"date": date, "recipe": m.group("recipe").strip(), "mats": _split_mats(m.group("rest")),
                        "yield": None, "text": clean})
            continue
        y = YIELD_RE.match(clean)
        if y:
            out.append({"date": date, "recipe": y.group("recipe").strip(), "mats": None,
                        "yield": (int(y.group("new")), int(y.group("old"))), "text": clean})
    return out


def line_status(parsed_mats: dict | None, stored: dict, names: dict) -> str:
    """Is an announced change live in our data? parsed_mats {item name: (new, old)};
    stored {item_id: qty}; names {item_id: name}. -> 'live' | 'announced' | 'unclear'."""
    if not parsed_mats:
        return "unclear"
    by_name = {names.get(i, "").lower(): q for i, q in stored.items()}
    news = [by_name.get(n.lower(), 0) == new for n, (new, _) in parsed_mats.items()]
    olds = [by_name.get(n.lower(), 0) == old for n, (_, old) in parsed_mats.items()]
    if all(news):
        return "live"
    if all(olds) or (any(olds) and not any(news)):
        return "announced"
    return "unclear"


# ---------------------------------------------------------------------------
# Writing a change (role ftapp)
# ---------------------------------------------------------------------------
def apply(conn, recipe_id: int, new: dict, source: str, old: dict | None = None,
          yields: tuple | None = None, old_yields: tuple | None = None) -> None:
    """Store a recipe's new materials (and yield) and log the change."""
    if old is None:
        old = {i: q for i, q in conn.execute(
            "SELECT item_id, qty FROM game.recipe_reagent WHERE recipe_id = %s", (recipe_id,))}
    conn.execute("DELETE FROM game.recipe_reagent WHERE recipe_id = %s", (recipe_id,))
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO game.recipe_reagent (recipe_id, item_id, qty) VALUES (%s, %s, %s)",
                        [(recipe_id, i, q) for i, q in canon(new)])
    if yields:
        conn.execute("UPDATE game.recipe SET yield_min = %s, yield_max = %s WHERE recipe_id = %s",
                     (yields[0], yields[1], recipe_id))
    from psycopg.types.json import Jsonb
    conn.execute(
        "INSERT INTO game.recipe_change (recipe_id, source, old_reagents, new_reagents, old_yield, new_yield) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (recipe_id, source, Jsonb([list(x) for x in canon(old)]), Jsonb([list(x) for x in canon(new)]),
         list(old_yields) if old_yields else None, list(yields) if yields else None))


def describe(old: dict, new: dict, names: dict) -> str:
    """'2 Dreamfoil (was 3), 1 Icecap (was 2)' style text for a change."""
    parts = []
    for i in sorted(set(old) | set(new), key=lambda x: names.get(x, str(x))):
        o, n = old.get(i), new.get(i)
        nm = names.get(i, f"item {i}")
        if o == n:
            continue
        if o is None:
            parts.append(f"now {n} {nm} (new)")
        elif n is None:
            parts.append(f"no {nm} (was {o})")
        else:
            parts.append(f"{n} {nm} (was {o})")
    return ", ".join(parts)


def sync_from_api(conn, recipes: list[dict]) -> list[tuple]:
    """Apply Blizzard API recipe data (gamesync.fetch_recipes rows: id, name, reagents,
    lo, hi) to recipes already stored, through decide_api. New recipes are left to
    gamesync, which also needs their items. -> [(recipe row, old reagents, new reagents,
    old yield, new yield)] for each change made."""
    known = {rid: (lo, hi) for rid, lo, hi in conn.execute(
        "SELECT recipe_id, yield_min, yield_max FROM game.recipe")}
    current = {}
    for rid, iid, q in conn.execute("SELECT recipe_id, item_id, qty FROM game.recipe_reagent"):
        current.setdefault(rid, {})[iid] = q
    observed = {rid: {"reagents": as_dict(r), "api_reagents": as_dict(a)} for rid, r, a in conn.execute(
        "SELECT recipe_id, reagents, api_reagents FROM game.recipe_observed")}
    changes = []
    for r in recipes:
        rid = r["id"]
        if rid not in known or not r.get("reagents"):
            continue
        cur = current.get(rid, {})
        store, clear = decide_api(r["reagents"], cur, observed.get(rid))
        y_new, y_old = (r["lo"], r["hi"]), known[rid]
        if clear:
            conn.execute("DELETE FROM game.recipe_observed WHERE recipe_id = %s", (rid,))
        if store is not None or y_new != y_old:
            new = store if store is not None else cur
            apply(conn, rid, new, "blizzard", old=cur, yields=y_new if y_new != y_old else None,
                  old_yields=y_old if y_new != y_old else None)
            changes.append((r, cur, new, y_old, y_new))
    return changes


def sync_from_floor(conn, window_days: int = FLOOR_WINDOW_DAYS) -> list[tuple]:
    """Apply materials that 2+ Floor installs saw in their profession windows.
    -> [(recipe_id, old, new, installs)] for each change made."""
    reports = {}
    for rid, inst, at, reag in conn.execute(
            "SELECT recipe_id, install_id, at, reagents FROM crowd.recipe_seen "
            "WHERE at > now() - make_interval(days => %s)", (window_days,)):
        reports.setdefault(rid, []).append((str(inst), at, reag))
    if not reports:
        return []
    current = {}
    for rid, iid, q in conn.execute("SELECT recipe_id, item_id, qty FROM game.recipe_reagent "
                                    "WHERE recipe_id = ANY(%s)", (list(reports),)):
        current.setdefault(rid, {})[iid] = q
    from psycopg.types.json import Jsonb
    changes = []
    for rid, reps in reports.items():
        cur = current.get(rid, {})
        new = consensus(reps, cur)
        if new is None:
            continue
        installs = len({i for i, _, r in reps if canon(r) == canon(new)})
        prev = conn.execute("SELECT api_reagents FROM game.recipe_observed WHERE recipe_id = %s", (rid,)).fetchone()
        api_before = prev[0] if prev else [list(x) for x in canon(cur)]
        conn.execute(
            "INSERT INTO game.recipe_observed (recipe_id, reagents, api_reagents, installs) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (recipe_id) DO UPDATE SET reagents = EXCLUDED.reagents, installs = EXCLUDED.installs, "
            "confirmed_at = now()",
            (rid, Jsonb([list(x) for x in canon(new)]), Jsonb(api_before), installs))
        apply(conn, rid, new, "floor", old=cur)
        changes.append((rid, cur, new, installs))
    return changes


def planned_from_lines(lines, stored: dict, ids_by_name: dict) -> tuple[dict, list]:
    """Turn announced hotfix lines into recipe changes, for an owner who saw them live in game.
    lines: [(line_id, recipe_id, text, mats {name: [new, old]})]; stored {recipe_id: {item: qty}};
    ids_by_name {lowercase item name: item_id}.
    -> ({recipe_id: (old, new, [line_ids])}, [(line_id, text, why skipped)]).
    A line is used only when every material it names is stored at its "was" amount
    (or already at the new one), so nothing is applied twice or onto a different recipe."""
    plans, skipped = {}, []
    for lid, rid, text, mats in lines:
        if not rid:
            skipped.append((lid, text, "no recipe with that name in Blizzard's data"))
            continue
        if not mats:
            skipped.append((lid, text, "not written as 'now requires N X (was M)'"))
            continue
        cur = dict(plans[rid][1]) if rid in plans else dict(stored.get(rid, {}))
        new, ok = dict(cur), True
        for name, (n, o) in mats.items():
            iid = ids_by_name.get(name.lower())
            if iid is None:
                ok, why = False, f"no item called {name}"
                break
            have = cur.get(iid, 0)
            if have not in (o, n):
                ok, why = False, f"{name} is {have} here, not {o}"
                break
            if n:
                new[iid] = n
            else:
                new.pop(iid, None)
        if not ok:
            skipped.append((lid, text, why))
            continue
        old = plans[rid][0] if rid in plans else dict(stored.get(rid, {}))
        plans[rid] = (old, new, (plans[rid][2] if rid in plans else []) + [lid])
    return {k: v for k, v in plans.items() if canon(v[0]) != canon(v[1]) or v[2]}, skipped
