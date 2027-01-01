# Changelog

## 0.3.0 (2027-01-01)

Refunds work from request to receipt, decided by plain rules. The agents are not built yet.

- Rules decide whether a refund is refused, waits for approval or is made
- The database refuses refunds that add up to more than was paid for an order
- Work is compared with its plan before it is saved, and undone if it does not match
- A task gets a receipt only after plain code has checked the database once more
- Only an open task can change the shop, and only one task is open at a time
- A second limited database login, so the code that does the work cannot finish its own task or
  issue a receipt
- `python -m receipts.refunds` asks for a refund from the command line
- `GET /api/tasks/{id}` returns a task with its plan, its changes and its receipt
- Sample orders are dated from the day the shop is loaded, and `python -m receipts.seed --reset`
  starts over

Requests that wait for approval cannot be approved yet.

Coming from 0.2.0, copy `RECEIPTS_DB_VERIFIER_PASSWORD` from `.env.example` into your `.env`, then
run `uv run alembic upgrade head`.

## 0.2.0 (2027-01-01)

The shop has data, and the database records every change to it. The agents are not built yet.

- Tables for customers, products, orders, payments and refunds, with amounts in Omani baisa
- Sample data: five customers, eight products and fourteen orders
- A change log written by the database itself, where every change belongs to a task
- A limited database login for the API, which cannot edit the log or forge entries in it
- `GET /api/orders/{id}` returns an order with its change history
- The API only answers requests addressed to this computer

Coming from 0.1.0, copy `RECEIPTS_DB_APP_PASSWORD` from `.env.example` into your `.env`, then run
`uv run alembic upgrade head`.

## 0.1.0 (2026-12-31)

The base of the app. The agents are not built yet.

- API with a health endpoint that reports whether the database is reachable
- PostgreSQL 19 for local development, run with Docker Compose
- Dashboard page that shows the state of the API and the database
- Lint, tests and the web build run on GitHub Actions
