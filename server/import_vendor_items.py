#!/usr/bin/env python3
"""Which recipe materials a vendor sells (thread, dye, vials, flux, salt, spices,
bait...), so crafts and leveling routes buy them there instead of on the AH.

Blizzard's item data gives every item a buy price, but not whether any vendor
actually sells it. Warcraft Wiki says so in each item's intro, e.g. "Silken
Thread can be purchased for 5s from Trade Goods vendors". An item counts as
vendor-sold only when its wiki intro has a purchase sentence that:
  * names a TYPE of vendor ("trade goods vendors", "reagent vendors", "fishing
    and trade suppliers", innkeepers), not named NPCs or "the following vendors"
    (those are usually Outland and later, or reputation vendors)
  * mentions no zone from Outland, Northrend or later
  * gives a price equal to Blizzard's WoW: Forever buy price, if it gives one
Sentences about limited stock or holidays mark the item limited (not used as a
staple). The price used is Blizzard's, per unit. Unconfirmed until players
see it in game.

Reads normal /wiki/ pages (not api.php), one every 1.5 seconds. Each item is
checked once and rechecked after 90 days (ops.vendor_check).

    import_vendor_items.py            report only
    import_vendor_items.py --apply    write game.vendor_item
    import_vendor_items.py --apply --recheck   look every item up again

Content from Warcraft Wiki is CC BY-SA 4.0, credited on the site's legal page.
"""
import html as htmllib
import os
import re
import sys
import time
from urllib.parse import quote

import psycopg
import requests

DSN = os.environ.get("FT_DSN", "dbname=forever")
WIKI = "https://warcraft.wiki.gg/wiki/"
UA = "ForeverTicker/2.0 (+https://github.com/ForeverTicker/ForeverTicker; vendor material check, new items only)"
DELAY_S = 1.5
RECHECK_DAYS = 90
COIN = {"Gold": 10000, "Silver": 100, "Copper": 1}
BUY_WORDS = re.compile(r"\b(can|could|may) (also )?be (purchased|bought)\b|\bsold by\b|\bavailable from\b", re.I)
# A staple names a TYPE of vendor ("trade goods vendors", "fishing and trade
# suppliers", "all reagent vendors", innkeepers). A named NPC or "the following
# vendors" is a specific seller, usually in a later expansion or behind reputation.
GENERIC_VENDOR = re.compile(
    r"\b(?!(?:the|following|these|those|several|various|many|few|some|select|certain|specific|two|three|four|five|"
    r"limited|other|a|an)\b)[a-z]+\s+(vendors|suppliers|merchants)\b|\binnkeepers\b|\bbartenders\b", re.I)
# Zones that aren't in WoW: Forever (Outland, Northrend and later).
LATER_ZONES = re.compile(
    r"\b(Outland|Netherstorm|Blade's Edge|Nagrand|Zangarmarsh|Hellfire|Terokkar|Shadowmoon|Shattrath|"
    r"Quel'Danas|Silvermoon|Eversong|Ghostlands|Exodar|Azuremyst|Bloodmyst|Northrend|Dalaran|Borean|"
    r"Howling Fjord|Dragonblight|Grizzly Hills|Zul'Drak|Sholazar|Storm Peaks|Icecrown|Wintergrasp|"
    r"Pandaria|Draenor|Broken Isles|Argus|Zandalar|Kul Tiras|Shadowlands|Oribos|Dragon Isles|Valdrakken|"
    r"Khaz Algar|Dornogal|Garrison|Cataclysm|Vashj'ir|Uldum|Deepholm|Twilight Highlands|Hyjal)\b", re.I)
LIMITED = re.compile(r"\blimited (supply|quantit|stock)|\brestock|Winter Veil|Hallow's End|Brewfest|Noblegarden|"
                     r"Midsummer|Love is in the Air|Lunar Festival|Pilgrim's Bounty|Children's Week|Darkmoon|"
                     r"\bduring\b|\bseasonal\b|\bholiday\b", re.I)


def intro_text(page_html: str) -> str | None:
    """The article's opening paragraphs as text, coins written as '5s', '20c'."""
    m = re.search(r'<div[^>]*class="[^"]*mw-parser-output[^"]*"[^>]*>(.*)', page_html, re.S)
    if not m:
        return None
    body = m.group(1)
    paras = re.findall(r"<p>(.*?)</p>", body, re.S)[:3]
    if not paras:
        return None
    text = " ".join(paras)
    # coin icons: <img ... src=".../Silver.png..."> -> "s"
    text = re.sub(r"<img[^>]*?(Gold|Silver|Copper)\.png[^>]*>", lambda g: g.group(1)[0].lower() + " ", text)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", htmllib.unescape(text)).strip()


def prices_in(text: str) -> list[int]:
    """Every coin amount in the text, in copper: '1g 20s' -> 12000, '5s' -> 500."""
    out = []
    for m in re.finditer(r"(?:(\d[\d,]*)\s*g\b\s*)?(?:(\d+)\s*s\b\s*)?(?:(\d+)\s*c\b)?", text):
        g, s, c = m.groups()
        if g or s or c:
            out.append(int((g or "0").replace(",", "")) * 10000 + int(s or 0) * 100 + int(c or 0))
    return out


