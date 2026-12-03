from fastapi.testclient import TestClient

from app.api.main import app
from app.api.security import get_current_user
from app.db import get_session


class _Result:
    def mappings(self):
        return self

    def first(self):
        return None


class _FakeSession:
    def execute(self, *args, **kwargs):
        return _Result()

    def commit(self):
        pass


def _fake_session():
    yield _FakeSession()


client = TestClient(app)


def setup_function(_):
    app.dependency_overrides[get_session] = _fake_session


def teardown_function(_):
    app.dependency_overrides.clear()


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_missing_api_key_is_rejected():
    assert client.get("/v1/jobs/1").status_code == 401


def test_unknown_api_key_is_rejected():
    response = client.get("/v1/jobs/1", headers={"X-API-Key": "whatever"})
    assert response.status_code == 401


def test_non_https_repo_url_is_rejected():
    app.dependency_overrides[get_current_user] = lambda: {"id": 1, "email": "t@example.com"}
    response = client.post("/v1/repos", json={"remote_url": "http://example.com/x"})
    assert response.status_code == 422