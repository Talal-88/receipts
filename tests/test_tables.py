import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from receipts.models import Customer, Order, Payment, Product, Refund


def save(engine, row):
    with Session(engine) as session, session.begin():
        session.add(row)


@pytest.fixture
def order_id(engine) -> int:
    with Session(engine) as session, session.begin():
        order = Order(customer=Customer(name="Test Buyer", email="buyer@example.com"))
        session.add(order)
        session.flush()
        return order.id


@pytest.mark.parametrize(("price_baisa", "stock"), [(0, 1), (-500, 1), (500, -1)])
def test_database_rejects_impossible_products(engine, price_baisa, stock):
    with pytest.raises(IntegrityError):
        save(engine, Product(sku="X-1", name="Thing", price_baisa=price_baisa, stock=stock))


@pytest.mark.parametrize("model", [Payment, Refund])
@pytest.mark.parametrize("amount_baisa", [0, -1000])
def test_money_moved_must_be_positive(engine, order_id, model, amount_baisa):
    extra = {"reason": "damaged"} if model is Refund else {}

    with pytest.raises(IntegrityError):
        save(engine, model(order_id=order_id, amount_baisa=amount_baisa, **extra))


def test_a_refund_needs_a_real_order(engine):
    with pytest.raises(IntegrityError):
        save(engine, Refund(order_id=999_999, amount_baisa=1000, reason="damaged"))


def test_an_order_cannot_have_a_made_up_status(engine, order_id):
    with pytest.raises(IntegrityError):
        save(engine, Order(customer_id=1, status="lost"))
