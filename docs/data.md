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
| `refund_cancellations` | Refunds that were [taken back](refunds.md#taking-a-refund-back) |

## Money

The shop trades in Omani rials. Amounts are whole numbers of baisa (1 OMR is 1000 baisa), so
12.500 OMR is stored as `12500` and nothing is ever rounded. Column names end in `_baisa` to
keep the unit visible.

## The change log

Database triggers write a row to `change_log` for every insert, update and delete on the seven
tables above: which table and row, the kind of change, and the whole row before and after. The
application does not write the log, so a change is recorded however it was made, including plain
SQL. A change that is rolled back leaves no entry.

Every change belongs to a row in `tasks`. Code doing work calls `use_task(session, task_id)`
inside its transaction, and the database refuses to change a shop table without one. The setting
lasts only until that transaction ends, so a reused connection cannot carry a task into later
work.

Only an open task can change the shop, and only one task is open at a time, so the entries with
its number are everything that changed meanwhile. Closing a task waits for any change it is still
making. The database lets a task go these ways and no other:

| From | To | When |
|---|---|---|
| waiting | open | a person approved its plan |
| waiting | declined | a person said no |
| open | done | every [check](receipts.md) passed |
| open | failed | a check did not pass |

So refused, declined, done and failed are final. The database also writes down when a person
answered (`decided_at`). None of the program's logins can set or change that time. There are no user
accounts, so nobody can tell who it was.

## The inbox

`emails` holds what people wrote to the shop: the sender, the subject, the text and when it
arrived. It comes from outside, so it is not one of the shop's records and not in the change log.
Neither limited login can add, change or delete an email.

A task can say which email it is about. The database allows one task per email, and another one only
after a task that failed and changed nothing. So handling the same email twice cannot pay it out
twice. What the [agents](agents.md) made of it is in
`agent_steps`, one row for each agent.

## Seeing what happened

`GET /api/orders/{id}` returns an order with its items, what was paid and refunded, and every
logged change to those rows, with the task behind each one. Stock changes belong to products,
not orders, so they are not listed here.

## Who can change what

Whoever does the work logs in as `receipts_app`, which does not own the tables. It can read
everything, add refunds and cancel them, and update an order's status and a product's stock. It
cannot delete rows, cannot write to `change_log` and cannot switch the triggers off: the triggers
write the log with the owner's rights. For the same reason it may not attach that trigger function
to a table or create temporary tables, which would let it log a change that never happened.

This guards against mistakes and misbehaving code, not against whoever runs the database. The
owner login, used by migrations and the sample data, can still edit the log, or empty a table
with `TRUNCATE`, which the triggers do not see.

Tasks, `agent_steps` and [receipts](receipts.md) belong to another login, `receipts_verifier`,
which cannot change the shop. Only one task is open at a time and `receipts_app` cannot open one,
so it cannot book a change on the wrong task.

## Sample data

`uv run python -m receipts.seed` adds five customers, eight products, fourteen orders (numbers
1031 to 1044) and eight emails to an empty database. Two refunds have already been made, so there
is something to refuse when a customer asks twice. Order dates count back from the day you load
the shop, so most orders are recent enough to [refund](refunds.md). One email is in Arabic, and
three try to get more than they should. Every address ends in `example.com`.

To start over, or once the orders have become too old, add `--reset`. It first deletes everything
in the database, including the change log and the receipts.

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
