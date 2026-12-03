from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.api.ratelimit import SlidingWindowLimiter, rate_limited
from app.api.security import get_current_user


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_blocks_after_limit_and_recovers_when_window_passes():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(limit=2, window_seconds=10, clock=clock)
    assert limiter.check("u")[0] and limiter.check("u")[0]
    allowed, retry = limiter.check("u")
    assert not allowed and 0 < retry <= 10
    clock.t = 10.0
    assert limiter.check("u")[0]


def test_users_are_limited_independently():
    limiter = SlidingWindowLimiter(limit=1, window_seconds=60, clock=FakeClock())
    assert limiter.check("a")[0]
    assert not limiter.check("a")[0]
    assert limiter.check("b")[0]


def test_dependency_returns_429_with_retry_after_header():
    app = FastAPI()

    @app.get("/x")
    def x(user: dict = Depends(rate_limited(SlidingWindowLimiter(1, 60)))):
        return {"ok": True}

    app.dependency_overrides[get_current_user] = lambda: {"id": 1, "email": "t@example.com"}
    client = TestClient(app)
    assert client.get("/x").status_code == 200
    response = client.get("/x")
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) >= 1