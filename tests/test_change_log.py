import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from receipts.models import ChangeLog, Customer, Product
from receipts.seed import seed
from receipts.tasks import use_task


def changes(engine) -> list[ChangeLog]:
    with Session(engine) as session:
        return list(session.scalars(select(ChangeLog).order_by(ChangeLog.id)))


def mug() -> Product:
    return Product(sku="MUG-01", name="Mug", price_baisa=2_500, stock=5)


def test_an_insert_is_recorded_with_the_new_row_and_its_task(engine, in_task, task_id):
    with in_task() as session:
        session.add(mug())

    [change] = changes(engine)
    assert (change.table_name, change.row_id, change.operation) == ("products", 1, "insert")
    assert change.task_id == task_id
    assert change.old_row is None
    assert change.new_row["stock"] == 5


def test_an_update_keeps_the_row_before_and_after(engine, in_task):
    with in_task() as session:
        session.add(mug())

    with in_task() as session:  # plain SQL is recorded too
        session.execute(text("UPDATE products SET stock = 4"))

    change = changes(engine)[-1]
    assert change.operation == "update"
    assert (change.old_row["stock"], change.new_row["stock"]) == (5, 4)


def test_a_delete_keeps_the_removed_row(engine, in_task):
    with in_task() as session:
        session.add(mug())

    with in_task() as session:
        session.execute(text("DELETE FROM products"))

    change = changes(engine)[-1]
    assert change.operation == "delete"
    assert change.old_row["sku"] == "MUG-01"
    assert change.new_row is None


def test_a_change_that_is_rolled_back_leaves_no_entry(engine, task_id):
    with Session(engine) as session:
        use_task(session, task_id)
        session.add(Customer(name="Test Buyer", email="buyer@example.com"))
        session.flush()
        session.rollback()

    assert changes(engine) == []


def test_a_change_without_a_task_is_refused(engine):
    with (
        pytest.raises(DBAPIError, match="without a task"),
        Session(engine) as session,
        session.begin(),
    ):
        session.add(mug())

    with Session(engine) as session:
        assert session.scalars(select(Product)).all() == []


def test_a_task_does_not_carry_over_to_the_next_transaction(engine, task_id):
    with engine.connect() as connection:  # one connection, as a pool would reuse it
        with Session(connection) as session, session.begin():
            use_task(session, task_id)
            session.add(mug())

        with (
            pytest.raises(DBAPIError, match="without a task"),
            Session(connection) as session,
            session.begin(),
        ):
            session.add(Customer(name="Test Buyer", email="buyer@example.com"))


def test_every_shop_table_is_watched(engine):
    seed(engine)

    assert {change.table_name for change in changes(engine)} == {
        "customers",
        "products",
        "orders",
        "order_items",
        "payments",
        "refunds",
    }
