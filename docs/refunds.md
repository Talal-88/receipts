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

The 20 OMR limit covers all of a customer's orders together. If it covered each refund alone,
"refund my last five orders" would pass as five small refunds.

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
