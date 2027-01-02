"""What waits needs a person, and this is what happens when one answers."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fake_claude import plans, reads
from sqlalchemy import text
from sqlalchemy.orm import Session, joinedload

from receipts.approvals import CannotAnswer, approve, decline, waiting_task
from receipts.inbox import handle_email
from receipts.models import Task
from receipts.refunds import planned_rows, request_refund
from receipts.report import describe_task
from receipts.rules import RefundRequest
from receipts.tasks import TaskRunning, only_run, record_task


def asking(order_id: int, sender: str, amount_baisa: int | None = None) -> RefundRequest:
    return RefundRequest(
        order_id=order_id,
        customer_email=f"{sender}@example.com",
        reason="Broken",
        asked_at=datetime.now(UTC),
        amount_baisa=amount_baisa,
    )


@pytest.fixture
def ask(shop, verifier_engine, app_engine):
    return lambda *request: request_refund(verifier_engine, app_engine, asking(*request))


@pytest.fixture
def waiting(ask) -> int:
    """Lina wants her headphones refunded: 24.500 OMR, which is over the limit."""
    return ask(1039, "lina")


@pytest.fixture
def waiting_email(shop, verifier_engine, app_engine, claude, fake) -> int:
    """The same by email, four days ago. From here on, Claude is not asked any more."""
    fake.script = [reads(order_numbers=[1039]), plans((1039, 24_500))]
    return handle_email(verifier_engine, app_engine, claude, 3)


@pytest.fixture
def load(shop):
    def read(task_id: int) -> Task:
        with Session(shop) as session:
            load = [joinedload(Task.receipt), joinedload(Task.steps)]
            return session.get_one(Task, task_id, options=load)

    return read


@pytest.fixture
def say_yes(verifier_engine, app_engine, load):
    def run(task_id: int) -> Task:
        approve(verifier_engine, app_engine, task_id)
        return load(task_id)

    return run


@pytest.fixture
def meanwhile(shop):
    """Something happens to the shop that no task did."""

    def run(statement: str) -> None:
        with shop.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            connection.execute(text(statement))

    return run


def test_approving_carries_out_the_plan_and_earns_a_receipt(shop, say_yes, waiting, refunds):
    task = say_yes(waiting)

    assert task.status == "done"
    assert all(check["passed"] for check in task.receipt.checks)
    assert refunds() == [(1039, 24_500, "Broken")]
    assert datetime.now(UTC) - task.decided_at < timedelta(minutes=1)
    with Session(shop) as session:
        printed = describe_task(session, session.get_one(Task, waiting))
    assert "\nDone\n  Approved by a person on 2" in printed


def test_what_an_email_asked_for_is_carried_out_without_an_agent(say_yes, waiting_email, refunds):
    task = say_yes(waiting_email)

    assert (task.status, refunds()) == ("done", [(1039, 24_500, "Arrived broken")])
    assert [step.agent for step in task.steps] == ["triage", "planner"]


def test_declining_ends_the_task_and_changes_nothing(
    shop, verifier_engine, client, waiting, load, refunds
):
    decline(verifier_engine, waiting)

    task = load(waiting)
    assert (task.status, task.receipt, refunds()) == ("declined", None, [])
    with Session(shop) as session:
        printed = describe_task(session, session.get_one(Task, waiting))
    assert "\nDeclined\n  Declined by a person on 2" in printed
    shown = client.get(f"/api/tasks/{waiting}").json()
    assert shown["status"] == "declined"
    assert datetime.fromisoformat(shown["decided_at"]) == task.decided_at


def test_asking_again_does_not_get_around_a_no(verifier_engine, ask, waiting, load, refunds):
    """This time it is so little that it would have been paid at once."""
    decline(verifier_engine, waiting)

    again = load(ask(1039, "lina", 5_000))
    another_order = load(ask(1033, "lina", 5_000))

    assert (again.status, again.notes) == (
        "waiting",
        ["A person declined or took back a refund on order 1039 before"],
    )
    assert another_order.status == "done"
    assert refunds() == [(1033, 5_000, "Broken")]


def test_a_yes_does_not_lift_the_other_rules(say_yes, ask, waiting, refunds):
    """Part of the money went back while the rest was waiting, so the plan is too much now."""
    ask(1039, "lina", 5_000)

    task = say_yes(waiting)

    assert (task.status, task.receipt) == ("failed", None)
    assert task.notes[-1] == (
        "The work stopped early: Only 19.500 OMR is left to refund on order 1039"
    )
    assert refunds() == [(1039, 5_000, "Broken")]


@pytest.mark.parametrize(("age", "outcome"), [("30 days", "done"), ("30 days 1 second", "failed")])
def test_what_counts_is_when_the_customer_asked(say_yes, waiting_email, meanwhile, age, outcome):
    """The email is four days old, so this order is 34 days old by now."""
    meanwhile(
        f"UPDATE orders SET placed_at = emails.received_at - interval '{age}' "
        "FROM emails WHERE emails.id = 3 AND orders.id = 1039"
    )

    task = say_yes(waiting_email)

    assert task.status == outcome
    if outcome == "failed":
        assert task.notes[-1].endswith("Order 1039 was placed more than 30 days ago")


def test_an_order_of_someone_else_stays_out_of_reach(verifier_engine, say_yes, refunds):
    """No such plan should ever be waiting. If one is, a yes does not help it."""
    plan = planned_rows([asking(1039, "lina", 24_500)])
    yusufs_email = 7
    task_id = record_task(verifier_engine, "Test", plan, "waiting", email_id=yusufs_email)

    task = say_yes(task_id)

    assert task.status == "failed"
    assert task.notes[-1] == "The work stopped early: This customer has no order 1039"
    assert refunds() == []


@pytest.mark.parametrize(("cancelled", "outcome", "made"), [(None, "done", 3), (1034, "failed", 0)])
def test_a_plan_is_carried_out_as_a_whole_or_not_at_all(
    verifier_engine, say_yes, meanwhile, refunds, cancelled, outcome, made
):
    amounts = {1042: 14_900, 1040: 8_400, 1034: 12_750}
    plan = planned_rows([asking(order, "mariam", amount) for order, amount in amounts.items()])
    task_id = record_task(verifier_engine, "Three at once", plan, "waiting")
    if cancelled:
        meanwhile(f"UPDATE orders SET status = 'cancelled' WHERE id = {cancelled}")

    assert say_yes(task_id).status == outcome
    assert len(refunds()) == made


def test_without_a_plan_there_is_nothing_to_approve(verifier_engine, say_yes, load):
    task_id = record_task(verifier_engine, "Handle email 8", status="waiting")

    with pytest.raises(CannotAnswer, match="Task 2 has no plan, so there is nothing to approve"):
        say_yes(task_id)

    assert load(task_id).status == "waiting"
    decline(verifier_engine, task_id)  # which takes it off the list
    assert load(task_id).status == "declined"


def test_a_task_is_answered_once(verifier_engine, say_yes, waiting, refunds):
    say_yes(waiting)

    for answer in [say_yes, lambda task_id: decline(verifier_engine, task_id)]:
        with pytest.raises(CannotAnswer, match="Task 2 is not waiting for an answer, it is done"):
            answer(waiting)
    assert len(refunds()) == 1


def test_clicking_many_times_pays_once(verifier_engine, app_engine, waiting, refunds):
    def click(_) -> bool:
        try:
            approve(verifier_engine, app_engine, waiting)
        except (CannotAnswer, TaskRunning):
            return False
        return True

    with ThreadPoolExecutor() as pool:
        assert list(pool.map(click, range(8))).count(True) == 1
    assert refunds() == [(1039, 24_500, "Broken")]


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


def test_a_yes_while_another_task_runs_is_not_lost(verifier_engine, say_yes, waiting, load):
    with only_run(verifier_engine), pytest.raises(TaskRunning):
        say_yes(waiting)

    task = load(waiting)
    assert (task.status, task.decided_at) == ("waiting", None)
    assert say_yes(waiting).status == "done"