def judge(text: str | None, buy_c: int, buy_qty: int) -> tuple[bool, int | None, bool, str]:
    """(sold, first wiki price, limited, note) for one item, from the intro's
    purchase sentences only."""
    if not text:
        return False, None, False, "no wiki intro"
    buy = [x for x in re.split(r"(?<=[.!?])\s+", text) if BUY_WORDS.search(x)]
    if not buy:
        return False, None, False, "wiki doesn't say it's sold"
    good = [x for x in buy if GENERIC_VENDOR.search(x) and not LATER_ZONES.search(x)]
    if not good:
        return False, (prices_in(" ".join(buy)) or [None])[0], False, "only named vendors or later-expansion zones"
    found = prices_in(" ".join(good))
    limited = bool(LIMITED.search(" ".join(good)))
    if not found:
        return True, None, limited, "no price on the wiki; Blizzard's used"
    per_unit = buy_c // max(1, buy_qty)
    ok = buy_c in found or per_unit in found
    return ok, found[0], limited, "match" if ok else f"price differs from Blizzard's ({buy_c}c)"


def fetch_intro(session, name: str) -> str | None:
    r = session.get(WIKI + quote(name.replace(" ", "_")), timeout=60)
    if r.status_code != 200:
        return None
    return intro_text(r.text)


def main() -> int:
    apply, recheck = "--apply" in sys.argv, "--recheck" in sys.argv
    session = requests.Session()
    session.headers["User-Agent"] = UA
    with psycopg.connect(DSN) as conn:
        cands = conn.execute("""
            SELECT DISTINCT i.item_id, i.name, (i.meta->>'purchase_price_c')::bigint,
                   coalesce((i.meta->>'purchase_quantity')::int, 1)
            FROM game.recipe_reagent g
            JOIN game.recipe r USING (recipe_id)
            JOIN game.item i ON i.item_id = g.item_id
            LEFT JOIN ops.vendor_check v ON v.item_id = i.item_id
            WHERE r.in_forever AND (i.meta->>'purchase_price_c')::bigint > 0
              AND (%s OR v.item_id IS NULL OR v.checked_at < now() - make_interval(days => %s))
            ORDER BY i.name""", (recheck, RECHECK_DAYS)).fetchall()
        print(f"materials to check on the wiki: {len(cands)}", flush=True)
        results = []
        for n, (iid, name, buy_c, buy_qty) in enumerate(cands, 1):
            try:
                sold, wiki_c, limited, note = judge(fetch_intro(session, name), buy_c, buy_qty)
            except requests.RequestException as e:
                print(f"  ! {name}: {e}", flush=True)
                continue
            results.append((iid, name, buy_c, buy_qty, sold, wiki_c, limited, note))
            if sold:
                print(f"  vendor: {name} {buy_c // max(1, buy_qty)}c each" + (" (limited)" if limited else ""), flush=True)
            elif note.startswith(("price differs", "only named")):
                print(f"  skipped: {name}: wiki {wiki_c}c, {note}", flush=True)
            if n % 50 == 0:
                print(f"  ... {n}/{len(cands)}", flush=True)
            time.sleep(DELAY_S)

        sold = [r for r in results if r[4]]
        print(f"checked {len(results)}: vendor-sold {len(sold)}, not sold or no match {len(results) - len(sold)}")
        if not apply:
            print("report only; add --apply to write")
            return 0
        with conn.transaction():
            for iid, name, buy_c, buy_qty, ok, wiki_c, limited, note in results:
                conn.execute(
                    "INSERT INTO ops.vendor_check (item_id, checked_at, sold, wiki_price_c, limited, note) "
                    "VALUES (%s, now(), %s, %s, %s, %s) ON CONFLICT (item_id) DO UPDATE SET checked_at = now(), "
                    "sold = EXCLUDED.sold, wiki_price_c = EXCLUDED.wiki_price_c, limited = EXCLUDED.limited, "
                    "note = EXCLUDED.note", (iid, ok, wiki_c, limited, note))
                if ok:
                    conn.execute(
                        "INSERT INTO game.vendor_item (item_id, price_c, limited, source) VALUES (%s, %s, %s, 'wiki') "
                        "ON CONFLICT (item_id) DO UPDATE SET price_c = EXCLUDED.price_c, limited = EXCLUDED.limited, "
                        "updated_at = now() WHERE game.vendor_item.source <> 'observed'",
                        (iid, buy_c // max(1, buy_qty), limited))
                else:
                    conn.execute("DELETE FROM game.vendor_item WHERE item_id = %s AND source = 'wiki'", (iid,))
        n_v = conn.execute("SELECT count(*) FROM game.vendor_item WHERE NOT limited").fetchone()[0]
        print(f"written; vendor materials in use: {n_v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
