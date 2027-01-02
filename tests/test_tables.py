import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from receipts.models import Customer, Email, Order, Payment, Product, Refund, Task
from receipts.tasks import use_task


def save(in_task, row):
    with in_task() as session:
        session.add(row)


@pytest.fixture
def order_id(in_task) -> int:
    with in_task() as session:
        order = Order(customer=Customer(name="Test Buyer", email="buyer@example.com"))
        session.add(order)
        session.flush()
        return order.id


@pytest.mark.parametrize(("price_baisa", "stock"), [(0, 1), (-500, 1), (500, -1)])
def test_database_rejects_impossible_products(in_task, price_baisa, stock):
    with pytest.raises(IntegrityError):
        save(in_task, Product(sku="X-1", name="Thing", price_baisa=price_baisa, stock=stock))


@pytest.mark.parametrize("model", [Payment, Refund])
@pytest.mark.parametrize("amount_baisa", [0, -1000])
def test_money_moved_must_be_positive(in_task, order_id, model, amount_baisa):
    extra = {"reason": "damaged"} if model is Refund else {}

    with pytest.raises(IntegrityError):
        save(in_task, model(order_id=order_id, amount_baisa=amount_baisa, **extra))


def test_a_refund_needs_a_real_order(in_task):
    with pytest.raises(IntegrityError):
        save(in_task, Refund(order_id=999_999, amount_baisa=1000, reason="damaged"))


def test_an_order_cannot_have_a_made_up_status(in_task, order_id):
    with pytest.raises(IntegrityError):
        save(in_task, Order(customer_id=1, status="lost"))


@pytest.fixture
def handle(shop):
    """Give email 1 a task that ended this way, with or without a refund."""

    def add(status: str, refunds: bool = False) -> None:
        with Session(shop) as session, session.begin():
            task = Task(summary="Handle email 1", email_id=1, status="open" if refunds else status)
            session.add(task)
            session.flush()
            if refunds:
                use_task(session, task.id)
                session.add(Refund(order_id=1036, amount_baisa=7_300, reason="Cracked"))
                session.flush()
                task.status = status

    return add


@pytest.mark.parametrize("status", ["open", "waiting", "refused", "declined", "done"])
def test_an_email_is_handled_once(handle, status):
    """Otherwise handling it again would pay it out again."""
    handle(status)

    with pytest.raises(IntegrityError, match="uq_tasks_email_id"):
        handle("waiting")


def test_an_email_gets_another_task_after_one_that_failed(handle):
    handle("failed")
    handle("failed")
    handle("done")

    with pytest.raises(IntegrityError, match="uq_tasks_email_id"):
        handle("waiting")


def test_an_email_gets_no_other_task_after_one_that_changed_the_shop(handle):
    handle("failed", refunds=True)

    with pytest.raises(IntegrityError, match="an earlier task for email 1 has changed the shop"):
        handle("waiting")


def test_a_sender_is_no_longer_than_an_address_can_be(engine):
    with (
        pytest.raises(IntegrityError, match="ck_emails_sender_length"),
        Session(engine) as session,
        session.begin(),
    ):
        session.add(Email(sender="a" * 321, subject="Hello", body="Hello"))
