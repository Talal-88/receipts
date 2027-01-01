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

## Limits

A customer is known only by the address an email came from, and that can be faked.
