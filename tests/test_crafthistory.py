import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import crafthistory as H  # noqa: E402


def m(item, qty, how, unit=None):
    return {"item_id": item, "qty": qty, "how": how, "unit_c": unit}


def test_flatten_buys_vendor_and_farm():
    ah, fixed = H.flatten([m(1, 4, "buy"), m(2, 2, "vendor", 500), m(3, 6, "farm")], 1, {})
    assert ah == {1: 4.0} and fixed == 1000


def test_crafted_material_is_broken_down_and_yield_divides():
    # Gloves: 2 bolts (crafted, 1 bolt = 4 cloth) + 1 thread (vendor 50); makes 1
    makers = {10: ([m(1, 4, "buy")], 1)}
    ah, fixed = H.flatten([m(10, 2, "craft"), m(2, 1, "vendor", 50)], 1, makers)
    assert ah == {1: 8.0} and fixed == 50
    # same recipe making 2 per craft halves everything
    ah, fixed = H.flatten([m(10, 2, "craft"), m(2, 1, "vendor", 50)], 2, makers)
    assert ah == {1: 4.0} and fixed == 25


def test_unknown_maker_gives_no_history():
    assert H.flatten([m(10, 2, "craft")], 1, {}) is None


def test_series_carries_last_price_forward_and_skips_before_first():
    prices = {1: [(100, 10), (300, 20)]}
    out = H.series({1: 2.0}, 5, prices, [50, 100, 200, 300, 400])
    assert out == [(50, None), (100, 25), (200, 25), (300, 45), (400, 45)]


def test_series_works_with_day_strings():
    prices = {1: [("2026-12-01", 10), ("2026-12-03", 30)]}
    out = H.series({1: 1.0}, 0, prices, ["2026-12-01", "2026-12-02", "2026-12-03"])
    assert out == [("2026-12-01", 10), ("2026-12-02", 10), ("2026-12-03", 30)]
