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
