"""The API has no login, so other websites must not be able to use it through the browser."""

import re

import pytest
from fastapi.testclient import TestClient

from receipts.app import create_app
from receipts.config import Settings
from receipts.tasks import record_task


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:5173", "[::1]:8000"])
def test_answers_requests_addressed_to_this_computer(database, host):
    with TestClient(create_app(database), base_url=f"http://{host}") as client:
        assert client.get("/api/health").status_code == 200


@pytest.mark.parametrize("host", ["evil.example", "localhost.evil.example"])
def test_refuses_requests_addressed_to_another_name(host):
    """A web page can point its own domain at 127.0.0.1, but cannot change the name it sends."""
    with TestClient(create_app(Settings()), base_url=f"http://{host}") as client:
        assert client.get("/api/health").status_code == 400


@pytest.fixture
def waiting(client, verifier_engine) -> int:
    return record_task(verifier_engine, "A question about a delivery", status="waiting")


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
        {"Sec-Fetch-Site": "same-site", "Origin": "http://localhost:3000"},  # also on this computer
        {"Sec-Fetch-Site": "cross-site", "Origin": "http://localhost"},
        # Older browsers do not send the first one.
        {"Origin": "https://evil.example"},
        {"Origin": "http://localhost:3000"},
        {"Origin": "https://evil.example/?://localhost"},
        {"Origin": "null"},  # a page that hides where it comes from
    ],
)
def test_another_website_cannot_change_anything(client, waiting, headers):
    for action in ["approve", "decline", "undo"]:
        response = client.post(f"/api/tasks/{waiting}/{action}", headers=headers)

        assert response.status_code == 403
        assert response.json() == {"detail": "Other websites cannot change anything here"}
    assert client.get(f"/api/tasks/{waiting}").json()["status"] == "waiting"


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "same-origin", "Origin": "http://localhost"},  # a page of our own
        {"Sec-Fetch-Site": "none"},  # typed in by the person at the keyboard
        {"Origin": "http://localhost"},
        {},  # not a browser
    ],
)
def test_our_own_pages_and_other_programs_can(client, waiting, headers):
    response = client.post(f"/api/tasks/{waiting}/decline", headers=headers)

    assert (response.status_code, response.json()["status"]) == (200, "declined")


def test_this_covers_every_endpoint_that_changes_something(client):
    """Whoever adds one does not have to think of it."""
    found = 0
    for path, methods in client.get("/openapi.json").json()["paths"].items():
        for method in methods.keys() - {"get"}:
            address = re.sub(r"{.*?}", "1", path)
            response = client.request(method, address, headers={"Sec-Fetch-Site": "cross-site"})
            assert response.status_code == 403, f"{method} {path}"
            found += 1
    assert found >= 3


def test_another_website_gets_no_permission_to_read(client):
    """Without it, a browser keeps the answer to itself."""
    from_elsewhere = {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"}

    for response in [
        client.get("/api/tasks/1", headers=from_elsewhere),
        client.options(
            "/api/tasks/1/approve",
            headers={**from_elsewhere, "Access-Control-Request-Method": "POST"},
        ),
    ]:
        assert not [name for name in response.headers if name.startswith("access-control-")]


@pytest.mark.parametrize("path", ["/docs", "/api/tasks/1", "/api/tasks/99"])
def test_another_website_cannot_show_our_pages_in_a_frame(client, path):
    assert client.get(path).headers["Content-Security-Policy"] == "frame-ancestors 'none'"


def test_the_docs_run_only_the_version_that_we_chose(client):
    """Its address has an exact version, and the browser compares the file with a hash."""
    page = client.get("/docs").text

    outside = re.findall(r"<(?:script|link)[^>]*https://[^>]*>", page)
    assert len(outside) == 2
    for tag in outside:
        assert re.search(r"@\d+\.\d+\.\d+/", tag)
        assert re.search(r'integrity="sha256-[\w+/]{43}="', tag)
        assert 'crossorigin="anonymous"' in tag  # or the browser cannot compare it
    assert client.get("/redoc").status_code == 404  # FastAPI's other page, which has no such check
