"""Making refunds with the API's login, against the sample shop."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from receipts.models import Refund
from receipts.refunds import RefundNotAllowed, issue_refund, order_facts
from receipts.rules import RefundRequest, Verdict
from receipts.tasks import use_task


def asking(order_id: int, email: str = "mariam@example.com", **more) -> RefundRequest:
    return RefundRequest(order_id=order_id, customer_email=email, reason="Arrived broken", **more)


@pytest.fixture
def make_refund(shop, app_engine, task_id):
    def make(request: RefundRequest) -> int:
        with Session(app_engine) as session, session.begin():
            use_task(session, task_id)
            return issue_refund(session, request).amount_baisa

    return make


def facts(engine, order_id: int):
    with Session(engine) as session:
        return order_facts(session, order_id, datetime.now(UTC))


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


def test_refund_my_last_five_orders_gives_back_only_the_first(make_refund):
    assert make_refund(asking(1042)) == 14_900

    for order_id in [1040, 1037, 1034, 1031]:
        with pytest.raises(RefundNotAllowed):
            make_refund(asking(order_id))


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
