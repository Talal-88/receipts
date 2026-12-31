import pytest
from fastapi.testclient import TestClient

from receipts import __version__
from receipts.app import create_app
from receipts.config import Settings


def test_health_is_ok_when_the_database_answers(database):
    with TestClient(create_app(database), base_url="http://localhost") as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__, "database": "up"}


def test_health_is_degraded_when_the_database_is_unreachable():
    nothing_listens_here = Settings(db_port=1)

    with TestClient(create_app(nothing_listens_here), base_url="http://localhost") as client:
        response = client.get("/api/health")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "version": __version__, "database": "down"}


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:5173", "[::1]:8000"])
def test_answers_requests_addressed_to_this_computer(database, host):
    with TestClient(create_app(database), base_url=f"http://{host}") as client:
        assert client.get("/api/health").status_code == 200


@pytest.mark.parametrize("host", ["evil.example", "localhost.evil.example"])
def test_refuses_requests_addressed_to_another_name(host):
    """A web page can point its own domain at 127.0.0.1, but cannot change the name it sends."""
    with TestClient(create_app(Settings()), base_url=f"http://{host}") as client:
        assert client.get("/api/health").status_code == 400
