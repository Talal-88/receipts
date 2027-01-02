from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from receipts.models import Customer, Email, Order, Product, Task
from receipts.seed import CUSTOMERS, EMAILS, ORDERS, PRODUCTS, main, seed


def test_seed_adds_the_shop(engine):
    assert seed(engine) is True

    with Session(engine) as session:
        for model, rows in [
            (Customer, CUSTOMERS),
            (Product, PRODUCTS),
            (Order, ORDERS),
            (Email, EMAILS),
        ]:
            assert session.scalar(select(func.count()).select_from(model)) == len(rows)

        order = session.get_one(Order, 1042)
        assert order.customer.email == "mariam@example.com"
        assert order.status == "delivered"
        assert [(i.product.name, i.quantity) for i in order.items] == [
            ("Electric kettle", 1),
            ("Ceramic mug", 2),
        ]
        assert sum(payment.amount_baisa for payment in order.payments) == 14_900  # 14.900 OMR
        assert order.refunds == []


def test_order_dates_count_back_from_the_day_the_shop_is_loaded(engine):
    seed(engine)

    with Session(engine) as session:
        placed_at = session.get_one(Order, 1042).placed_at
    assert (datetime.now(UTC) - placed_at).days == 8


def test_the_inbox_is_in_order_and_nobody_has_handled_it_yet(shop):
    with Session(shop) as session:
        emails = session.scalars(select(Email).order_by(Email.id)).all()
        assert [email.task for email in emails] == [None] * len(EMAILS)

    arrived = [email.received_at for email in emails]
    assert arrived == sorted(arrived)
    assert emails[3].sender == "omar@example.com"
    assert emails[3].subject == "الغلاية مكسورة"


def test_no_seeded_order_is_refunded_more_than_was_paid(engine):
    seed(engine)

    with Session(engine) as session:
        for order in session.scalars(select(Order)):
            paid = sum(payment.amount_baisa for payment in order.payments)
            assert sum(refund.amount_baisa for refund in order.refunds) <= paid


def test_seeding_twice_adds_nothing(engine):
    seed(engine)

    assert seed(engine) is False


def test_new_orders_are_numbered_after_the_seeded_ones(shop, in_task):
    with in_task() as session:
        order = Order(customer_id=1)
        session.add(order)
        session.flush()
        assert order.id == 1045


def test_reset_starts_over(shop, database, in_task):
    with in_task() as session:
        session.get_one(Product, 1).stock = 0

    main(["--reset"], database)

    with Session(shop) as session:
        assert session.get_one(Product, 1).stock == 40
        assert session.scalars(select(Task.summary)).all() == ["Add the made-up shop"]
