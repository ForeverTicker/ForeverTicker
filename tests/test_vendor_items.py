import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import import_vendor_items as V  # noqa: E402

COIN = '<img alt="{a}" src="/images/thumb/{n}.png/14px-{n}.png?abc" width="14" height="14">'


def page(intro):
    return ('<html><body><div id="content"><div class="mw-content-ltr mw-parser-output" lang="en">'
            '<table class="infobox"><tr><td>Silken Thread</td></tr></table>'
            f'<p>{intro}</p><p>Second paragraph.</p><h2>As an ingredient</h2></div></div></body></html>')


def coin(n, kind):
    return f"{n}" + COIN.format(a=kind[0].lower(), n=kind)


def test_reads_coins_from_intro():
    t = V.intro_text(page(f'<b>Silken Thread</b> can be purchased for {coin(5, "Silver")} from '
                          '<a href="/wiki/Category:Trade_Goods_vendors">Trade Goods vendors</a>.'))
    assert "can be purchased for 5s" in t
    assert V.prices_in(t) == [500]


def test_mixed_coins():
    assert V.prices_in("costs 1g 20s or 2g 5c") == [12000, 20005]


def test_sold_when_wiki_and_blizzard_agree():
    t = V.intro_text(page(f"Silken Thread can be purchased for {coin(5, 'Silver')} from vendors."))
    assert V.judge(t, 500, 1)[0] is True


def test_price_per_stack_also_matches():
    t = V.intro_text(page(f"Simple Wood can be purchased for {coin(38, 'Copper')} from vendors."))
    assert V.judge(t, 190, 5)[0] is True          # Blizzard: 190c for 5 -> 38c each


def test_not_sold_when_prices_differ():
    t = V.intro_text(page(f"Thing can be purchased for {coin(2, 'Gold')} from a vendor in Dornogal."))
    sold, wiki_c, _, note = V.judge(t, 500, 1)
    assert sold is False and wiki_c == 20000 and "differs" in note


def test_not_sold_when_wiki_never_says_so():
    t = V.intro_text(page("Runecloth is a cloth dropped by humanoids."))
    assert V.judge(t, 400, 1)[0] is False


def test_limited_stock_flagged():
    t = V.intro_text(page(f"Can be purchased for {coin(1, 'Gold')} in limited supply from Gigget."))
    assert V.judge(t, 10000, 1)[2] is True


def test_no_page():
    assert V.judge(None, 500, 1)[0] is False
