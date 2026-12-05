"""Real HTTP requests through the FastAPI app (middleware, routing, response classes).

The function-level tests in test_core.py can't catch framework-level breakage, like the
FastAPI 0.165.1 upgrade that made every request fail. These run only where FastAPI is installed
(CI and the server), and are skipped under the local stub.
"""
import gzip

import pytest

import conftest
from conftest import HOUSE

pytestmark = pytest.mark.skipif(not conftest.REAL_FASTAPI, reason="needs real FastAPI + httpx")


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    import api
    with TestClient(api.app) as c:
        yield c


@pytest.mark.parametrize("path", [
    "/",
    "/transparency",
    "/static/app.js",
    "/api/search?q=linen",
    "/api/items?q=peacebloom",
    f"/api/crafts/{HOUSE}",
    f"/api/enchants/{HOUSE}",
    f"/api/ticker/{HOUSE}/4",
    "/api/addon/info",
    "/api/disenchant/table",
    "/api/stats",
    "/api/trending",
    "/api/health",
])
def test_pages_return_200(client, path):
    r = client.get(path)
    assert r.status_code == 200, (path, r.status_code, r.text[:300])


def test_security_headers(client):
    r = client.get("/")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_addon_feed_etag_and_gzip(client):
    r = client.get(f"/api/addon/{HOUSE}.lua", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.text.startswith("-- ForeverTicker market data")  # httpx decompresses transparently
    r2 = client.get(f"/api/addon/{HOUSE}.lua", headers={"If-None-Match": r.headers["etag"]})
    assert r2.status_code == 304


def test_crowd_upload_roundtrip(client):
    r = client.post("/api/crowd/upload", json={
        "house_id": HOUSE, "scans": [[1, 95, 100, 10]],
        "trades": [[conftest.NOW - 5, "sell", 1, 2, 100, 200, 10, 190]],
    })
    assert r.status_code == 200, r.text
    assert r.json()["trades_accepted"] == 1


def test_oversized_post_rejected(client):
    r = client.post("/api/crowd/upload", content=b"x" * (3 * 1024 * 1024),
                    headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_exe_download_redirects(client):
    r = client.get("/api/addon/download/ForeverTicker.exe", follow_redirects=False)
    assert r.status_code == 302 and "github.com" in r.headers["location"]
