"""web/floorlive.py: the Floor's live-layer rules, without a database."""
import os
import subprocess
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "web"))
import floorlive as F  # noqa: E402

LATEST = {i: (95, 100, 5) for i in range(100)}


def scan(n, price=100):
    return [(1800000000, i, price - 5, price, 5) for i in range(n)]


def test_full_agreeing_scan_is_trusted():
    assert F.check_scan(scan(60), LATEST, 100)["trusted"]


def test_partial_scan_is_not():
    c = F.check_scan(scan(20), LATEST, 100)
    assert not c["trusted"] and c["coverage"] == 0.2


def test_scan_that_disagrees_with_blizzard_is_not():
    c = F.check_scan(scan(80, price=200), LATEST, 100)
    assert c["agree"] == 0.0 and not c["trusted"]


def test_too_little_overlap_cannot_be_judged():
    c = F.check_scan(scan(60), {i: LATEST[i] for i in range(10)}, 100)
    assert c["agree"] is None and not c["trusted"]


def test_small_moves_need_one_player_big_moves_two():
    assert F.live_backing(140, 100, []) == 1           # +40%
    assert F.live_backing(70, 100, []) == 1            # -30%
    assert F.live_backing(160, 100, []) == 0           # +60%: not alone
    assert F.live_backing(160, 100, [150]) == 2        # a second player within 20%
    assert F.live_backing(160, 100, [100]) == 0        # a second player who disagrees
    assert F.live_backing(160, None, []) == 0          # Blizzard doesn't list it: two needed
    assert F.live_backing(160, None, [170]) == 2


def test_grading_counts_only_items_blizzard_moved():
    g = F.grade([(1, 120, 100), (2, 100, 100), (3, 200, 100), (4, 50, 100)], {1: 118, 2: 100, 3: 120, 4: 55})
    assert (g["graded"], g["within10"], g["closer"]) == (3, 2, 2)
    assert g["score"] is None                           # under 10 graded items: trust stays


def test_trust_moves_slowly():
    assert F.next_trust(0.5, None) == 0.5
    assert F.next_trust(0.5, 1.0) == 0.6
    assert F.next_trust(0.5, 0.0) == 0.4


def test_live_lua_is_valid_lua():
    text = F.live_lua(113, 'US PvP "Horde"', 1800000000, 1799999000, [(13468, 1100000, 1150000, 12, 1799999900, 2)])
    assert "ForeverTickerLive" in text and "[13468] = { 1100000, 1150000, 12, 1799999900, 2 }" in text
    lua = shutil.which("lua5.1")
    if lua:
        p = subprocess.run([lua, "-e", text + "\nassert(ForeverTickerLive.items[13468][2] == 1150000)"],
                           capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
