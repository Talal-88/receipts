# The shop's data

A made-up online shop, kept small so that every change is easy to follow.

| Table | What it holds |
|---|---|
| `customers` | Name and email |
| `products` | Code, name, price and stock |
| `orders` | Who ordered, and whether it is placed, shipped, delivered or cancelled. The id is the order number. |
| `order_items` | What was ordered, at the price on that day |
| `payments` | Money in |
| `refunds` | Money back, with a reason |

## Money

The shop trades in Omani rials. Amounts are whole numbers of baisa (1 OMR is 1000 baisa), so
12.500 OMR is stored as `12500` and nothing is ever rounded. Column names end in `_baisa` to
keep the unit visible.

## The change log

Database triggers write a row to `change_log` for every insert, update and delete on the six
tables above: which table and row, the kind of change, and the whole row before and after. The
application does not write the log, so a change is recorded however it was made, including plain
SQL. A change that is rolled back leaves no entry.

Every change belongs to a row in `tasks`. Code doing work calls `use_task(session, task_id)`
inside its transaction, and the database refuses to change a shop table without one. The setting
lasts only until that transaction ends, so a reused connection cannot carry a task into later
work.

## Sample data

`uv run python -m receipts.seed` adds five customers, eight products and fourteen orders
(numbers 1031 to 1044) to an empty database. Two refunds have already been made, so there is
something to refuse when a customer asks twice. Every address ends in `example.com`.

## Changing the tables

The tables are managed with [Alembic](https://alembic.sqlalchemy.org/). After editing
`src/receipts/models.py`, create a migration:

```powershell
uv run alembic revision --autogenerate -m "what changed"
```

Read the new file in `migrations/versions/`, then apply it:

```powershell
uv run alembic upgrade head
```

A test fails if the models and the migrations disagree.
