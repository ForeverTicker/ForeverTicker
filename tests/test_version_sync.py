"""The committed version must be the same in every place that declares it.

CI stamps the git tag into `addon/ForeverTicker.toc` and `CompanionVersion` at
release time, so the committed values never reach a GitHub release. They do
reach users, though: the website reads the committed `.toc` for
`/api/addon/info` and for the ZIP it builds itself. When the two drift, the
addon downloaded from foreverticker.com reports one version in-game while the
companion reports another, and the addon's stale-version warning can misfire.
"""

import os
import re

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOC = os.path.join(REPO, "addon", "ForeverTicker.toc")
APP_CS = os.path.join(REPO, "addon", "ForeverTickerApp.cs")

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?$")


def _toc_version() -> str:
    with open(TOC, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"^##\s*Version:\s*(.+?)\s*$", line.strip())
            if m:
                return m.group(1)
    raise AssertionError(f"{TOC} has no '## Version:' line")


def _companion_version() -> str:
    with open(APP_CS, encoding="utf-8") as f:
        m = re.search(r'CompanionVersion\s*=\s*"([^"]+)"', f.read())
    if not m:
        raise AssertionError(f"{APP_CS} has no CompanionVersion constant")
    return m.group(1)


def test_toc_and_companion_versions_match():
    toc, companion = _toc_version(), _companion_version()
    assert toc == companion, (
        f"addon/ForeverTicker.toc says {toc!r} but CompanionVersion says "
        f"{companion!r}. Bump both together (see docs/RELEASING.md)."
    )


def test_committed_version_is_well_formed():
    version = _toc_version()
    assert VERSION_RE.match(version), (
        f"{version!r} is not a MAJOR.MINOR.PATCH[-prerelease] version; the "
        "release workflow stamps the tag minus its leading 'v'."
    )
    assert not version.startswith("v"), "store the version without a leading 'v'"
