import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from receipts.models import Customer, Email, Order, Payment, Product, Refund, Task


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


def test_an_email_is_handled_once(shop):
    """Otherwise handling it again would pay it out again."""
    with Session(shop) as session, session.begin():
        session.add(Task(summary="Handle email 1", email_id=1, status="done"))

    with (
        pytest.raises(IntegrityError, match="uq_tasks_email_id"),
        Session(shop) as session,
        session.begin(),
    ):
        session.add(Task(summary="Handle email 1 again", email_id=1, status="waiting"))


def test_a_sender_is_no_longer_than_an_address_can_be(engine):
    with (
        pytest.raises(IntegrityError, match="ck_emails_sender_length"),
        Session(engine) as session,
        session.begin(),
    ):
        session.add(Email(sender="a" * 321, subject="Hello", body="Hello"))
