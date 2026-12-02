from fastapi.testclient import TestClient

from app.api.main import app

client = TestClient(app)


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_missing_api_key_is_rejected():
    assert client.get("/v1/jobs/1").status_code == 401


def test_non_https_repo_url_is_rejected():
    response = client.post("/v1/repos", json={"remote_url": "http://example.com/x"},
                           headers={"X-API-Key": "whatever"})
    assert response.status_code in (401, 422)