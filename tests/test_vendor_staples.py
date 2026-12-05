"""Unlimited-stock vendor staples: the list, and the sync that prices it.

Thread and dye never drop and never gather, and a trade-goods vendor never runs
out of them. Pricing them off the auction house is what put Tailoring 1-300 at
721g, nearly all of it thread, and produced a "thin AH supply on Red Dye"
warning about an item with infinite stock.
"""

import pytest

import vendor_staples
from vendor_staples import UNLIMITED_VENDOR_STAPLES, is_staple


def test_list_is_lowercase_and_plausible():
    assert UNLIMITED_VENDOR_STAPLES, "the staple list must not be empty"
    for name in UNLIMITED_VENDOR_STAPLES:
        assert name == name.strip().lower(), f"{name!r} must be stored lowercase and stripped"
        assert not name.startswith("recipe:"), f"{name!r} is a recipe, not a reagent"
        assert not name.startswith("pattern:"), f"{name!r} is a pattern, not a reagent"


def test_the_threads_and_dyes_that_caused_the_bug_are_covered():
    # Every one of these was being bought off the auction house before this list existed.
    for name in ("Fine Thread", "Silken Thread", "Heavy Silken Thread", "Rune Thread",
                 "Red Dye", "Blue Dye", "Coarse Thread", "Bleach"):
        assert is_staple(name), f"{name} is unlimited at any trade-goods vendor"


def test_crafted_and_farmed_materials_are_not_staples():
    """A false positive is the dangerous direction: it would quote a vendor price
    for something no vendor sells."""
    for name in ("Linen Cloth", "Bolt of Linen Cloth", "Peacebloom", "Strange Dust",
                 "Ghost Dye",            # crafted (Recipe: Ghost Dye), not vendor stock
                 "Refined Deeprock Salt",  # crafted from Deeprock Salt, unlike plain Salt
                 "Deeprock Salt",          # drops
                 "Elemental Flux", "Fiery Flux",  # unlike Weak/Strong Flux, not vendor staples
                 "Magenta Dye", "Cerulean Dye", "Viridian Dye",  # Forever-only, unconfirmed
                 "Imbued Vial"):
        assert not is_staple(name), f"{name} must not be treated as unlimited vendor stock"


def test_is_staple_handles_junk():
    for value in (None, "", "   ", "no such item"):
        assert not is_staple(value)
    assert is_staple("  FINE THREAD  "), "matching ignores case and surrounding space"


# ---------------------------------------------------------------- the daily sync

def _blizzard_items():
    """Shaped like sync_forever_catalog's `items`: id -> Blizzard item payload."""
    return {
        2321: {"id": 2321, "name": "Fine Thread", "purchase_price": 100, "purchase_quantity": 1},
        14341: {"id": 14341, "name": "Rune Thread", "purchase_price": 5000, "purchase_quantity": 1},
        3371: {"id": 3371, "name": "Empty Vial", "purchase_price": 100, "purchase_quantity": 5},
        2320: {"id": 2320, "name": "Coarse Thread", "purchase_price": 10, "purchase_quantity": 1},
    }


def test_sync_adds_missing_staples_and_corrects_prices(db, monkeypatch):
    sync = pytest.importorskip("sync_forever_catalog")
    monkeypatch.setattr(sync, "DRY", False, raising=False)
    # Coarse Thread is already listed, at a stale price; the rest are missing entirely.
    db.execute("DELETE FROM vendor_prices")
    db.execute("INSERT INTO vendor_prices VALUES ('Coarse Thread', 999)")

    sync.sync_vendor_prices(db, _blizzard_items())

    got = {n.lower(): p for n, p in db.execute("SELECT name, price_copper FROM vendor_prices")}
    assert got["coarse thread"] == 10, "an existing name gets Blizzard's price"
    assert got["fine thread"] == 100, "a missing staple is added"
    assert got["rune thread"] == 5000
    # purchase_price is for the whole stack; the list stores a unit price
    assert got["empty vial"] == 20, "100c for 5 vials = 20c each"


def test_sync_never_invents_a_price(db, monkeypatch):
    """A staple Blizzard has no purchase_price for is reported, not guessed at."""
    sync = pytest.importorskip("sync_forever_catalog")
    monkeypatch.setattr(sync, "DRY", False, raising=False)
    db.execute("DELETE FROM vendor_prices")

    sync.sync_vendor_prices(db, {2321: {"id": 2321, "name": "Fine Thread", "purchase_price": 100}})

    got = {n.lower() for (n,) in db.execute("SELECT name FROM vendor_prices")}
    assert got == {"fine thread"}, "only the staple Blizzard priced was added"
    assert len(got) < len(UNLIMITED_VENDOR_STAPLES)


def test_sync_is_idempotent(db, monkeypatch):
    sync = pytest.importorskip("sync_forever_catalog")
    monkeypatch.setattr(sync, "DRY", False, raising=False)
    db.execute("DELETE FROM vendor_prices")
    items = _blizzard_items()

    def listed():
        return sorted((str(n), int(p)) for n, p in db.execute("SELECT name, price_copper FROM vendor_prices"))

    sync.sync_vendor_prices(db, items)
    first = listed()
    sync.sync_vendor_prices(db, items)   # a second daily run must not duplicate or drift
    assert listed() == first
