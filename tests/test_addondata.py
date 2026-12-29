import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import addondata as A  # noqa: E402
import disenchant as D  # noqa: E402

T = dt.datetime(2026, 12, 10, 21, 0, tzinfo=dt.timezone.utc)


def test_rows_keep_field_order_and_drop_trailing_nils():
    items = {2589: {"market_c": 120, "p5_c": 110, "min_c": 100, "qty": 45, "region_c": 130,
                    "avg7_c": 115, "sold_per_day": 3.25, "sell_through": 0.8125},
             14047: {"p5_c": 900, "qty": 3, "craft_c": 700, "farm": True},
             1: {}}
    text = A.build(110, "US PvP • Alliance", T, items, D.table_json())
    assert "[2589]={120,110,100,45,130,115,3.25,0.812}," in text or "[2589]={120,110,100,45,130,115,3.25,0.813}," in text
    assert "[14047]={nil,900,nil,3,nil,nil,nil,nil,700,1}," in text
    assert "[1]=" not in text                      # nothing known -> not listed
    assert 'realm = "US PvP - Alliance"' in text and "format = 2" in text
    assert f"updated = {int(T.timestamp())}" in text


def test_no_tsm_and_ascii_only():
    text = A.build(110, "EU PvE • Horde \"x\"", T, {5: {"p5_c": 1}}, D.table_json())
    assert "tsm" not in text.lower() and "tradeskill" not in text.lower()
    assert text.isascii()
    assert '\\"x\\"' in text


def test_de_block_has_every_kind_and_salvager():
    text = A.de_block(D.table_json())
    for k in D.KINDS:
        assert f"{k}={{" in text
    assert "salvager=0.15" in text and "reqOffset=5" in text
    assert "{61,65,{" in text                      # armor item level 61-65 band


def test_craft_costs_cheapest_repeatable_per_item():
    rows = [{"out": 10, "cost_c": 1000, "mats": {"avg_yield": 2}},
            {"out": 10, "cost_c": 600, "mats": {"avg_yield": 1}},
            {"out": 10, "cost_c": 100, "mats": {"avg_yield": 1, "cooldown": True}},
            {"out": 11, "cost_c": 300, "mats": {"avg_yield": 1, "farm": [5]}}]
    assert A.craft_costs(rows) == {10: (500, False), 11: (300, True)}


def test_lua_numbers():
    assert A.lua_num(None) == "nil" and A.lua_num(3.0) == "3" and A.lua_num(0.5) == "0.5"
    assert A.lua_num(float("nan")) == "nil" and A.lua_num(True) == "1"


def test_names_and_recipes_blocks():
    import datetime as _dt
    recipes = [{"recipe_id": 7418, "out": None, "profession": "Enchanting", "cost_c": 500, "name": 'Enchant "Bracer"',
                "mats": {"reagents": [{"item_id": 10940, "qty": 1}], "avg_yield": 1, "cooldown": True, "farm": True},
                "skill_learn": 1, "skill_yellow": 70, "skill_green": 90, "skill_gray": 110},
               {"recipe_id": 2337, "out": 4, "profession": "Alchemy", "cost_c": 358, "name": "x",
                "mats": {"reagents": [{"item_id": 1, "qty": 2}], "avg_yield": 1.5},
                "skill_learn": None, "skill_yellow": None, "skill_green": None, "skill_gray": None}]
    text = A.build(110, "US", _dt.datetime(2026, 12, 17, tzinfo=_dt.timezone.utc), {}, D.table_json(),
                           names={4: "Healing Potion"}, recipes=recipes)
    assert '[4]="Healing Potion",' in text
    assert 'profs = {"Alchemy","Enchanting"},' in text
    assert '[2337]={4,1,358,1.5,0,0,0,0,0,{1,2},nil,"b"},' in text    # no output name, unknown skills = 0
    assert '[7418]={0,2,500,1,1,70,90,110,3,{10940,1},"Enchant \\"Bracer\\"","b"},' in text   # cooldown + farm flags
    # how each material is got, and vendor prices, for re-pricing at the newest prices (addon 2.3 beta.11)
    mixed = [{"recipe_id": 3, "out": 5, "profession": "Tailoring", "cost_c": 30, "name": "x",
              "mats": {"reagents": [{"item_id": 2996, "qty": 1, "how": "craft", "unit_c": 20},
                                    {"item_id": 2320, "qty": 1, "how": "vendor", "unit_c": 10},
                                    {"item_id": 9, "qty": 1, "how": "farm"}], "avg_yield": 1},
              "skill_learn": 1, "skill_yellow": 2, "skill_green": 3, "skill_gray": 4}]
    t2 = A.build(110, "US", None, {}, D.table_json(), recipes=mixed)
    assert '{2996,1,2320,1,9,1},nil,"cvf"}' in t2 and "matVendor = {[2320]=10}," in t2
    # older files without the extras still build
    assert "recipes" not in A.build(110, "US", None, {}, D.table_json())


def test_routes_block():
    routes = {"Alchemy": [
        {"from_skill": 60, "to_skill": 100, "recipe_id": 2337, "est_crafts": 49.2, "pattern_source": "Vendor",
         "pattern_item_id": 9002, "name": "Healing Potion",
         "mats": [{"item_id": 3371, "qty": 49, "source": "Vendor", "unit_live_c": 4},
                  {"item_id": 2447, "qty": 49, "source": "AH", "unit_live_c": 30}]},
        {"from_skill": 1, "to_skill": 60, "recipe_id": 2330, "est_crafts": 60, "pattern_source": "Trainer",
         "pattern_item_id": None, "name": 'Minor "Healing"', "mats": []}]}
    lines = "\n".join(A.routes_block(routes, {2337}))
    # skill order; crafts rounded up; the name only for a recipe the file doesn't carry
    assert '["Alchemy"]={{1,60,2330,60,"Trainer",nil,"Minor \\"Healing\\""},{60,100,2337,50,"Vendor",9002}},' in lines
    assert "routeVendor = {[3371]=4}," in lines            # only vendor-bought materials
    assert "routes" in A.build(110, "US", None, {}, D.table_json(), routes=routes)
    assert "routes" not in A.build(110, "US", None, {}, D.table_json(), routes={})


def test_hist_rows():
    pts = [None] * 23 + [90, 100, 110, None, 100]
    rows = A.hist_rows({5: pts, 6: [None] * 27 + [50]}, {5: [1, 2, 3, 4, 5, 6, 7]})
    assert 6 not in rows                                     # too few points to chart
    vals = rows[5].strip("{}").split(",")
    assert vals[0] == "100" and len(vals) == 1 + 28 + 7
    assert vals[24:29] == ["900", "1000", "1100", "0", "1000"] and vals[29:] == ["1", "2", "3", "4", "5", "6", "7"]


def test_data_zip_is_an_addon_folder():
    import io
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(A.data_zip("ForeverTickerData = { format = 2 }\n")))
    assert sorted(z.namelist()) == ["ForeverTicker_Data/Data.lua", "ForeverTicker_Data/ForeverTicker_Data.toc"]
    toc = z.read("ForeverTicker_Data/ForeverTicker_Data.toc").decode()
    assert "## Interface: " + A.ADDON_INTERFACE in toc and toc.rstrip().endswith("Data.lua")
