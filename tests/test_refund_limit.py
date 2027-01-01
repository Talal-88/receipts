"""What the database refuses by itself: giving back more than was paid."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from receipts.models import Refund
from receipts.seed import seed
from receipts.tasks import use_task


@pytest.fixture
def refund(engine, app_engine, task_id):
    """Add a refund with the API's login, the way the app would without checking any rules."""
    seed(engine)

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


def test_two_refunds_at_the_same_moment_cannot_both_go_through(engine, app_engine, task_id, refund):
    with ThreadPoolExecutor() as pool, Session(app_engine) as first:
        with first.begin():
            use_task(first, task_id)
            first.add(Refund(order_id=1042, amount_baisa=14_900, reason="Broken"))
            first.flush()
            second = pool.submit(refund, 14_900)
            wait_until_someone_is_blocked(engine)

        with pytest.raises(IntegrityError, match="0 baisa left"):
            second.result(timeout=10)

    assert refunded(engine) == 14_900


def wait_until_someone_is_blocked(engine) -> None:
    blocked = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with engine.connect() as connection:
            if connection.scalar(blocked):
                return
        time.sleep(0.02)
    pytest.fail("the second refund did not wait for the first")
