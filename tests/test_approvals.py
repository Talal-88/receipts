"""What waits needs a person, and this is what happens when one answers."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session, joinedload

from receipts.approvals import CannotAnswer, decline, waiting_task
from receipts.models import Task
from receipts.refunds import request_refund
from receipts.report import describe_task
from receipts.rules import RefundRequest


@pytest.fixture
def waiting(shop, verifier_engine, app_engine) -> int:
    """Lina wants her headphones refunded: 24.500 OMR, which is over the limit."""
    request = RefundRequest(order_id=1039, customer_email="lina@example.com", reason="Broken")
    return request_refund(verifier_engine, app_engine, request)


@pytest.fixture
def load(shop):
    def read(task_id: int) -> Task:
        with Session(shop) as session:
            return session.get_one(Task, task_id, options=[joinedload(Task.receipt)])

    return read


def test_declining_ends_the_task_and_changes_nothing(
    shop, verifier_engine, client, waiting, load, refunds
):
    decline(verifier_engine, waiting)

    task = load(waiting)
    assert (task.status, task.receipt, refunds()) == ("declined", None, [])
    assert datetime.now(UTC) - task.decided_at < timedelta(minutes=1)
    with Session(shop) as session:
        printed = describe_task(session, session.get_one(Task, waiting))
    assert "\nDeclined\n  Declined by a person on 2" in printed
    shown = client.get(f"/api/tasks/{waiting}").json()
    assert shown["status"] == "declined"
    assert datetime.fromisoformat(shown["decided_at"]) == task.decided_at


def test_a_task_is_answered_once(verifier_engine, waiting):
    decline(verifier_engine, waiting)

    with pytest.raises(CannotAnswer, match="Task 2 is not waiting for an answer, it is declined"):
        decline(verifier_engine, waiting)


def test_two_answers_at_the_same_moment_cannot_both_count(
    verifier_engine, waiting, wait_until_blocked
):
    with ThreadPoolExecutor() as pool:
        with Session(verifier_engine) as first, first.begin():
            waiting_task(first, waiting).status = "declined"
            second = pool.submit(decline, verifier_engine, waiting)
            wait_until_blocked()

        with pytest.raises(CannotAnswer, match="it is declined"):
            second.result(timeout=10)
