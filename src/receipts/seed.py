"""Fill an empty database with a small made-up shop: python -m receipts.seed"""

from datetime import UTC, datetime

from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session

from receipts.config import Settings
from receipts.models import Customer, Order, OrderItem, Payment, Product, Refund, Task
from receipts.tasks import use_task

# Addresses are <key>@example.com, a domain reserved for examples.
CUSTOMERS = {
    "mariam": "Mariam Said",
    "omar": "Omar Khalid",
    "lina": "Lina Haddad",
    "yusuf": "Yusuf Nasser",
    "noura": "Noura Salim",
}

# code, name, price in baisa, stock
PRODUCTS = [
    ("MUG-01", "Ceramic mug", 2_500, 40),
    ("KTL-01", "Electric kettle", 9_900, 12),
    ("LMP-01", "Desk lamp", 12_750, 8),
    ("BTL-01", "Steel water bottle", 4_200, 25),
    ("NTB-01", "Notebook set", 1_800, 60),
    ("BAG-01", "Canvas backpack", 15_000, 10),
    ("HDP-01", "Wireless headphones", 24_500, 6),
    ("CLK-01", "Wall clock", 7_300, 9),
]

# order number, customer, day in December 2026, status, what was ordered
ORDERS = [
    (1031, "mariam", 2, "delivered", {"MUG-01": 2}),
    (1032, "omar", 3, "delivered", {"BAG-01": 1}),
    (1033, "lina", 5, "delivered", {"NTB-01": 3, "BTL-01": 1}),
    (1034, "mariam", 7, "delivered", {"LMP-01": 1}),
    (1035, "yusuf", 9, "cancelled", {"HDP-01": 1}),
    (1036, "noura", 10, "delivered", {"CLK-01": 1}),
    (1037, "mariam", 12, "delivered", {"MUG-01": 1, "NTB-01": 2}),
    (1038, "omar", 14, "delivered", {"KTL-01": 1}),
    (1039, "lina", 17, "delivered", {"HDP-01": 1}),
    (1040, "mariam", 19, "delivered", {"BTL-01": 2}),
    (1041, "yusuf", 21, "delivered", {"MUG-01": 4}),
    (1042, "mariam", 23, "delivered", {"KTL-01": 1, "MUG-01": 2}),
    (1043, "omar", 27, "shipped", {"LMP-01": 1, "CLK-01": 1}),
    (1044, "mariam", 30, "placed", {"BAG-01": 1}),
]

# Refunds already made: order number to (amount in baisa, reason)
REFUNDS = {
    1035: (24_500, "Order cancelled before shipping"),
    1037: (2_500, "Mug arrived chipped"),
}


def seed(engine: Engine) -> bool:
    """Add the shop if the database has no customers. Says whether anything was added."""
    with Session(engine) as session, session.begin():
        if session.scalar(select(Customer.id).limit(1)) is not None:
            return False

        task = Task(summary="Add the made-up shop")
        session.add(task)
        session.flush()
        use_task(session, task.id)

        customers = {
            key: Customer(name=name, email=f"{key}@example.com") for key, name in CUSTOMERS.items()
        }
        products = {
            code: Product(sku=code, name=name, price_baisa=price, stock=stock)
            for code, name, price, stock in PRODUCTS
        }
        session.add_all([*customers.values(), *products.values()])

        for number, customer, day, status, wanted in ORDERS:
            placed_at = datetime(2026, 12, day, 9, tzinfo=UTC)
            items = [
                OrderItem(
                    product=products[code],
                    quantity=quantity,
                    unit_price_baisa=products[code].price_baisa,
                )
                for code, quantity in wanted.items()
            ]
            total = sum(item.quantity * item.unit_price_baisa for item in items)
            refunds = []
            if number in REFUNDS:
                amount, reason = REFUNDS[number]
                refunds = [Refund(amount_baisa=amount, reason=reason)]
            session.add(
                Order(
                    id=number,
                    customer=customers[customer],
                    status=status,
                    placed_at=placed_at,
                    items=items,
                    payments=[Payment(amount_baisa=total, paid_at=placed_at)],
                    refunds=refunds,
                )
            )

        session.flush()
        # We chose the order numbers ourselves, so tell the database where to carry on from.
        last = ORDERS[-1][0]
        session.execute(select(func.setval(func.pg_get_serial_sequence("orders", "id"), last)))
    return True


def main() -> None:
    engine = create_engine(Settings().owner_database_url)
    added = seed(engine)
    engine.dispose()
    if added:
        print(
            f"Added the made-up shop: {len(CUSTOMERS)} customers, "
            f"{len(PRODUCTS)} products and {len(ORDERS)} orders."
        )
    else:
        print("The shop already has data, so nothing was added.")


if __name__ == "__main__":
    main()
