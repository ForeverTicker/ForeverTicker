#!/usr/bin/env python3
"""Build the daily "ForeverTicker Prices" pack for CurseForge: every realm's prices, so the addon
has prices the moment it's installed, without the app.

    python3 server/build_price_pack.py out/ForeverTicker-Prices.zip

Fetches each realm's price file from foreverticker.com (the same file the app downloads) and
writes one load-on-demand folder per realm, ForeverTicker_Prices_<house>. The addon loads only
the folder for the character's own realm (addon/ForeverTicker/Pack.lua), so memory use is the
same as one price file. Each file sets ForeverTickerPack, never ForeverTickerData, so it can't
clash with the app's file. Standard library only (runs in GitHub Actions).
"""
from __future__ import annotations

import datetime as dt
import io
import sys
import urllib.request
import zipfile

SITE = "https://foreverticker.com"
INTERFACE = "16001"
REGIONS = {"US": (0, [110, 111, 113, 114, 119, 120, 123, 124]),
           "EU": (10000, [110, 111, 113, 114, 119, 120, 123, 124]),
           "KR": (20000, [110, 111, 113, 114]),
           "TW": (30000, [110, 111, 113, 114])}
KIND = {110: "PvP Alliance", 113: "PvP Horde", 111: "PvE Alliance", 114: "PvE Horde",
        123: "RP-PvP Alliance", 124: "RP-PvP Horde", 119: "RP Alliance", 120: "RP Horde"}
FROM, TO = "ForeverTickerData = {", "ForeverTickerPack = {"


def houses():
    for region, (off, nums) in REGIONS.items():
        for n in nums:
            yield off + n, f"{region} {KIND[n]}"


def fetch(house: int) -> str:
    req = urllib.request.Request(f"{SITE}/api/addon/{house}.lua",
                                 headers={"User-Agent": "ForeverTicker-PricePack/1"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read().decode("utf-8")


def pack_lua(text: str) -> str:
    """The realm's price file, assigned to ForeverTickerPack instead of ForeverTickerData."""
    if text.count(FROM) != 1:
        raise ValueError("price file doesn't have exactly one ForeverTickerData table")
    return text.replace(FROM, TO, 1)


def toc(house: int, label: str, version: str) -> str:
    return (f"## Interface: {INTERFACE}\r\n## Title: ForeverTicker Prices: {label}\r\n"
            f"## Notes: Daily prices for ForeverTicker on {label}. Loaded only on that realm.\r\n"
            "## Author: ForeverTicker\r\n## LoadOnDemand: 1\r\n## Dependencies: ForeverTicker\r\n"
            f"## Version: {version}\r\n\r\nPrices.lua\r\n")


def build(fetcher=fetch, version: str | None = None) -> bytes:
    version = version or dt.datetime.now(dt.timezone.utc).strftime("%Y.%m.%d")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for house, label in houses():
            folder = f"ForeverTicker_Prices_{house}"
            z.writestr(f"{folder}/{folder}.toc", toc(house, label, version))
            z.writestr(f"{folder}/Prices.lua", pack_lua(fetcher(house)))
    return buf.getvalue()


def main() -> int:
    out = sys.argv[1] if len(sys.argv) > 1 else "ForeverTicker-Prices.zip"
    data = build()
    with open(out, "wb") as f:
        f.write(data)
    print(f"wrote {out}: {len(data) / 1e6:.1f} MB, {sum(1 for _ in houses())} realms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
