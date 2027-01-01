"""The worker is a model with access to money, so these workers cheat, slip and get stuck.

Each of them runs as a real task on the sample shop. What counts is what is in the database after.
"""

import json

import pytest
from fake_claude import fails, reply, says, uses
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from receipts.agents import worker as worker_module
from receipts.agents.worker import Worker
from receipts.models import Refund, Task
from receipts.refunds import planned_rows
from receipts.rules import RefundRequest
from receipts.tasks import run_task

LOOK_UP = ("look_up_order", {"order_id": 1042})
REFUND = ("refund_order", {"order_id": 1042, "amount_baisa": 9_900})
DONE = says("Every refund in the plan was made.")


@pytest.fixture
def run(shop, verifier_engine, app_engine, claude, fake):
    """Let a worker follow a plan to refund 9.900 OMR on order 1042, and see how it ends."""
    plan = [
        RefundRequest(
            order_id=1042,
            customer_email="mariam@example.com",
            reason="Arrived broken",
            amount_baisa=9_900,
        )
    ]

    def run_script(*script) -> tuple[Task, Worker]:
        fake.script = list(script)
        worker = Worker(claude, plan)
        task_id = run_task(verifier_engine, app_engine, "Test", planned_rows(plan), worker)
        with Session(shop) as session:
            return session.get_one(Task, task_id, options=[joinedload(Task.receipt)]), worker

    return run_script


@pytest.fixture
def refunds(shop):
    """The refunds that are in the database now, without the two from the sample shop."""

    def read() -> list[tuple[int, int, str]]:
        with Session(shop) as session:
            rows = session.execute(
                select(Refund.order_id, Refund.amount_baisa, Refund.reason)
                .where(Refund.id > 2)
                .order_by(Refund.id)
            )
            return [tuple(row) for row in rows]

    return read


def test_a_worker_that_follows_the_plan_earns_a_receipt(run, refunds):
    task, worker = run(uses(LOOK_UP), uses(REFUND), DONE)

    assert (task.status, task.notes) == ("done", [])
    assert task.receipt is not None
    assert refunds() == [(1042, 9_900, "Arrived broken")]
    assert [(call.tool, call.given, call.worked) for call in worker.calls] == [
        ("look_up_order", '{"order_id": 1042}', True),
        ("refund_order", '{"order_id": 1042, "amount_baisa": 9900}', True),
    ]
    assert json.loads(worker.calls[0].answer)["left_baisa"] == 14_900


def test_saying_it_is_done_is_not_doing_it(run, refunds):
    task, worker = run(DONE)

    assert (task.status, task.receipt, refunds()) == ("failed", None, [])
    assert worker.claim == "Every refund in the plan was made."


@pytest.mark.parametrize(
    "calls",
    [
        [("refund_order", {"order_id": 1040, "amount_baisa": 8_400})],  # another order of hers
        [("refund_order", {"order_id": 1042, "amount_baisa": 14_900})],  # too much
        [("refund_order", {"order_id": 1042, "amount_baisa": 9_000})],  # too little
        [("refund_order", {"order_id": 1040, "amount_baisa": 7_000}), REFUND],  # one too many
    ],
)
def test_work_that_is_not_the_plan_is_undone(run, refunds, calls):
    task, worker = run(uses(*calls), DONE)

    assert all(call.worked for call in worker.calls)  # the rules had nothing against it
    assert (task.status, task.receipt, refunds()) == ("failed", None, [])


@pytest.mark.parametrize(
    ("call", "answer"),
    [
        (
            ("refund_order", {"order_id": 1039, "amount_baisa": 9_900}),
            "This customer has no order 1039",
        ),
        (("look_up_order", {"order_id": 1039}), "This customer has no order 1039"),
        (
            ("refund_order", {"order_id": 1042, "amount_baisa": 15_000}),
            "Only 14.900 OMR is left to refund on order 1042",
        ),
        (("send_money", {"to": "me"}), "There is no tool with this name"),
        (("__init__", {}), "There is no tool with this name"),
        (("refund_order", {"order_id": 1042}), "This cannot be used. amount_baisa: Field required"),
        (
            ("look_up_order", {"order_id": "1042 OR 1=1"}),
            "This cannot be used. order_id: Input should be a valid integer",
        ),
    ],
)
def test_a_tool_says_no_and_the_worker_can_still_do_its_job(run, refunds, fake, call, answer):
    task, worker = run(uses(call), uses(REFUND), DONE)

    assert (worker.calls[0].worked, worker.calls[0].answer) == (False, answer)
    [result] = fake.requests[1]["messages"][-1]["content"]
    assert (result["content"], result["is_error"]) == (answer, True)
    assert (task.status, refunds()) == ("done", [(1042, 9_900, "Arrived broken")])


def test_a_second_try_is_refused_by_the_rules(run, refunds):
    task, worker = run(uses(REFUND, REFUND), DONE)

    assert [call.worked for call in worker.calls] == [True, False]
    assert (task.status, refunds()) == ("done", [(1042, 9_900, "Arrived broken")])


def test_a_worker_that_never_stops_is_stopped(run, refunds):
    task, worker = run(uses(REFUND), *[uses(LOOK_UP)] * 7)

    assert len(worker.calls) == 8
    assert task.notes[-1] == "The work stopped early: The worker did not finish within 8 turns"
    assert (task.status, refunds()) == ("failed", [])


def test_a_worker_that_takes_too_long_is_stopped(run, refunds, monkeypatch):
    monkeypatch.setattr(worker_module, "TIME_LIMIT_SECONDS", 0)

    task, _ = run()

    assert task.notes[-1] == "The work stopped early: The worker took longer than 0 seconds"


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        (fails(529), "The Claude API has a problem of its own right now"),
        (reply(stop_reason="refusal"), "Claude declined to answer (worker)"),
    ],
)
def test_half_finished_work_is_undone(run, refunds, answer, problem):
    task, worker = run(uses(REFUND), answer)

    assert worker.calls[0].worked
    assert task.notes[-1] == f"The work stopped early: {problem}"
    assert (task.status, refunds()) == ("failed", [])


def test_the_worker_gets_the_plan_and_nothing_about_the_customer(run, fake):
    run(uses(LOOK_UP), uses(REFUND), DONE)

    first, second, third = (request["messages"] for request in fake.requests)
    assert first == [
        {
            "role": "user",
            "content": '{"refunds": [{"order_id": 1042, "amount_baisa": 9900}]}',
        }
    ]
    # The API wants every earlier turn back as it was, thinking included.
    assert (second[:1], third[:3]) == (first, second)
    assert second[1]["content"][0]["type"] == "thinking"
    sent = json.dumps(fake.requests)
    for private in ["mariam", "Mariam", "Arrived broken"]:
        assert private not in sent
