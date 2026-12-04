from fastapi.testclient import TestClient

from app.api.main import app
from app.api.security import get_current_user
from app.db import get_session


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows


class _Session:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, *args, **kwargs):
        return _Result(self.rows)


def teardown_function(_):
    app.dependency_overrides.clear()


def test_preflight_from_the_web_dev_server_is_allowed():
    response = TestClient(app).options("/v1/chat", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "x-api-key,content-type"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_unknown_origin_gets_no_cors_header():
    response = TestClient(app).get("/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in response.headers


def test_list_repos_returns_the_callers_repositories():
    rows = [{"id": 1, "remote_url": "https://github.com/a/b", "default_branch": "main",
             "created_at": "2026-01-01T00:00:00Z"}]
    app.dependency_overrides[get_session] = lambda: _Session(rows)
    app.dependency_overrides[get_current_user] = lambda: {"id": 1, "email": "t@example.com"}
    response = TestClient(app).get("/v1/repos")
    assert response.status_code == 200 and response.json()[0]["id"] == 1