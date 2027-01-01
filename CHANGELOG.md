# Changelog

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
