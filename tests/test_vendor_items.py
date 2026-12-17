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
    t = V.intro_text(page(f"Silken Thread can be purchased for {coin(5, 'Silver')} from Trade Goods vendors."))
    assert V.judge(t, 500, 1)[0] is True


def test_price_per_stack_also_matches():
    t = V.intro_text(page(f"Simple Wood can be purchased for {coin(38, 'Copper')} from trade suppliers."))
    assert V.judge(t, 190, 5)[0] is True          # Blizzard: 190c for 5 -> 38c each


def test_not_sold_when_prices_differ():
    t = V.intro_text(page(f"Thing can be purchased for {coin(2, 'Gold')} from general goods vendors."))
    sold, wiki_c, _, note = V.judge(t, 500, 1)
    assert sold is False and wiki_c == 20000 and "differs" in note


def test_not_sold_when_wiki_never_says_so():
    t = V.intro_text(page("Runecloth is a cloth dropped by humanoids."))
    assert V.judge(t, 400, 1)[0] is False


def test_limited_stock_flagged():
    t = V.intro_text(page(f"Can be purchased for {coin(1, 'Gold')} in limited supply from engineering suppliers."))
    assert V.judge(t, 10000, 1)[2] is True


def test_no_page():
    assert V.judge(None, 500, 1)[0] is False


def test_named_outland_vendor_is_not_a_staple():
    # Scroll of Intellect IV, Major Mana Potion: real wiki wording
    t = V.intro_text(page(f"This item can be purchased for {coin(6, 'Silver')} from Dealer Hazzin "
                          "&lt;General Provisioner&gt; in Netherstorm."))
    assert V.judge(t, 600, 1)[0] is False
    t = V.intro_text(page(f"This item can be purchased for {coin(60, 'Silver')} from the following vendors: "
                          "Lieutenant General Andorov in Silithus, Daga Ramba in Blade's Edge Mountains."))
    assert V.judge(t, 6000, 1)[0] is False


def test_drop_with_a_named_seller_is_not_a_staple():
    # Large Venom Sac
    t = V.intro_text(page("Large Venom Sac is a crafting reagent that drops from most scorpids and spiders. "
                          f"It is also sold by Darlia for {coin(7, 'Silver')}{coin(40, 'Copper')}."))
    assert V.judge(t, 740, 1)[0] is False


def test_generic_vendor_with_no_price_uses_blizzards():
    # Empty Vial's intro names vendor types but no price
    t = V.intro_text(page("Empty Vial is a crafting reagent that can be purchased from trade goods vendors, "
                          "alchemy vendors, poison vendors, and others. Starting in Cataclysm, all vials changed."))
    sold, wiki_c, limited, note = V.judge(t, 4, 1)
    assert sold is True and wiki_c is None and not limited


def test_real_staples():
    t = V.intro_text(page(f"Nightcrawlers can be purchased for {coin(1, 'Silver')} from fishing and trade "
                          "suppliers. They can also be looted from most undead monsters."))
    assert V.judge(t, 100, 1)[0] is True
    t = V.intro_text(page("Maple Seed was needed by druids to give Rebirth to dead allies. This item can be "
                          f"purchased from all reagent vendors in unlimited supply for {coin(2, 'Silver')}."))
    assert V.judge(t, 200, 1)[0] is True


def test_holiday_item_is_limited():
    t = V.intro_text(page(f"Snowball can be purchased for {coin(2, 'Copper')} from innkeepers during Feast of "
                          "Winter Veil."))
    sold, _, limited, _ = V.judge(t, 2, 1)
    assert sold is True and limited is True
