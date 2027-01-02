# Changelog

## 0.5.0 (2027-01-02)

A person can answer what waits, and take back a refund. Both end with the same check of the
database, and a receipt.

- `python -m receipts.approvals` lists what waits, shows one of the tasks, and approves or declines
  it
- Approving carries out exactly the plan that was waiting, without an agent, and checks the refund
  rules once more
- `python -m receipts.undo` takes back what a task refunded, for 24 hours. The refund is cancelled,
  not deleted
- Once a person has declined a refund or taken it back, the next request for that order waits for a
  person too
- The 30 days for a refund count from the day the customer asked, not from the day someone answers
- `python -m receipts.inbox 6 --again` tries an email again if its task failed and changed nothing
- The API can approve, decline and undo too, and refuses changes that another website sends through
  the browser
- `RECEIPTS_HOST` is gone: the API has no login, so it only listens on this computer
- A migration no longer fails if Postgres happens to tidy up a table at the same moment

The database writes down when a person answered, but not who, because there are no user accounts.

Coming from 0.4.0, run `uv run alembic upgrade head`.

## 0.4.0 (2027-01-02)

Agents handle customer emails, from the inbox to a receipt. Plain code decides what they may do and
checks what they did.

- An inbox with eight made-up emails, three of which try to get more than they should
- The agent that reads an email has no tools and can only fill in a form of numbers and choices
- The agent that plans a refund never sees the email, and plain code checks its plan before any
  work starts
- The agent that makes the refund has two tools, which check the refund rules again
- Unclear emails, and emails about more than one refund, wait for a person
- An email gets one task only, so handling it again does not pay it out again
- `python -m receipts.inbox` lists the emails and handles one of them
- `GET /api/tasks/{id}` also returns the email, what each agent did and the tokens it took

Requests that wait for approval cannot be approved yet.

Coming from 0.3.0, run `uv run alembic upgrade head`. To get the sample emails, run
`uv run python -m receipts.seed --reset`, which empties the shop first. Handling emails needs a
Claude API key or sign-in, see `docs/agents.md`.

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
