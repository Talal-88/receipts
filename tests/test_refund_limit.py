"""What the database refuses by itself: giving back more than was paid, or cancelling too late."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from receipts.models import Refund, RefundCancellation
from receipts.tasks import use_task


@pytest.fixture
def refund(shop, app_engine, task_id):
    """Add a refund with the API's login, the way the app would without checking any rules."""

    def add(amount_baisa: int) -> None:
        with Session(app_engine) as session, session.begin():
            use_task(session, task_id)
            session.add(Refund(order_id=1042, amount_baisa=amount_baisa, reason="Broken"))

    return add


def refunded(engine) -> int:
    with Session(engine) as session:
        return session.scalar(
            select(func.coalesce(func.sum(Refund.amount_baisa), 0)).where(Refund.order_id == 1042)
        )


def test_refunds_can_add_up_to_exactly_what_was_paid(engine, refund):
    refund(10_000)
    refund(4_900)

    assert refunded(engine) == 14_900


def test_one_baisa_more_is_refused(engine, refund):
    refund(10_000)

    with pytest.raises(IntegrityError, match="order 1042 has 4900 baisa left to refund, not 4901"):
        refund(4_901)

    assert refunded(engine) == 10_000


def test_two_refunds_at_the_same_moment_cannot_both_go_through(
    engine, app_engine, task_id, refund, wait_until_blocked
):
    with ThreadPoolExecutor() as pool, Session(app_engine) as first:
        with first.begin():
            use_task(first, task_id)
            first.add(Refund(order_id=1042, amount_baisa=14_900, reason="Broken"))
            first.flush()
            second = pool.submit(refund, 14_900)
            wait_until_blocked()

        with pytest.raises(IntegrityError, match="0 baisa left"):
            second.result(timeout=10)

    assert refunded(engine) == 14_900


@pytest.fixture
def cancel(shop, app_engine, task_id):
    """Cancel a refund with the API's login. The first one that a test adds is number 3."""

    def add(refund_id: int) -> None:
        with Session(app_engine) as session, session.begin():
            use_task(session, task_id)
            session.add(RefundCancellation(refund_id=refund_id))

    return add


def test_the_money_of_a_cancelled_refund_is_there_again(refund, cancel):
    refund(14_900)
    cancel(3)
    refund(14_900)

    with pytest.raises(IntegrityError, match="order 1042 has 0 baisa left to refund, not 1"):
        refund(1)


def test_a_refund_is_cancelled_once(refund, cancel):
    refund(14_900)
    cancel(3)

    with pytest.raises(IntegrityError, match="uq_refund_cancellations_refund_id"):
        cancel(3)


def test_a_refund_can_be_cancelled_for_24_hours(in_task, refund, cancel):
    """After that the money counts as sent, and could be paid out twice."""
    refund(5_000)
    refund(5_000)
    with in_task() as session:
        for number, age in [(3, "23 hours 59 minutes"), (4, "24 hours 1 minute")]:
            session.execute(
                text(
                    "UPDATE refunds SET created_at = now() - CAST(:age AS interval) WHERE id = :id"
                ),
                {"age": age, "id": number},
            )

    cancel(3)

    with pytest.raises(IntegrityError, match="refund 4 is older than 24 hours"):
        cancel(4)


def test_waiting_in_an_open_transaction_does_not_stretch_the_24_hours(
    in_task, refund, app_engine, task_id
):
    """now() stands still while a transaction is open, so the database looks at the real time."""
    refund(5_000)
    with Session(app_engine) as session:
        use_task(session, task_id)
        with in_task() as other:
            other.execute(
                text("UPDATE refunds SET created_at = now() - interval '24 hours' WHERE id = 3")
            )

        with pytest.raises(IntegrityError, match="refund 3 is older than 24 hours"):
            session.execute(text("INSERT INTO refund_cancellations (refund_id) VALUES (3)"))


def test_there_has_to_be_something_to_cancel(cancel):
    with pytest.raises(IntegrityError, match="fk_refund_cancellations_refund_id_refunds"):
        cancel(99)
