"""The one place that talks to Claude.

It makes sure that an answer is complete and in the agreed form. Whether the answer is right is for
plain code to check: to everything else, what comes back is only a suggestion.
"""

import logging
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TypeVar

import anthropic
from anthropic.types import Message, MessageParam, ToolParam
from pydantic import BaseModel, ValidationError

from receipts.config import Settings
from receipts.tasks import WorkStopped

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 60  # for each try
RETRIES = 2
MAX_TOKENS = 4_000  # thinking and answer together, so an answer that runs away stays cheap
EFFORT = "low"  # how much it thinks

Form = TypeVar("Form", bound=BaseModel)


class ClaudeUnavailable(WorkStopped):
    """Claude could not be asked: no sign-in, no credit, no connection."""


class NoUsableAnswer(WorkStopped):
    """Claude declined, was cut off, or did not keep to the agreed form."""


@dataclass
class Step:
    """What an agent handed over, and the tokens it took. Both kinds of tokens cost money."""

    output: dict = field(default_factory=dict)  # empty if its answer could not be used
    input_tokens: int = 0
    output_tokens: int = 0


class Claude:
    def __init__(self, client: anthropic.Anthropic, model: str) -> None:
        self.client = client
        self.model = model
        self.steps: defaultdict[str, Step] = defaultdict(Step)  # by agent

    def fill_in(
        self,
        agent: str,
        form: type[Form],
        system: str,
        messages: Sequence[MessageParam],
        tools: Sequence[ToolParam] = (),
    ) -> Form:
        """Get one answer, as a filled-in form. Tools may appear in the messages, not be used."""
        schema = {"type": "json_schema", "schema": anthropic.transform_schema(form)}
        no_tools = {"tools": tools, "tool_choice": {"type": "none"}} if tools else {}
        message = self._ask(
            agent, ["end_turn"], {"format": schema}, system=system, messages=messages, **no_tools
        )
        answer = "".join(block.text for block in message.content if block.type == "text")
        try:
            filled_in = form.model_validate_json(answer)
        except ValidationError as error:
            raise NoUsableAnswer(f"Claude's answer was not in the agreed form ({agent})") from error
        self.steps[agent].output = filled_in.model_dump(mode="json")
        return filled_in

    def next_turn(
        self,
        agent: str,
        system: str,
        messages: Sequence[MessageParam],
        tools: Sequence[ToolParam],
    ) -> Message:
        """Let an agent go on: it asks for tools, or ends its turn."""
        return self._ask(
            agent, ["tool_use", "end_turn"], {}, system=system, messages=messages, tools=tools
        )

    def _ask(self, agent: str, endings: Sequence[str], output: dict, **request) -> Message:
        try:
            message = self.client.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                output_config={"effort": EFFORT, **output},
                **request,
            )
        except anthropic.AnthropicError as error:
            log.warning("Claude could not be asked (%s): %s", agent, error)
            raise ClaudeUnavailable(explain(error)) from error

        step = self.steps[agent]  # counted first, because an unusable answer costs money too
        step.input_tokens += message.usage.input_tokens
        step.output_tokens += message.usage.output_tokens
        if message.stop_reason not in endings:
            why = {"refusal": "declined to answer", "max_tokens": "was cut off"}
            raise NoUsableAnswer(
                f"Claude {why.get(message.stop_reason, 'did not finish its answer')} ({agent})"
            )
        return message


def connect(settings: Settings) -> Claude:
    """Use the API key from the settings, or else the sign-in that `ant auth login` saved."""
    key = settings.anthropic_api_key
    try:
        client = anthropic.Anthropic(
            api_key=key.get_secret_value() if key else None,
            timeout=TIMEOUT_SECONDS,
            max_retries=RETRIES,
        )
    except anthropic.AnthropicError as error:
        log.warning("The sign-in for the Claude API cannot be read: %s", error)
        raise ClaudeUnavailable(explain(error)) from error
    if not (client.api_key or client.auth_token or client.credentials):
        raise ClaudeUnavailable(
            "There is no sign-in for the Claude API. See docs/agents.md for how to add one"
        )
    return Claude(client, settings.claude_model)


def explain(error: anthropic.AnthropicError) -> str:
    """What went wrong, for the person at the keyboard. The details are in the program's log."""
    if isinstance(error, anthropic.PaymentRequiredError) or "credit balance" in str(error):
        return "The Claude API account has no credit left"
    if "API usage limits" in str(error):  # comes as a bad request or as too many requests
        return "The Claude API account has reached its spending limit"
    for kinds, text in EXPLANATIONS:
        if isinstance(error, kinds):
            return text
    return f"The Claude API refused the request ({type(error).__name__})"


EXPLANATIONS = [
    (
        (anthropic.AuthenticationError, anthropic.CredentialsError),
        "The Claude API does not accept the sign-in. It may have run out",
    ),
    (
        (anthropic.NotFoundError, anthropic.PermissionDeniedError),
        "The Claude API does not offer this model to this account",
    ),
    (anthropic.RateLimitError, "The Claude API was asked too often in a short time"),
    (anthropic.InternalServerError, "The Claude API has a problem of its own right now"),
    (anthropic.APITimeoutError, "Claude took too long to answer"),
    (anthropic.APIConnectionError, "The Claude API cannot be reached"),
]
