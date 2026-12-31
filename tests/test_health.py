from fastapi.testclient import TestClient

from receipts import __version__
from receipts.app import create_app


def test_health_reports_ok_and_the_version():
    client = TestClient(create_app())

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}
