import os
from typing import Annotated, Literal

import httpx2
import pytest
from fake_claude import fails, fills_in, reply, says, uses
from pydantic import BaseModel, Field

from receipts.agents.claude import Claude, ClaudeUnavailable, NoUsableAnswer, connect
from receipts.config import Settings

QUESTION = [{"role": "user", "content": "How many mugs are broken?"}]
TOOL = {"name": "count", "description": "Count.", "input_schema": {"type": "object"}}


class Count(BaseModel):
    what: Literal["mug", "kettle"]
    how_many: Annotated[int, Field(ge=0)]


@pytest.fixture
def signed_out(monkeypatch, tmp_path):
    """Hide the sign-in of whoever runs the tests, wherever the SDK might find one."""
    for name in list(os.environ):
        if name.startswith("ANTHROPIC_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("APPDATA", str(tmp_path))  # on Windows
    monkeypatch.setenv("HOME", str(tmp_path))  # everywhere else


def test_a_form_comes_back_filled_in(claude, fake):
    fake.script = [fills_in(what="mug", how_many=2)]

    assert claude.fill_in("counter", Count, "Count.", QUESTION) == Count(what="mug", how_many=2)

    [request] = fake.requests
    assert request["model"] == "claude-haiku-5-5"
    assert request["system"] == "Count."
    assert request["messages"] == QUESTION
    assert request["max_tokens"] == 4_000
    assert request["output_config"]["effort"] == "low"
    schema = request["output_config"]["format"]["schema"]
    assert schema["properties"]["what"]["enum"] == ["mug", "kettle"]
    assert schema["additionalProperties"] is False
    assert "tools" not in request


def test_tools_in_the_messages_cannot_be_used_while_filling_in_a_form(claude, fake):
    fake.script = [fills_in(what="mug", how_many=2)]

    claude.fill_in("counter", Count, "Count.", QUESTION, tools=[TOOL])

    assert fake.requests[0]["tools"] == [TOOL]
    assert fake.requests[0]["tool_choice"] == {"type": "none"}


def test_an_agent_with_tools_can_ask_for_one_or_stop(claude, fake):
    fake.script = [uses(("count", {})), says("Two are broken.")]

    asks = claude.next_turn("counter", "Count.", QUESTION, [TOOL])
    stops = claude.next_turn("counter", "Count.", QUESTION, [TOOL])

    assert [asks.stop_reason, stops.stop_reason] == ["tool_use", "end_turn"]


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        (reply(stop_reason="refusal"), "Claude declined to answer (counter)"),
        (says('{"what": "mug", ', stop_reason="max_tokens"), "Claude was cut off (counter)"),
        (
            # Complete as it looks, the API says it does not follow the form.
            says('{"what": "mug", "how_many": 2}', stop_reason="schema_enforcement_failed"),
            "Claude did not finish its answer (counter)",
        ),
        (uses(("count", {})), "Claude did not finish its answer (counter)"),
        (says("Sure! Two mugs."), "Claude's answer was not in the agreed form (counter)"),
        (reply(), "Claude's answer was not in the agreed form (counter)"),
        # Right for the API, which does not check such limits, but not for us.
        (fills_in(what="mug", how_many=-1), "Claude's answer was not in the agreed form (counter)"),
    ],
)
def test_an_answer_that_cannot_be_used_is_refused_but_still_counted(claude, fake, answer, problem):
    fake.script = [answer]

    with pytest.raises(NoUsableAnswer) as stopped:
        claude.fill_in("counter", Count, "Count.", QUESTION)

    assert str(stopped.value) == problem
    assert claude.tokens["counter"].output == 20


def test_an_agent_that_is_cut_off_does_not_get_its_tools(claude, fake):
    """Half an answer could be half a tool call, with an order number that lost its last digit."""
    fake.script = [reply(stop_reason="max_tokens")]

    with pytest.raises(NoUsableAnswer, match="cut off"):
        claude.next_turn("counter", "Count.", QUESTION, [TOOL])


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        (fails(401, "authentication_error"), "does not accept the sign-in"),
        (
            fails(400, "invalid_request_error", "Your credit balance is too low to access it."),
            "no credit left",
        ),
        (fails(402, "billing_error"), "no credit left"),
        # The limit that the owner of the account has set, and the one that Anthropic has.
        (
            fails(400, "invalid_request_error", "You have reached your specified API usage limits"),
            "reached its spending limit",
        ),
        (
            fails(429, "rate_limit_error", "You have reached your API usage limits: no more"),
            "reached its spending limit",
        ),
        (fails(403, "permission_error"), "does not offer this model"),
        (fails(404, "not_found_error"), "does not offer this model"),
        (fails(429, "rate_limit_error"), "asked too often"),
        (fails(529, "overloaded_error"), "a problem of its own"),
        (fails(400, "invalid_request_error"), r"refused the request \(BadRequestError\)"),
        (httpx2.ConnectError("no route"), "cannot be reached"),
        (httpx2.ReadTimeout("slow"), "took too long"),
    ],
)
def test_a_problem_with_the_api_is_explained(claude, fake, answer, problem):
    fake.script = [answer]

    with pytest.raises(ClaudeUnavailable, match=problem):
        claude.fill_in("counter", Count, "Count.", QUESTION)


def test_tokens_are_counted_for_each_agent(claude, fake):
    fake.script = [fills_in(what="mug", how_many=2)] * 3

    for agent in ["counter", "counter", "checker"]:
        claude.fill_in(agent, Count, "Count.", QUESTION)

    assert (claude.tokens["counter"].input, claude.tokens["counter"].output) == (200, 40)
    assert (claude.tokens["checker"].input, claude.tokens["checker"].output) == (100, 20)


def test_a_key_in_the_settings_file_is_used(signed_out, tmp_path):
    """The SDK does not read .env, so it would not find the key by itself."""
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-made-up\n")
    settings = Settings(_env_file=tmp_path / ".env")

    claude = connect(settings)

    assert isinstance(claude, Claude)
    assert claude.client.api_key == "sk-made-up"
    assert claude.client.timeout == 60
    assert "sk-made-up" not in f"{settings!r} {claude.client!r}"


def test_without_a_sign_in_nothing_is_sent(signed_out):
    with pytest.raises(ClaudeUnavailable, match="no sign-in"):
        connect(Settings(_env_file=None))


def test_a_sign_in_that_cannot_be_read_is_explained(signed_out, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_PROFILE", "missing")

    with pytest.raises(ClaudeUnavailable, match="does not accept the sign-in"):
        connect(Settings(_env_file=None))
