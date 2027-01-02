from datetime import UTC, datetime

import pytest
from fake_claude import pays, plans, reads
from sqlalchemy import text

from receipts.inbox import handle_email
from receipts.models import Refund
from receipts.refunds import request_refund
from receipts.rules import RefundRequest
from receipts.tasks import only_run, run_task
from receipts.verifier import PlannedRow

ROW = {"order_id": 1042, "amount_baisa": 14_900, "reason": "Arrived broken"}


@pytest.fixture
def show_after(client, verifier_engine, app_engine):
    """Run a task that should refund order 1042, and ask the API about it."""

    def run(work) -> dict:
        plan = [PlannedRow(table="refunds", values=ROW)]
        task_id = run_task(verifier_engine, app_engine, "Refund order 1042", plan, work)
        return client.get(f"/api/tasks/{task_id}").json()

    return run


def test_shows_a_finished_task_with_its_receipt(show_after):
    task = show_after(lambda session: session.add(Refund(**ROW)))

    assert (task["summary"], task["status"], task["notes"]) == ("Refund order 1042", "done", [])
    assert task["plan"] == [{"table": "refunds", "values": ROW}]
    assert task["receipt"]["issued_at"]
    assert {check["passed"] for check in task["receipt"]["checks"]} == {True}
    [change] = task["changes"]
    assert (change["table"], change["operation"]) == ("refunds", "insert")
    assert change["after"]["amount_baisa"] == 14_900


def test_shows_why_a_task_failed_and_that_it_has_no_receipt(show_after):
    task = show_after(lambda session: "All done!")

    assert (task["status"], task["receipt"], task["changes"]) == ("failed", None, [])
    assert task["notes"][0].startswith("Every planned change was made: no new row in refunds")


def test_shows_the_email_and_what_each_agent_did(client, verifier_engine, app_engine, claude, fake):
    fake.script = [reads(order_numbers=[1036]), plans((1036, 7_300)), *pays(1036, 7_300)]
    task_id = handle_email(verifier_engine, app_engine, claude, 1)

    task = client.get(f"/api/tasks/{task_id}").json()

    assert (task["summary"], task["status"]) == ("Handle email 1", "done")
    assert task["email"]["received_at"]
    assert (task["email"]["id"], task["email"]["sender"]) == (1, "noura@example.com")
    assert task["email"]["subject"] == "Cracked clock"
    assert task["email"]["body"].startswith("Hello, the wall clock from order 1036 arrived")
    triage, planner, worker = task["agents"]
    assert triage["output"]["order_numbers"] == [1036]
    assert planner == {
        "agent": "planner",
        "output": {"refunds": [{"order_id": 1036, "amount_baisa": 7_300}]},
        "input_tokens": 100,
        "output_tokens": 20,
    }
    assert worker["output"]["calls"][0]["answer"] == "Refunded 7300 baisa on order 1036"


def test_loading_the_sample_shop_has_no_receipt(client):
    task = client.get("/api/tasks/1").json()

    assert (task["summary"], task["status"]) == ("Add the made-up shop", "done")
    assert (task["plan"], task["receipt"]) == ([], None)
    assert (task["email"], task["agents"]) == (None, [])


@pytest.fixture
def waiting(client, verifier_engine, app_engine) -> int:
    """Lina wants her headphones refunded: 24.500 OMR, which is over the limit."""
    request = RefundRequest(
        order_id=1039,
        customer_email="lina@example.com",
        reason="Stopped working",
        asked_at=datetime.now(UTC),
    )
    return request_refund(verifier_engine, app_engine, request)


def test_approving_a_task(client, waiting, refunds):
    response = client.post(f"/api/tasks/{waiting}/approve")

    task = response.json()
    assert (response.status_code, task["id"], task["status"]) == (200, waiting, "done")
    assert task["decided_at"]
    assert task["receipt"]["issued_at"]
    assert task == client.get(f"/api/tasks/{waiting}").json()
    assert refunds() == [(1039, 24_500, "Stopped working")]


def test_an_approved_task_can_still_fail(client, waiting, refunds, shop):
    """The request itself worked. What became of the task is in its status."""
    with shop.begin() as connection:
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(text("UPDATE orders SET status = 'cancelled' WHERE id = 1039"))

    response = client.post(f"/api/tasks/{waiting}/approve")

    task = response.json()
    assert (response.status_code, task["status"], task["receipt"]) == (200, "failed", None)
    assert task["notes"][-1] == ("The work stopped early: Order 1039 is cancelled, not delivered")
    assert refunds() == []


def test_declining_a_task(client, waiting, refunds):
    response = client.post(f"/api/tasks/{waiting}/decline")

    assert (response.status_code, response.json()["status"]) == (200, "declined")
    assert refunds() == []


def test_undoing_a_task_returns_the_undo(client, waiting):
    client.post(f"/api/tasks/{waiting}/approve")

    response = client.post(f"/api/tasks/{waiting}/undo")

    undo = response.json()
    assert (response.status_code, undo["status"]) == (201, "done")
    assert undo["summary"] == f"Undo task {waiting}"
    assert undo["plan"] == [{"table": "refund_cancellations", "values": {"refund_id": 3}}]
    assert client.get(f"/api/tasks/{waiting}").json()["undone_by"] == undo["id"]
    assert client.get("/api/orders/1039").json()["refunded_baisa"] == 0


def test_what_is_not_possible_says_why(client, waiting, verifier_engine, refunds):
    def reason(request: str) -> str:
        response = client.post(f"/api/tasks/{request}")
        assert response.status_code == 409
        return response.json()["detail"]

    assert reason("1/approve") == "Task 1 is not waiting for an answer, it is done"
    assert reason("1/decline") == "Task 1 is not waiting for an answer, it is done"
    assert reason(f"{waiting}/undo") == "Task 2 changed nothing, so there is nothing to undo"
    with only_run(verifier_engine):
        assert reason(f"{waiting}/approve") == "Another task is still running"
    assert refunds() == []


@pytest.mark.parametrize(
    ("method", "action"),
    [("GET", ""), ("POST", "/approve"), ("POST", "/decline"), ("POST", "/undo")],
)
def test_unknown_task_is_not_found(client, method, action):
    response = client.request(method, f"/api/tasks/9999{action}")

    assert response.status_code == 404
    assert response.json() == {"detail": "There is no task 9999"}


@pytest.mark.parametrize("number", ["99999999999999999999", "0", "abc"])
def test_nonsense_task_numbers_are_rejected(client, number):
    assert client.get(f"/api/tasks/{number}").status_code == 422
    assert client.post(f"/api/tasks/{number}/approve").status_code == 422


def test_reading_an_address_that_changes_something_does_nothing(client, waiting):
    """Any website can make a browser open an address."""
    assert client.get(f"/api/tasks/{waiting}/approve").status_code == 405
    assert client.get(f"/api/tasks/{waiting}").json()["status"] == "waiting"
