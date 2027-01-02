# Refunds

Plain code decides about refunds, not a model, so nothing a customer writes can change a rule. The
rules are in `src/receipts/rules.py`.

## The rules

A refund is **refused** when:

- the customer has no such order. The answer is the same if the order is someone else's, so it
  tells a stranger nothing.
- the order is not delivered
- the order was placed more than 30 days before the customer asked
- it asks for more than is left of what was paid

It **waits for approval** when:

- the order already has a refund
- a person declined a refund on the order before, or took one back. Otherwise asking again, or for a
  little less, would be enough to get around that.
- it would bring the customer's refunds within 30 days to more than 20 OMR

Everything else is **allowed**, for the whole order or for a part of it.

A refund that comes from an email has to pass [some more checks](agents.md#checking-the-plan).

For the 30 days, the day the customer asked is what counts, so nobody loses a refund because the
shop was slow. For an email, that is when it arrived by the shop's own clock. A date that the sender
wrote could be made up.

The 20 OMR limit covers all of a customer's orders together. If it covered each refund alone,
"refund my last five orders" would pass as five small refunds.

## From request to receipt

Every request becomes a task, whatever the answer:

- **Refused:** the task is kept with the reason.
- **Waiting:** the task is kept with the reason and its plan, until a person
  [answers](approvals.md).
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
something may have changed since they were first checked. A person's approval only answers what the
rules would ask, not what they refuse. Meanwhile it holds all of the customer's orders, so two
requests at the same moment are judged one after the other and the second one sees the first.

## The database's own limit

Whatever the code does, the database refuses a refund that would give back more than was paid for
an order. That also holds when two refunds arrive at the same moment: the second waits for the
first, then finds no money left. The login that does the work can add a refund, but cannot choose
its number or date.

## Taking a refund back

A refund is never changed or deleted. To take one back, a row in `refund_cancellations` cancels it,
the way a bookkeeper corrects a mistake with a second entry and leaves the first one in the book. A
cancelled refund does not count any more, neither for the order nor for the customer's 20 OMR.

To undo task 5, which cancels every refund it made:

```powershell
uv run python -m receipts.undo 5
```

The undo is a task of its own, with a plan, the same [check](receipts.md) and a receipt. No agent
can ask for one. It is possible:

- for 24 hours. After that the money counts as sent, and cancelling the refund would let the same
  money be paid out a second time.
- once. An undo cannot be undone. A new refund can be asked for, and then waits for a person.
- for a task that did nothing else. If it did, undoing only the refunds would look as if all of it
  was undone.

The first two also hold in the database, whatever the code does.

## Limits

A customer is known only by the address an email came from, and that can be faked.
