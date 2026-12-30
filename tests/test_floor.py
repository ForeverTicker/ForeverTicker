import json
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import floor as F  # noqa: E402
import disenchant as D  # noqa: E402

NOW = 1_800_000_000
INSTALL = str(uuid.uuid4())


def env(**kw):
    up = {"v": 1, "install": INSTALL, "house": 110, "app": "2.0.0", "addon": "2.0.0"}
    up.update(kw)
    return json.dumps(up).encode()


def test_envelope_ok_and_normalised():
    e = F.check_envelope(env())
    assert e == {"install": INSTALL, "house": 110, "app": "2.0.0", "addon": "2.0.0"}


@pytest.mark.parametrize("body", [
    b"not json", json.dumps([1]).encode(), env(v=2), env(install="abc"),
    env(install=str(uuid.uuid1())), env(house="110"), env(app="2.0.0; rm -rf"), env(scans={}),
])
def test_envelope_rejections(body):
    with pytest.raises(F.Rejected):
        F.check_envelope(body)


def test_no_ip_or_identity_fields_in_format():
    # the documented format carries no names, IPs or accounts
    doc = F.__doc__.lower()
    for bad in ("ip", "character", "account", "battletag", "guild"):
        assert f'"{bad}' not in doc


def test_scan_rows_checked():
    up = {"scans": [{"at": NOW - 60, "items": [[2589, 100, 120, 5], [2589, 130, 120, 5], [0, 1, 1, 1],
                                                 [3, 1, 1, 0], "x", [4, 1, 2]]},
                    {"at": NOW - 3 * 86400, "items": [[5, 1, 1, 1]]}]}
    got = F.parse(up, NOW)["scan"]
    assert got["rows"] == [(NOW - 60, 2589, 100, 120, 5)]
    assert got["sent"] == 7


def test_changed_scan_rows_skips_unchanged_and_keeps_newest():
    rows = [(NOW - 100, 1, 10, 12, 3), (NOW - 50, 1, 11, 12, 3), (NOW - 50, 2, 5, 5, 1)]
    assert F.changed_scan_rows(rows, {2: (5, 5, 1)}) == [(NOW - 50, 1, 11, 12, 3)]


def test_trades_vendors_sales():
    up = {"trades": [[NOW - 10, "sell", 2589, 20, 150], [NOW - 10, "steal", 1, 1, 1],
                     [NOW - 40 * 86400, "buy", 1, 1, 1], [NOW + 3600, "buy", 1, 1, 1]],
          "vendors": [[NOW, 2320, 10, 1, 0], [NOW, 2320, 10, 1, "yes"]],
          "vendor_sales": [[NOW, 2589, 5, 13], [NOW, 2589, 0, 13]]}
    p = F.parse(up, NOW)
    assert p["trade"]["rows"] == [(NOW - 10, "sell", 2589, 20, 150)] and p["trade"]["sent"] == 4
    assert p["vendor"]["rows"] == [(NOW, 2320, 10, 1, False)]
    assert p["vendor_sale"]["rows"] == [(NOW, 2589, 5, 13)]


def test_skills_and_trainers_need_a_recipe_reference():
    up = {"skills": [[NOW, "Tailoring", 150, 1, 0, 4305, "Bolt of Silk Cloth"],
                     [NOW, "Tailoring", 150, 4, 0, 4305, "x"], [NOW, "Knitting", 1, 0, 0, 1, "x"],
                     [NOW, "Tailoring", 150, 0, 0, 0, ""]],
          "trainers": [[NOW, "Alchemy", 900, 125, 0, 0, "Elixir of Fortitude"]]}
    p = F.parse(up, NOW)
    assert p["skill"]["rows"] == [(NOW, "Tailoring", 150, 1, 0, 4305, "Bolt of Silk Cloth")]
    assert p["trainer"]["rows"] == [(NOW, "Alchemy", 900, 125, 0, 0, "Elixir of Fortitude")]


def test_disenchant_rows_and_plausibility():
    up = {"disenchants": [[NOW, 14047, [[16204, 3], [16203, 2]]], [NOW, 14047, [[16204, 99]]], [NOW, 1, []]]}
    rows = F.parse(up, NOW)["disenchant"]["rows"]
    assert rows == [(NOW, 14047, ((16203, 2), (16204, 3)), None)]               # older addons: Salvager unknown
    allowed = D.allowed_outcomes("armor", 61)
    assert F.check_disenchant(rows[0], "armor", allowed)
    assert not F.check_disenchant((NOW, 1, ((20725, 1),)), "armor", D.allowed_outcomes("armor", 16))
    assert not F.check_disenchant(rows[0], None, {})
    # beta.12+: a 4th field says whether the Arcane Salvager was on (0 / 1 / 2); anything else is refused
    up = {"disenchants": [[NOW, 14047, [[16204, 1]], 1], [NOW, 14047, [[16204, 2]], 0], [NOW, 14047, [[16204, 1]], 7]]}
    assert [r[3] for r in F.parse(up, NOW)["disenchant"]["rows"]] == [1, 0]
    # a WoW: Forever-only material (no Classic tier) is accepted, within reason, so the odds can learn it
    malleable = 999001
    epic = D.allowed_outcomes("epic", 61)
    assert F.check_disenchant((NOW, 1, ((20725, 1), (malleable, 3)), 0), "epic", epic, frozenset({malleable}))
    assert not F.check_disenchant((NOW, 1, ((20725, 1), (malleable, 30)), 0), "epic", epic, frozenset({malleable}))
    assert not F.check_disenchant((NOW, 1, ((20725, 1), (malleable, 3)), 0), "epic", epic)   # unknown item


def test_dedupe_is_stable_and_install_specific():
    a = F.dedupe(INSTALL, "trade", [1, "sell", 2, 3, 4])
    assert a == F.dedupe(INSTALL, "trade", [1, "sell", 2, 3, 4])
    assert a != F.dedupe(str(uuid.uuid4()), "trade", [1, "sell", 2, 3, 4])
