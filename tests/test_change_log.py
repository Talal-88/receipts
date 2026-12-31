from sqlalchemy import select, text
from sqlalchemy.orm import Session

from receipts.models import ChangeLog, Customer, Product
from receipts.seed import seed


def changes(engine) -> list[ChangeLog]:
    with Session(engine) as session:
        return list(session.scalars(select(ChangeLog).order_by(ChangeLog.id)))


def add_mug(engine) -> None:
    with Session(engine) as session, session.begin():
        session.add(Product(sku="MUG-01", name="Mug", price_baisa=2_500, stock=5))


def test_an_insert_is_recorded_with_the_new_row(engine):
    add_mug(engine)

    [change] = changes(engine)
    assert (change.table_name, change.row_id, change.operation) == ("products", 1, "insert")
    assert change.old_row is None
    assert change.new_row["stock"] == 5


def test_an_update_keeps_the_row_before_and_after(engine):
    add_mug(engine)

    with engine.begin() as connection:  # plain SQL is recorded too
        connection.execute(text("UPDATE products SET stock = 4"))

    change = changes(engine)[-1]
    assert change.operation == "update"
    assert (change.old_row["stock"], change.new_row["stock"]) == (5, 4)


def test_a_delete_keeps_the_removed_row(engine):
    add_mug(engine)

    with engine.begin() as connection:
        connection.execute(text("DELETE FROM products"))

    change = changes(engine)[-1]
    assert change.operation == "delete"
    assert change.old_row["sku"] == "MUG-01"
    assert change.new_row is None


def test_a_change_that_is_rolled_back_leaves_no_entry(engine):
    with Session(engine) as session:
        session.add(Customer(name="Test Buyer", email="buyer@example.com"))
        session.flush()
        session.rollback()

    assert changes(engine) == []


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
