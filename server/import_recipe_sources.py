#!/usr/bin/env python3
"""Import recipe learn levels and sources from Warcraft Wiki's WoW: Forever pages.

Blizzard publishes neither when a recipe can first be learned nor where it comes
from. Warcraft Wiki keeps "Forever <profession> patterns" pages listing, per
recipe: Item | Skill (learn level) | Type | New? | Source (Trainer, Vendor,
Drop, Quest or ?). Content is CC BY-SA 4.0, credited on the site's legal page.

    import_recipe_sources.py            report only
    import_recipe_sources.py --apply    write

Writes game.recipe.learned_from ('trainer', 'vendor', 'drop', 'quest' or
'unknown') and skill_learn (learn_source = 'wiki'). A learn level a player
confirmed in game (learn_source = 'observed') is never overwritten. Skill-up
colours (yellow / green / gray) stay as the client export set them.
"""
import re
import sys
import time
from collections import defaultdict
from html.parser import HTMLParser

import psycopg
import requests

DSN = "dbname=forever"
API = "https://warcraft.wiki.gg/api.php"
UA = "ForeverTicker/2.0 (+https://github.com/ForeverTicker/ForeverTicker; recipe source import, run weekly at most)"
PAGES = {   # profession name -> candidate page titles (first that exists wins)
    "Tailoring": ["Forever tailoring patterns"],
    "Leatherworking": ["Forever leatherworking patterns"],
    "Blacksmithing": ["Forever blacksmithing plans"],
    "Engineering": ["Forever engineering schematics"],
    "Alchemy": ["Forever alchemy recipes"],
    "Enchanting": ["Forever enchanting formulas"],
    "Cooking": ["Forever cooking recipes"],
    "First Aid": ["Forever first aid manuals", "Forever first aid recipes"],
}
SOURCES = {"trainer": "trainer", "vendor": "vendor", "drop": "drop", "quest": "quest"}


class Tables(HTMLParser):
    """Collects every table as a list of rows of cell texts."""
    def __init__(self):
        super().__init__()
        self.tables, self._row, self._cell, self._depth = [], None, None, 0

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._depth += 1
            self.tables.append([])
        elif tag == "tr" and self._depth:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row and self.tables:
                self.tables[-1].append(self._row)
            self._row = None
        elif tag == "table":
            self._depth = max(0, self._depth - 1)

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def fetch(title):
    r = requests.get(API, params={"action": "parse", "page": title, "prop": "text", "format": "json",
                                  "formatversion": 2, "redirects": 1},
                     headers={"User-Agent": UA}, timeout=60)
    js = r.json()
    if "error" in js:
        return None
    return js["parse"]["text"]


def rows_from(html):
    p = Tables()
    p.feed(html)
    out = []
    for t in p.tables:
        if not t:
            continue
        head = [h.lower().rstrip("?") for h in t[0]]
        if "item" not in head or "skill" not in head or "source" not in head:
            continue
        i_item, i_skill, i_src = head.index("item"), head.index("skill"), head.index("source")
        for r in t[1:]:
            if len(r) <= max(i_item, i_skill, i_src):
                continue
            name = r[i_item].strip("[] ")
            m = re.match(r"\d+", r[i_skill])
            if not name or not m:
                continue
            src = SOURCES.get(r[i_src].strip().lower(), "unknown")
            out.append((name, int(m.group()), src))
    return out


def main() -> int:
    apply = "--apply" in sys.argv
    with psycopg.connect(DSN) as conn:
        prof_ids = dict(conn.execute("SELECT name, profession_id FROM game.profession").fetchall())
        updates, report = [], []
        for prof, titles in PAGES.items():
            html, used = None, None
            for t in titles:
                html = fetch(t)
                time.sleep(1)               # be polite to the wiki
                if html:
                    used = t
                    break
            if not html:
                report.append(f"  {prof:15} no page found ({', '.join(titles)})")
                continue
            wiki = rows_from(html)
            wiki_by_name = defaultdict(list)
            for name, skill, src in wiki:
                if (skill, src) not in wiki_by_name[name.lower()]:
                    wiki_by_name[name.lower()].append((skill, src))
            recipes = defaultdict(list)
            for rid, name, learn_src, yellow in conn.execute(
                    "SELECT recipe_id, lower(name), learn_source, skill_yellow FROM game.recipe "
                    "WHERE profession_id = %s ORDER BY recipe_id", (prof_ids.get(prof),)):
                recipes[name].append((rid, learn_src, yellow))
            matched, by_src = 0, defaultdict(int)
            for key, rows in wiki_by_name.items():
                group = recipes.get(key, [])
                if not group:
                    continue
                rows = sorted(rows)
                # Same name more than once (Crimson Silk Robe at 170 and 205): the lower
                # learn level goes to the recipe that turns yellow earlier.
                group = sorted(group, key=lambda g: (g[2] is None, g[2] or 0, g[0]))
                for i, (rid, learn_src, _) in enumerate(group):
                    if learn_src == "observed":
                        continue
                    skill, src = rows[min(i, len(rows) - 1)]
                    updates.append((src, skill, rid))
                    matched += 1
                    by_src[src] += 1
            seen = wiki_by_name
            report.append(f"  {prof:15} {len(seen):4} on the wiki, {matched:4} matched  "
                          + ", ".join(f"{k} {v}" for k, v in sorted(by_src.items())) + f"   ({used})")
        print("recipe sources from Warcraft Wiki (CC BY-SA 4.0):")
        print("\n".join(report))
        if not apply:
            print("report only; add --apply to write")
            return 0
        with conn.transaction():
            conn.cursor().executemany(
                "UPDATE game.recipe SET learned_from = %s, skill_learn = %s, learn_source = 'wiki' "
                "WHERE recipe_id = %s AND learn_source IS DISTINCT FROM 'observed'", updates)
        print(f"written: {len(updates):,} recipes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
