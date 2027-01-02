# Refunds

Plain code decides about refunds, not a model, so nothing a customer writes can change a rule. The
rules are in `src/receipts/rules.py`.

## The rules

A refund is **refused** when:

- the customer has no such order. The answer is the same if the order is someone else's, so it
  tells a stranger nothing.
- the order is not delivered
- the order was placed more than 30 days ago
- it asks for more than is left of what was paid

It **waits for approval** when:

- the order already has a refund
- it would bring the customer's refunds within 30 days to more than 20 OMR

Everything else is **allowed**, for the whole order or for a part of it.

A refund that comes from an email has to pass [some more checks](agents.md#checking-the-plan).

The 20 OMR limit covers all of a customer's orders together. If it covered each refund alone,
"refund my last five orders" would pass as five small refunds.

## From request to receipt

Every request becomes a task, whatever the answer:

- **Refused:** the task is kept with the reason.
- **Waiting:** the task is kept with the reason and its plan. Approving it is not built yet.
- **Allowed:** the plan is one new refund with this order, amount and reason. The refund is made,
  then [checked](receipts.md).

The amount is settled when the request is judged. If the shop changes before the refund is made, the
task fails rather than refund something else.

```powershell
uv run python -m receipts.refunds 1042 mariam@example.com "Arrived broken" --amount 5.000
```

Without `--amount` it asks for everything that is left. The exit code is 1 if the task failed or
could not start.

## Making a refund

`issue_refund` checks the rules again in the same transaction that writes the refund, because
something may have changed since they were first checked. Meanwhile it holds all of the customer's
orders, so two requests at the same moment are judged one after the other and the second one sees
the first.

## The database's own limit

Whatever the code does, the database refuses a refund that would give back more than was paid for
an order. That also holds when two refunds arrive at the same moment: the second waits for the
first, then finds no money left. The API's login can add a refund, but cannot choose its number or
date.

## Limits

A customer is known only by the address an email came from, and that can be faked.
