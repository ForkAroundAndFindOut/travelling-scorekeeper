from fastapi import APIRouter, Request
from fastapi.testclient import TestClient

from backend.platform.app import create_app
from backend.platform.config import Settings


def test_fixture_boot_and_fixture_label():
    with TestClient(create_app(Settings())) as client:
        assert client.get("/readyz").json()["database"] == "disabled"
        fixtures = client.get("/fixtures/v1")
        assert fixtures.json()["synthetic"] is True
        assert fixtures.headers["cache-control"] == "no-store"


def test_private_request_fails_closed_and_scopes_authenticated_requests():
    router = APIRouter()

    @router.get("/owner")
    def owner(request: Request):
        return {"id": request.state.principal_id}

    token = "only-a-test-token-for-private-mode"
    settings = Settings(mode="private", owner_id="assigned-owner", token=token, database_url="sqlite://")
    with TestClient(create_app(settings, routers=(router,))) as client:
        assert client.get("/owner", headers={"X-Owner-Id": "forged"}).status_code == 401
        assert client.post("/session", json={"token": "incorrect"}).status_code == 401
        login = client.post("/session", json={"token": token})
        assert login.status_code == 200
        assert "HttpOnly" in login.headers["set-cookie"]
        assert token not in login.headers["set-cookie"]
        assert client.get("/owner", headers={"X-Owner-Id": "forged"}).json() == {"id": "assigned-owner"}
        assert client.get("/fixtures/v1").status_code == 404
        assert client.delete("/session").status_code == 204
        assert client.get("/owner").status_code == 401
        assert client.get("/owner", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_private_instances_keep_separate_sessions_on_the_same_host():
    token = "only-a-test-token-for-private-mode"
    config = dict(mode="private", owner_id="test-owner", token=token, database_url="sqlite://")
    with TestClient(create_app(Settings(**config)), base_url="http://testserver:48273") as v1, TestClient(
        create_app(Settings(**config, session_cookie="scorekeeper_ui_v2_session")),
        base_url="http://testserver:48274",
    ) as v2:
        v1.post("/session", json={"token": token}).raise_for_status()
        v2.cookies.update(v1.cookies)
        assert v2.get("/session").status_code == 401
        v2.post("/session", json={"token": token}).raise_for_status()
        v1.cookies.update(v2.cookies)
        assert v1.get("/session").status_code == v2.get("/session").status_code == 200
        assert v2.delete("/session").status_code == 204
        assert v2.get("/session").status_code == 401
        assert v1.get("/session").status_code == 200
