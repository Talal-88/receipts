# Approvals

Some tasks wait for a person: refunds that the [rules](refunds.md) have doubts about, and emails
that are unclear or ask for something else. A person can say yes or no, and nothing in between.

See what waits:

```powershell
uv run python -m receipts.approvals
```

```text
  2  Refund 24.500 OMR on order 1039    lina@example.com: Headphones
  3  Refund 14.900 OMR on order 1042    mariam@example.com: Broken
  4  Needs a person                     omar@example.com: Where is my order?
```

Look at one of them, with the email, the plan and why it waits. If the shop has changed since, and
the rules now say something that they did not say before, that is shown as well.

```powershell
uv run python -m receipts.approvals 2
```

Then answer, with `approve` or `decline`:

```powershell
uv run python -m receipts.approvals 2 approve
```

## Yes

Approving a task carries out exactly the plan it was waiting with. No agent takes part, because
nothing is left to decide. `approve` in `src/receipts/approvals.py` does this:

1. It makes sure that no other task is running.
2. It opens the task. The database only allows that if the task is waiting and has a plan, and
   writes down when it happened.
3. It makes the refunds. Each one has to pass the refund rules once more, because the shop may have
   changed since.
4. It [checks the database](receipts.md), like after any other work.

The amount cannot be changed. A different amount is a new request.

A yes settles what the rules would ask a person about, such as the 20 OMR limit or an earlier refund
on the same order. It does not lift the other rules. If part of the money has gone back in the
meantime, the plan is too much, so the task fails and nothing is paid. A plan with several refunds
is carried out as a whole or not at all.

## No

Declining ends the task, and the shop stays as it is. If the customer asks for a refund on the same
order again, that waits for a person too, however small it is.

Some emails wait without a plan, such as a question about a delivery. There is nothing to approve
then. Once you have dealt with it yourself, decline the task to take it off the list.

## Once only

A task is answered once, but a refund that was approved by mistake can be
[undone](refunds.md#taking-a-refund-back) for 24 hours. If two answers come at the same moment, one
of them counts and the other is told so. The database does not say who answered, because there are
no user accounts.

## Through the API

| Request | What it does |
|---|---|
| `POST /api/tasks/{id}/approve` | says yes, and returns the task as done or failed |
| `POST /api/tasks/{id}/decline` | says no |
| `POST /api/tasks/{id}/undo` | takes the refunds back, and returns the undo as a task of its own |

If that is not possible, the answer is a 409 with the reason. You can try them out at
http://127.0.0.1:8000/docs.

## Other websites

The API has no login and only listens on this computer. But a website that is open in your browser
can send requests to this computer as well, and one of them could be an "approve". That is why
`src/receipts/api/protection.py` refuses every request that changes something if the browser says
that another website sent it. A page cannot change what the browser says about it.

- A website could point its own name at this computer. So the API only answers requests that are
  addressed to `localhost` or `127.0.0.1`.
- A website could show one of our pages inside its own and trick you into clicking there. The
  browser does not show it.
- `/docs` loads its script from a public server. The browser only runs it if it is exactly the
  version we chose.

None of this stops another program on this computer. It could just as well read `.env`.
