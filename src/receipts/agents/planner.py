"""The second agent plans the refunds, without seeing the email.

It gets the form and the facts about the orders: numbers, and the shop's own product names. A
customer's name and the reasons for earlier refunds stay out, because a customer wrote those too.
"""

import json
from collections.abc import Sequence
from dataclasses import asdict

from receipts.agents.claude import Claude
from receipts.agents.triage import EmailForm
from receipts.plans import Candidate, RefundPlan

INSTRUCTIONS = """\
You plan refunds for a small online shop. You get a request that was taken from a customer's email,
and the orders it is about. Work out how much to refund on each of these orders.

- Plan one refund for every order you get, and none for any other order.
- If the request names products, refund what they cost in that order. If it does not say how many,
  take the most likely number.
- If the request gives an amount, refund exactly that amount in total, but never more than the named
  products cost.
- If it gives neither, refund everything that is left.
- Never refund more on an order than is left.

All amounts are in baisa. 1 Omani rial is 1000 baisa."""


def plan_refunds(claude: Claude, form: EmailForm, orders: Sequence[Candidate]) -> RefundPlan:
    facts = {
        "request": {
            "products": [item.model_dump() for item in form.items],
            "amount_baisa": form.amount_baisa,
        },
        "orders": [
            {
                "order_id": order.order_id,
                "items": [asdict(item) for item in order.items],
                "left_baisa": order.left_baisa,
            }
            for order in orders
        ],
    }
    message = {"role": "user", "content": json.dumps(facts)}
    return claude.fill_in("planner", RefundPlan, INSTRUCTIONS, [message])
