from fastapi.testclient import TestClient

from app.api.main import app
from app.api.security import get_current_user
from app.db import get_session

ROW = {"id": 1, "path": "a.py", "symbol": "a.f", "start_line": 1, "end_line": 2,
       "chunk_text": "x = 1", "commit_sha": "abc", "repository_id": 7}


class _Result:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return self

    def first(self):
        return self.row


class _Session:
    def __init__(self, row):
        self.row = row

    def execute(self, *args, **kwargs):
        return _Result(self.row)


def _client(monkeypatch, allowed: bool, row=ROW) -> TestClient:
    app.dependency_overrides[get_session] = lambda: _Session(row)
    app.dependency_overrides[get_current_user] = lambda: {"id": 1, "email": "t@example.com"}
    monkeypatch.setattr("app.api.main.check_access", lambda *a, **k: allowed)
    return TestClient(app)


def teardown_function(_):
    app.dependency_overrides.clear()


def test_member_can_read_chunk(monkeypatch):
    response = _client(monkeypatch, allowed=True).get("/v1/chunks/1")
    assert response.status_code == 200 and response.json()["text"] == "x = 1"


def test_non_member_gets_404(monkeypatch):
    assert _client(monkeypatch, allowed=False).get("/v1/chunks/1").status_code == 404


def test_missing_chunk_gets_404(monkeypatch):
    assert _client(monkeypatch, allowed=True, row=None).get("/v1/chunks/999").status_code == 404