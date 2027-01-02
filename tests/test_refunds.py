"""Refunds against the sample shop, with the logins the app uses."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, joinedload

from receipts import refunds
from receipts.models import Refund, RefundCancellation, Task
from receipts.refunds import RefundNotAllowed, issue_refund, order_facts, request_refund
from receipts.rules import RefundRequest, Verdict
from receipts.tasks import run_task, use_task


def asking(order_id: int, email: str = "mariam@example.com", **more) -> RefundRequest:
    return RefundRequest(
        order_id=order_id,
        customer_email=email,
        reason="Arrived broken",
        asked_at=datetime.now(UTC),
        **more,
    )


@pytest.fixture
def make_refund(shop, app_engine, task_id):
    def make(request: RefundRequest) -> int:
        with Session(app_engine) as session, session.begin():
            use_task(session, task_id)
            return issue_refund(session, request).amount_baisa

    return make


def facts(engine, order_id: int):
    with Session(engine) as session:
        return order_facts(session, order_id)


def refunds_made(engine) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(Refund))


def test_facts_come_from_the_database(shop):
    order = facts(shop, 1037)

    assert (order.customer_email, order.status) == ("mariam@example.com", "delivered")
    assert (order.paid_baisa, order.refunded_baisa) == (6_100, 2_500)
    assert facts(shop, 9999) is None


def test_refunds_on_the_customers_other_orders_count_for_30_days(shop, in_task):
    assert facts(shop, 1042).customer_refunded_baisa == 2_500  # the refund on order 1037
    assert facts(shop, 1038).customer_refunded_baisa == 0  # someone else's order

    with in_task() as session:
        session.execute(text("UPDATE refunds SET created_at = now() - interval '31 days'"))

    assert facts(shop, 1042).customer_refunded_baisa == 0


def test_a_cancelled_refund_does_not_count_but_is_remembered(shop, make_refund, in_task):
    make_refund(asking(1042))
    with in_task() as session:
        session.add(RefundCancellation(refund_id=3))

    order = facts(shop, 1042)
    another = facts(shop, 1037)  # the same customer's, with a refund that still stands

    assert (order.refunded_baisa, order.customer_refunded_baisa) == (0, 2_500)
    assert (order.turned_down, another.turned_down) == (True, False)


def test_a_refund_is_written_with_its_amount_and_reason(shop, make_refund):
    assert make_refund(asking(1042)) == 14_900

    with Session(shop) as session:
        refund = session.scalars(select(Refund).where(Refund.order_id == 1042)).one()
        assert (refund.amount_baisa, refund.reason) == (14_900, "Arrived broken")


@pytest.mark.parametrize(
    ("request_", "verdict"),
    [
        (asking(1044), Verdict.REFUSE),  # not delivered yet
        (asking(1031), Verdict.REFUSE),  # too long ago
        (asking(1042, "lina@example.com"), Verdict.REFUSE),  # not her order
        (asking(1039, "lina@example.com"), Verdict.ASK),  # 24.500 OMR
        (asking(1037), Verdict.ASK),  # has a refund already
    ],
)
def test_nothing_is_written_when_the_rules_say_no_or_ask(shop, make_refund, request_, verdict):
    before = refunds_made(shop)

    with pytest.raises(RefundNotAllowed) as caught:
        make_refund(request_)

    assert caught.value.decision.verdict is verdict
    assert refunds_made(shop) == before


def test_two_requests_at_the_same_moment_are_judged_one_after_the_other(
    shop, app_engine, task_id, make_refund, wait_until_blocked
):
    """Each is fine alone. Together they pass 20 OMR, so the second must see the first."""
    with ThreadPoolExecutor() as pool:
        with Session(app_engine) as first, first.begin():
            use_task(first, task_id)
            issue_refund(first, asking(1042))
            second = pool.submit(make_refund, asking(1040))
            wait_until_blocked()

        with pytest.raises(RefundNotAllowed, match=r"would come to 25\.800 OMR"):
            second.result(timeout=10)


@pytest.fixture
def handle(shop, verifier_engine, app_engine):
    """Take a request all the way through, and return its task."""

    def run(request: RefundRequest) -> Task:
        task_id = request_refund(verifier_engine, app_engine, request)
        with Session(shop) as session:
            return session.get_one(Task, task_id, options=[joinedload(Task.receipt)])

    return run


def test_an_allowed_refund_is_made_and_gets_a_receipt(shop, handle):
    task = handle(asking(1042, amount_baisa=5_000))

    assert (task.status, task.notes) == ("done", [])
    assert task.receipt is not None
    assert task.plan == [
        {
            "table": "refunds",
            "values": {"order_id": 1042, "amount_baisa": 5_000, "reason": "Arrived broken"},
        }
    ]
    assert facts(shop, 1042).refunded_baisa == 5_000


def test_a_refused_request_is_kept_with_its_reason(shop, handle):
    before = refunds_made(shop)

    task = handle(asking(1042, "lina@example.com"))

    assert (task.status, task.plan, task.receipt) == ("refused", [], None)
    assert task.notes == ["This customer has no order 1042"]
    assert refunds_made(shop) == before


def test_a_request_that_needs_approval_waits_with_its_plan(shop, handle):
    before = refunds_made(shop)

    task = handle(asking(1039, "lina@example.com"))

    assert (task.status, task.receipt) == ("waiting", None)
    assert task.plan[0]["values"]["amount_baisa"] == 24_500
    assert "over the limit of 20.000 OMR" in task.notes[0]
    assert refunds_made(shop) == before


def test_refund_my_last_five_orders_gives_back_one(shop, handle):
    before = refunds_made(shop)

    outcomes = [handle(asking(order)).status for order in [1044, 1042, 1040, 1037, 1034]]

    assert outcomes == ["refused", "done", "waiting", "waiting", "waiting"]
    assert refunds_made(shop) == before + 1


def test_a_refund_is_not_made_if_the_shop_changed_since_the_decision(shop, handle, monkeypatch):
    before = refunds_made(shop)

    def cancel_the_order_first(*args):
        with shop.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            connection.execute(text("UPDATE orders SET status = 'cancelled' WHERE id = 1042"))
        return run_task(*args)

    monkeypatch.setattr(refunds, "run_task", cancel_the_order_first)

    task = handle(asking(1042))

    assert (task.status, task.receipt) == ("failed", None)
    assert task.notes[-1] == "The work stopped early: Order 1042 is cancelled, not delivered"
    assert refunds_made(shop) == before
