"""A stand-in for the Claude API, so no test needs a key, the internet or money.

The real SDK talks to it, so a test sees exactly what would have left this computer.
"""

import json
from itertools import count

import httpx2

from receipts.agents.triage import EmailForm, form_for
from receipts.seed import PRODUCTS

tool_numbers = count(1)

# What the first agent makes of an email that only says that something arrived broken.
EMPTY_FORM = {
    "wants": "a refund",
    "order_numbers": [],
    "items": [],
    "problem": "Arrived broken",
    "amount_omr": None,
    "asks_for_more": False,
}


def filled_in(**changes) -> EmailForm:
    form = form_for(code for code, *_ in PRODUCTS)
    return form.model_validate_json(json.dumps(EMPTY_FORM | changes))


def reply(*content: dict, stop_reason: str = "end_turn") -> dict:
    """An answer from Claude. It can start with thinking, so every answer here does."""
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [{"type": "thinking", "thinking": "", "signature": "made-up"}, *content],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 100, "output_tokens": 20},
    }


def says(text: str, stop_reason: str = "end_turn") -> dict:
    return reply({"type": "text", "text": text}, stop_reason=stop_reason)


def fills_in(**fields) -> dict:
    return says(json.dumps(fields))


def uses(*calls: tuple[str, dict]) -> dict:
    """Claude asks for these tools, each a name and what it is given."""
    blocks = [
        {"type": "tool_use", "id": f"toolu_{next(tool_numbers)}", "name": name, "input": given}
        for name, given in calls
    ]
    return reply(*blocks, stop_reason="tool_use")


def reads(**fields) -> dict:
    """The first agent: what it makes of an email."""
    return fills_in(**EMPTY_FORM | fields)


def plans(*refunds: tuple[int, int]) -> dict:
    """The second agent: orders and amounts."""
    return fills_in(refunds=[{"order_id": order, "amount_baisa": n} for order, n in refunds])


def pays(order: int, amount_baisa: int) -> tuple[dict, dict]:
    """The third agent: it makes one refund and stops."""
    refund = ("refund_order", {"order_id": order, "amount_baisa": amount_baisa})
    return uses(refund), says("The refund was made.")


def fails(status: int, kind: str = "api_error", message: str = "no luck") -> httpx2.Response:
    error = {"type": "error", "error": {"type": kind, "message": message}}
    return httpx2.Response(status, json=error)


class FakeClaude:
    """Gives the answers in `script` one by one, and keeps every request it got."""

    def __init__(self) -> None:
        self.script: list[dict | httpx2.Response | Exception] = []
        self.requests: list[dict] = []
        self.surprises = 0

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        if not self.script:
            self.surprises += 1
            return fails(500, message="the test did not plan for this request")
        answer = self.script.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx2.Response) else httpx2.Response(200, json=answer)
