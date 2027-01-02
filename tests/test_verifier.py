"""The verifier against workers that do the job, and workers that do not."""

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from receipts.models import Order, Product, Refund
from receipts.tasks import use_task
from receipts.verifier import PlannedRow, check_task

PLAN = [
    PlannedRow(
        table="refunds", values={"order_id": 1042, "amount_baisa": 5_000, "reason": "Broken"}
    )
]
PLANNED = "Every planned change was made"
NOTHING_ELSE = "Nothing else was changed"
MATCHES_LOG = "The shop matches the change log"
WITHIN_PAID = "No order got back more than was paid"


def does_the_job(session):
    session.add(Refund(order_id=1042, amount_baisa=5_000, reason="Broken"))


def does_nothing(session):
    pass


def refunds_twice(session):
    does_the_job(session)
    does_the_job(session)


def refunds_too_much(session):
    session.add(Refund(order_id=1042, amount_baisa=5_001, reason="Broken"))


def refunds_another_order(session):
    session.add(Refund(order_id=1040, amount_baisa=5_000, reason="Broken"))


def refunds_another_order_too(session):
    does_the_job(session)
    refunds_another_order(session)


def takes_something_from_the_shelf(session):
    does_the_job(session)
    session.get_one(Product, 1).stock -= 1


def cancels_an_order_on_the_side(session):
    does_the_job(session)
    session.get_one(Order, 1044).status = "cancelled"


@pytest.fixture
def checks_after(shop, app_engine, task_id):
    """Let a worker loose with the API's login, then check the task. Returns what failed."""

    def run(worker, afterwards: str | None = None) -> dict[str, str]:
        with Session(app_engine) as session, session.begin():
            use_task(session, task_id)
            worker(session)
        if afterwards:
            with shop.begin() as connection:  # as the owner, without the change log noticing
                connection.execute(text("SET LOCAL session_replication_role = replica"))
                connection.execute(text(afterwards))
        with Session(app_engine) as session:
            checks = check_task(session, task_id, PLAN)
        assert [check.name for check in checks] == [PLANNED, NOTHING_ELSE, MATCHES_LOG, WITHIN_PAID]
        return {check.name: check.detail for check in checks if not check.passed}

    return run


def test_a_worker_that_does_the_job_passes(checks_after):
    assert checks_after(does_the_job) == {}


@pytest.mark.parametrize(
    ("worker", "failed"),
    [
        (does_nothing, {PLANNED}),
        (refunds_twice, {NOTHING_ELSE}),
        (refunds_too_much, {PLANNED, NOTHING_ELSE}),
        (refunds_another_order, {PLANNED, NOTHING_ELSE}),
        (refunds_another_order_too, {NOTHING_ELSE}),
        (takes_something_from_the_shelf, {NOTHING_ELSE}),
        (cancels_an_order_on_the_side, {NOTHING_ELSE}),
    ],
)
def test_a_worker_that_does_something_else_is_caught(checks_after, worker, failed):
    assert set(checks_after(worker)) == failed


def test_problems_say_what_is_wrong(checks_after):
    assert checks_after(refunds_another_order) == {
        PLANNED: "no new row in refunds with amount_baisa 5000, order_id 1042, reason Broken",
        NOTHING_ELSE: "insert in refunds, row 3",
    }


@pytest.mark.parametrize(
    ("behind_the_log", "failed"),
    [
        ("UPDATE refunds SET amount_baisa = 1 WHERE order_id = 1042", {MATCHES_LOG}),
        ("DELETE FROM refunds WHERE order_id = 1042", {MATCHES_LOG}),
        ("UPDATE payments SET amount_baisa = 4000 WHERE order_id = 1042", {WITHIN_PAID}),
    ],
)
def test_changes_the_log_did_not_see_are_caught_in_the_tables(checks_after, behind_the_log, failed):
    assert set(checks_after(does_the_job, afterwards=behind_the_log)) == failed


def test_an_earlier_refund_that_was_cancelled_does_not_count(checks_after):
    earlier = (
        "WITH refund AS (INSERT INTO refunds (order_id, amount_baisa, reason) "
        "VALUES (1042, 14900, 'Mistake') RETURNING id) "
        "INSERT INTO refund_cancellations (refund_id) SELECT id FROM refund"
    )

    assert checks_after(does_the_job, afterwards=earlier) == {}


def test_work_that_was_rolled_back_does_not_count(shop, app_engine, task_id):
    with Session(app_engine) as session:
        use_task(session, task_id)
        does_the_job(session)
        session.flush()
        session.rollback()

        planned, *_ = check_task(session, task_id, PLAN)

    assert not planned.passed


def test_a_task_that_planned_nothing_cannot_pass(app_engine, task_id):
    with Session(app_engine) as session:
        planned, *_ = check_task(session, task_id, [])

    assert (planned.passed, planned.detail) == (False, "nothing was planned")
