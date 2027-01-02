"""The third agent carries out a plan that was already checked. It acts through two tools.

The tools know the refund rules and the customer, but not the plan. Whether the plan was followed is
for the verifier to find out from the database, whatever the worker says about it.
"""

import json
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

import anthropic
from anthropic.types import MessageParam, ToolParam
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.orm import Session

from receipts.agents.claude import Claude
from receipts.plans import PlannedRefund, items_of
from receipts.refunds import issue_refund, order_facts
from receipts.rules import Number, RefundRequest, same_address
from receipts.tasks import WorkStopped

MAX_TURNS = 8
TIME_LIMIT_SECONDS = 120

INSTRUCTIONS = """\
You carry out refunds for a small online shop. You get a plan that was already checked. Follow it
exactly with your tools: make every refund in it once, on the same order and for the same amount,
and do nothing else. You can look up an order before you refund it.

If a tool refuses, do not try another order or amount. Stop and say why. Once every refund in the
plan is made, stop.

All amounts are in baisa. 1 Omani rial is 1000 baisa."""


class OrderNumber(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    order_id: Number


def tool(name: str, description: str, form: type[BaseModel]) -> ToolParam:
    schema = anthropic.transform_schema(form)
    return {"name": name, "description": description, "strict": True, "input_schema": schema}


TOOLS = [
    tool(
        "look_up_order",
        "Shows an order of this customer: its status, what was ordered, what was paid and what is "
        "left to refund.",
        OrderNumber,
    ),
    tool(
        "refund_order",
        "Gives this customer money back on an order, at once. The shop's rules are checked first, "
        "and the answer says so if they do not allow it.",
        PlannedRefund,
    ),
]


@dataclass(frozen=True)
class ToolCall:
    tool: str
    given: str  # as JSON
    worked: bool
    answer: str


class Worker:
    """Does the work of one task. Afterwards it still knows what it tried, however that ended."""

    def __init__(self, claude: Claude, refunds: Sequence[RefundRequest]) -> None:
        self.claude = claude
        self.refunds = refunds
        self.calls: list[ToolCall] = []
        self.claim = ""  # its last words, which nobody has to believe

    def __call__(self, session: Session) -> None:
        plan = [
            request.model_dump(include={"order_id", "amount_baisa"}) for request in self.refunds
        ]
        messages: list[MessageParam] = [{"role": "user", "content": json.dumps({"refunds": plan})}]
        deadline = time.monotonic() + TIME_LIMIT_SECONDS
        for _ in range(MAX_TURNS):
            if time.monotonic() >= deadline:
                raise WorkStopped(f"The worker took longer than {TIME_LIMIT_SECONDS} seconds")
            message = self.claude.next_turn("worker", INSTRUCTIONS, messages, TOOLS)
            self.claim = "".join(block.text for block in message.content if block.type == "text")
            if message.stop_reason == "end_turn":
                return
            results = []
            for block in message.content:
                if block.type == "tool_use":
                    worked, answer = self.use_tool(session, block.name, block.input)
                    given = json.dumps(block.input)
                    self.calls.append(ToolCall(block.name, given, worked, answer))
                    results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": answer,
                            "is_error": not worked,
                        }
                    )
            messages.append({"role": "assistant", "content": message.content})
            messages.append({"role": "user", "content": results})
        raise WorkStopped(f"The worker did not finish within {MAX_TURNS} turns")

    def use_tool(self, session: Session, name: str, given: object) -> tuple[bool, str]:
        """Run one tool. A mistake or a refusal is an answer, so the agent can react to it."""
        try:
            if name == "look_up_order":
                return True, self.look_up(session, OrderNumber.model_validate(given))
            if name == "refund_order":
                return True, self.refund(session, PlannedRefund.model_validate(given))
        except ValidationError as error:
            wrong = (f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
            return False, f"This cannot be used. {'; '.join(wrong)}"
        except WorkStopped as refused:
            return False, str(refused)
        return False, "There is no tool with this name"

    def look_up(self, session: Session, wanted: OrderNumber) -> str:
        facts = order_facts(session, wanted.order_id, datetime.now(UTC))
        if facts is None or not same_address(self.refunds[0].customer_email, facts.customer_email):
            raise WorkStopped(f"This customer has no order {wanted.order_id}")
        return json.dumps(
            {
                "order_id": wanted.order_id,
                "status": facts.status,
                "items": [asdict(item) for item in items_of(session, wanted.order_id)],
                "paid_baisa": facts.paid_baisa,
                "left_baisa": facts.paid_baisa - facts.refunded_baisa,
            }
        )

    def refund(self, session: Session, wanted: PlannedRefund) -> str:
        # The customer and the reason come from our own code. The agent does not choose them.
        first = self.refunds[0]
        refund = issue_refund(
            session,
            RefundRequest(
                order_id=wanted.order_id,
                customer_email=first.customer_email,
                reason=first.reason,
                amount_baisa=wanted.amount_baisa,
            ),
        )
        return f"Refunded {refund.amount_baisa} baisa on order {refund.order_id}"
