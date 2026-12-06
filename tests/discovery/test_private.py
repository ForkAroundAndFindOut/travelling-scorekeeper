from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from fixture_api import fixture_app

ALICE = {"x-fixture-owner": "alice"}
BOB = {"x-fixture-owner": "bob"}
HOME = {
    "name": "Home", "source": "geocoded",
    "point": {"latitude": 35.79, "longitude": -78.65}, "timeZone": "America/New_York",
}


def test_named_origin_reopen_shared_database_and_owner_isolation(tmp_path):
    path = tmp_path / "saved.sqlite"
    client = TestClient(fixture_app(path))
    saved = client.post("/api/origins", headers=ALICE, json=HOME)
    assert saved.status_code == 200
    assert saved.json()["retentionRef"] == "synthetic-w3-origin-1"
    assert client.post("/api/origins", headers=ALICE, json=HOME).json()["id"] == saved.json()["id"]

    assert client.post("/api/origins", headers=ALICE, json=HOME | {"source": "manual"}).status_code == 409
    assert client.post("/api/origins", headers=ALICE, json=HOME | {"timeZone": "UTC"}).status_code == 422
    new_session = TestClient(fixture_app(path))
    assert new_session.get("/api/origins", headers=ALICE).json() == [saved.json()]
    assert new_session.get("/api/origins", headers=BOB).json() == []
    endpoint = "/api/origins/" + saved.json()["id"]
    assert new_session.delete(endpoint, headers=BOB).status_code == 404
    assert new_session.delete(endpoint, headers=ALICE).status_code == 204


def test_bookmarks_concurrent_retries_and_distinct_targets(tmp_path):
    client = TestClient(fixture_app(tmp_path / "saved.sqlite"))
    bookmark = {"venueId": "fixture-court", "eventId": "fixture-a", "notes": "Bring the radio."}

    def save(_):
        return client.post("/api/pins", headers=ALICE, json=bookmark).json()

    with ThreadPoolExecutor(max_workers=4) as pool:
        copies = list(pool.map(save, range(8)))
    assert len({pin["id"] for pin in copies}) == 1
    assert copies[0]["notes"] == "Bring the radio."
    venue_pin = client.post("/api/pins", headers=ALICE, json={"venueId": "fixture-court"}).json()
    assert venue_pin["eventId"] is None
    assert len(client.get("/api/pins", headers=ALICE).json()) == 2
    assert client.get("/api/pins", headers=BOB).json() == []
    path = "/api/pins/" + venue_pin["id"]
    assert client.delete(path, headers=BOB).status_code == 404
    assert client.delete(path, headers=ALICE).status_code == 204
    assert client.get("/api/pins", headers=ALICE).json() == [copies[0]]
    assert client.post("/api/pins", headers=ALICE, json=bookmark | {"venueId": "fixture-field"}).status_code == 422


def test_auth_and_offline_fallback(tmp_path):
    client = TestClient(fixture_app(tmp_path / "saved.sqlite", lookup=False))
    assert client.get("/api/pins").status_code == 401
    search = client.get("/api/origins/search", params={"q": "Home"}, headers=ALICE)
    assert search.json()["status"] == "unavailable"
    assert search.headers["Cache-Control"] == "no-store"
    assert client.post("/api/origins", headers=ALICE, json=HOME).status_code == 422
    assert client.post("/api/origins", headers=ALICE, json=HOME | {"source": "manual"}).status_code == 200


def test_lookup_and_point_zone_resolution(tmp_path):
    client = TestClient(fixture_app(tmp_path / "saved.sqlite"))
    candidates = client.get("/api/origins/search", params={"q": "Fixture Street"}, headers=ALICE).json()
    assert candidates["candidates"][0]["label"] == "12 Fixture Street"
    assert candidates["canSave"]
    assert client.post("/api/origins/resolve-zone", headers=ALICE, json=HOME["point"]).json() == ["America/New_York"]
