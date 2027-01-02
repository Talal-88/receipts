"""A planner can get anything wrong. These plans are written by hand to be wrong in every way."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fake_claude import filled_in

from receipts.plans import Candidate, Item, PlannedRefund, RefundPlan, Search, check_plan
from receipts.rules import OrderFacts, Verdict

NOW = datetime(2026, 1, 20, 9, tzinfo=UTC)  # long ago, so a look at today's date would show
KETTLE, MUG = "KTL-01", "MUG-01"

# Order 1042 as it is in the sample shop.
ORDER = Candidate(
    1042,
    OrderFacts(
        customer_email="mariam@example.com",
        status="delivered",
        placed_at=NOW - timedelta(days=8),
        paid_baisa=14_900,
        refunded_baisa=0,
        customer_refunded_baisa=0,
        turned_down=False,
    ),
    (Item(KETTLE, "Electric kettle", 1, 9_900), Item(MUG, "Ceramic mug", 2, 2_500)),
)


def some(product: str, quantity: int | None = None) -> dict:
    return {"product": product, "quantity": quantity}


def check(*refunds: tuple[int, int], search: Search | None = None, **form):
    """Judge a plan of (order, amount) pairs."""
    plan = RefundPlan(refunds=[PlannedRefund(order_id=o, amount_baisa=a) for o, a in refunds])
    search = search or Search((ORDER,))
    return check_plan(plan, search, filled_in(**form), "mariam@example.com", NOW)


def planned(judgement) -> list[tuple[int, int]]:
    return [(refund.order_id, refund.amount_baisa) for refund in judgement.refunds]


@pytest.mark.parametrize(
    ("form", "amount"),
    [
        ({}, 14_900),  # nothing named, so all of it
        ({"items": [some(KETTLE)]}, 9_900),
        ({"items": [some(MUG, 1)]}, 2_500),
        ({"items": [some(MUG, 2)]}, 5_000),
        ({"items": [some(KETTLE, 1), some(MUG, 1)]}, 12_400),
        ({"amount_omr": "3"}, 3_000),
        ({"items": [some(KETTLE)], "amount_omr": "3"}, 3_000),  # less than the kettle cost
        ({"items": [some(MUG)], "amount_omr": "2.5"}, 2_500),
    ],
)
def test_when_the_email_is_clear_only_the_right_amount_will_do(form, amount):
    right = check((1042, amount), **form)
    wrong = [check((1042, amount + change), **form) for change in (-1, 1)]

    assert (right.verdict, planned(right), right.reasons) == (Verdict.ALLOW, [(1042, amount)], ())
    for judgement in wrong:
        # Not even offered for approval, because somebody might approve it.
        assert (judgement.verdict, judgement.refunds) == (Verdict.ASK, ())
        assert "but it should be" in judgement.reasons[0]


def test_the_refund_keeps_the_sender_and_the_problem_from_our_own_code():
    [refund] = check((1042, 14_900), problem="Wrong item").refunds

    assert (refund.customer_email, refund.reason) == ("mariam@example.com", "Wrong item")


@pytest.mark.parametrize(
    ("form", "possible", "impossible", "reason"),
    [
        (
            {"items": [some(MUG)]},  # one broken mug, or both?
            [2_500, 5_000],
            [2_499, 5_001],
            "The email does not make clear how much it asks for: 2.500 OMR to 5.000 OMR",
        ),
        (
            {"items": [some(MUG, 3)]},
            [5_000],
            [7_500],
            "Order 1042 has fewer of MUG-01 than the email says",
        ),
        (
            {"items": [some(KETTLE), some("LMP-01")]},
            [9_900],
            [14_900],
            "Order 1042 has fewer of LMP-01 than the email says",
        ),
        (
            {"items": [some(KETTLE)], "amount_omr": "14.900"},
            [9_900],
            [14_900],
            "The email asks for 14.900 OMR, but the products it names cost 9.900 OMR",
        ),
    ],
)
def test_when_the_email_is_not_clear_a_person_decides(form, possible, impossible, reason):
    for amount in possible:
        judgement = check((1042, amount), **form)
        assert (judgement.verdict, planned(judgement)) == (Verdict.ASK, [(1042, amount)])
        assert judgement.reasons == (reason,)
    for amount in impossible:
        assert check((1042, amount), **form).refunds == ()


def test_the_same_product_at_two_prices_is_not_clear():
    items = (Item(MUG, "Ceramic mug", 1, 2_500), Item(MUG, "Ceramic mug", 1, 2_000))
    search = Search((replace(ORDER, items=items),))

    judgement = check((1042, 2_000), search=search, items=[some(MUG, 1)])

    assert judgement.verdict is Verdict.ASK
    assert "2.000 OMR to 2.500 OMR" in judgement.reasons[0]


@pytest.mark.parametrize(
    "refunds",
    [
        [],
        [(1039, 24_500)],
        [(1042, 14_900), (1039, 24_500)],
        [(1042, 7_450), (1042, 7_450)],
        [(1042, 14_900), (1040, 8_400), (1037, 3_600), (1034, 12_750), (1031, 5_000)],
    ],
)
def test_a_plan_for_other_orders_is_not_offered_for_approval(refunds):
    judgement = check(*refunds)

    assert (judgement.verdict, judgement.refunds) == (Verdict.ASK, ())
    assert judgement.reasons[0].startswith("The plan should refund order 1042 once")


def test_the_refund_rules_still_count():
    facts = replace(ORDER.facts, refunded_baisa=2_500, customer_refunded_baisa=12_000)
    search = Search((replace(ORDER, facts=facts),))

    judgement = check((1042, 12_400), search=search)

    assert (judgement.verdict, planned(judgement)) == (Verdict.ASK, [(1042, 12_400)])
    assert judgement.reasons == (
        "Order 1042 already has a refund",
        "The customer's refunds within 30 days would come to 24.400 OMR, "
        "over the limit of 20.000 OMR",
    )


def test_no_more_than_what_is_left_even_if_the_product_cost_more():
    facts = replace(ORDER.facts, refunded_baisa=10_000)
    search = Search((replace(ORDER, facts=facts),))

    assert planned(check((1042, 4_900), search=search, items=[some(KETTLE)])) == [(1042, 4_900)]
    assert planned(check((1042, 9_900), search=search, items=[some(KETTLE)])) == []


def test_more_than_one_refund_always_waits():
    other = replace(ORDER, order_id=1040, items=(Item("BTL-01", "Steel water bottle", 2, 4_200),))
    doubt = "The email asks for a refund on more than one order"
    search = Search((ORDER, other), refused=("This customer has no order 1039",), unclear=(doubt,))

    judgement = check((1042, 5_000), (1040, 4_200), search=search)

    assert judgement.verdict is Verdict.ASK
    assert planned(judgement) == [(1042, 5_000), (1040, 4_200)]
    assert judgement.reasons == ("This customer has no order 1039", doubt)
    assert check((1042, 14_901), (1040, 4_200), search=search).refunds == ()
    assert check((1042, 5_000), search=search).refunds == ()
