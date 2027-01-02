import pytest
from fake_claude import pays, plans, reads

from receipts.inbox import handle_email
from receipts.models import Refund
from receipts.tasks import run_task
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


def test_unknown_task_is_not_found(client):
    response = client.get("/api/tasks/9999")

    assert response.status_code == 404
    assert response.json() == {"detail": "There is no task 9999"}


@pytest.mark.parametrize("number", ["99999999999999999999", "0", "abc"])
def test_nonsense_task_numbers_are_rejected(client, number):
    assert client.get(f"/api/tasks/{number}").status_code == 422
