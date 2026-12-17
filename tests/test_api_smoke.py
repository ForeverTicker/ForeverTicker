"""Every public address answers without a server error, against a real database built from
sql/schema.sql (empty or filled). Catches a route that breaks when another one changes, like
the price-file .zip did. Skipped unless FT_TEST_DSN points at such a database."""
import os
import sys

import pytest

DSN = os.environ.get("FT_TEST_DSN")
if not DSN:
    pytest.skip("FT_TEST_DSN not set", allow_module_level=True)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "web"))
os.environ["FT_DSN"] = DSN
os.environ.setdefault("FT_ICON_DIR", "/tmp/ft-test-icons")

from fastapi.testclient import TestClient  # noqa: E402
import api  # noqa: E402

H = 113
PATHS = [
    "/", "/legal", "/privacy", "/transparency", "/robots.txt", "/favicon.ico",
    "/api/health", "/api/search?q=lotus", "/api/crafts/113", "/api/crafts/113?profession=Alchemy",
    "/api/profits/113", "/api/enchants/113", "/api/changes", "/api/changes?house_id=113",
    "/api/ticker/113/13468", "/api/consumes/113?items=13444:5,13468:1",
    "/api/addon/113.lua", "/api/addon/113.zip", "/api/live/113.lua",
    "/api/disenchant/table", "/api/disenchant/113/item/9001", "/api/disenchant/113/deals",
    "/api/disenchant/113/craft", "/api/disenchant/113/calc?kind=armor&ilvl=50",
    "/api/movers?house_id=113", "/api/leveling/113/Alchemy", "/api/floor/stats",
]


@pytest.fixture(scope="module")
def client():
    return TestClient(api.app, raise_server_exceptions=False)


@pytest.mark.parametrize("path", PATHS)
def test_no_server_errors(client, path):
    r = client.get(path)
    assert r.status_code < 500, (path, r.status_code, r.text[:300])


def test_price_file_zip_is_a_zip(client):
    r = client.get("/api/addon/113.zip")
    assert r.status_code == 200 and r.content[:2] == b"PK", r.text[:200]
    assert "attachment" in r.headers.get("content-disposition", "")


def test_v1_app_gets_its_notice_and_v2_does_not(client):
    v1 = client.get("/api/addon/113.lua", headers={"User-Agent": "ForeverTicker/0.1.0-alpha.65"}).text
    v2 = client.get("/api/addon/113.lua", headers={"User-Agent": "ForeverTicker-Floor/2.3.0"}).text
    assert "FOREVERTICKER_V1_NOTICE" in v1 and "FOREVERTICKER_V1_NOTICE" not in v2


def test_headers_on_every_page(client):
    r = client.get("/")
    csp = r.headers.get("content-security-policy", "")
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert "set-cookie" not in r.headers
