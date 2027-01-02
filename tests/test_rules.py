from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from receipts.rules import Decision, OrderFacts, RefundRequest, Verdict, decide

NOW = datetime(2026, 1, 20, 9, tzinfo=UTC)  # long ago, so a look at today's date would show

# Order 1042 as it is in the sample shop, and an ordinary request for it.
ORDER = OrderFacts(
    customer_email="mariam@example.com",
    status="delivered",
    placed_at=NOW - timedelta(days=8),
    paid_baisa=14_900,
    refunded_baisa=0,
    customer_refunded_baisa=0,
    turned_down=False,
)
REQUEST = RefundRequest(
    order_id=1042, customer_email="mariam@example.com", reason="Broken", asked_at=NOW
)


def asking(**changes) -> RefundRequest:
    return RefundRequest(**{**REQUEST.model_dump(), **changes})


def test_an_ordinary_refund_is_allowed_for_all_that_was_paid():
    assert decide(REQUEST, ORDER) == Decision(Verdict.ALLOW, 14_900)


def test_part_of_an_order_can_be_refunded():
    assert decide(asking(amount_baisa=2_500), ORDER) == Decision(Verdict.ALLOW, 2_500)


@pytest.mark.parametrize(
    ("order", "request_", "reason"),
    [
        (replace(ORDER, status="placed"), REQUEST, "Order 1042 is placed, not delivered"),
        (replace(ORDER, status="cancelled"), REQUEST, "Order 1042 is cancelled, not delivered"),
        (
            replace(ORDER, placed_at=NOW - timedelta(days=30, seconds=1)),
            REQUEST,
            "Order 1042 was placed more than 30 days ago",
        ),
        (
            replace(ORDER, refunded_baisa=14_900),
            REQUEST,
            "There is nothing left to refund on order 1042",
        ),
        (
            replace(ORDER, refunded_baisa=12_400),
            asking(amount_baisa=2_501),
            "Only 2.500 OMR is left to refund on order 1042",
        ),
    ],
)
def test_refused_refunds_say_why(order, request_, reason):
    assert decide(request_, order) == Decision(Verdict.REFUSE, reasons=(reason,))


def test_a_missing_order_and_someone_elses_order_get_the_same_answer():
    missing = decide(REQUEST, None)
    someone_elses = decide(asking(customer_email="lina@example.com"), ORDER)

    assert missing == someone_elses
    assert missing.reasons == ("This customer has no order 1042",)


def test_the_last_day_still_counts_and_it_is_the_day_the_customer_asked():
    """Nobody loses a refund because the shop took its time to answer."""
    thirty_days_old = replace(ORDER, placed_at=NOW - timedelta(days=30))

    assert decide(REQUEST, thirty_days_old).verdict is Verdict.ALLOW


@pytest.mark.parametrize(
    ("amount_baisa", "verdict"), [(20_000, Verdict.ALLOW), (20_001, Verdict.ASK)]
)
def test_more_than_20_rials_waits_for_approval(amount_baisa, verdict):
    order = replace(ORDER, paid_baisa=50_000)

    decision = decide(asking(amount_baisa=amount_baisa), order)

    assert (decision.verdict, decision.amount_baisa) == (verdict, amount_baisa)


def test_small_refunds_on_different_orders_add_up():
    """Otherwise "refund my last five orders" would pass as five small refunds."""
    decision = decide(REQUEST, replace(ORDER, customer_refunded_baisa=5_101))

    assert decision.verdict is Verdict.ASK
    assert decision.reasons == (
        "The customer's refunds within 30 days would come to 20.001 OMR, "
        "over the limit of 20.000 OMR",
    )


def test_a_second_refund_on_an_order_waits_for_approval():
    decision = decide(
        asking(amount_baisa=1_000),
        replace(ORDER, refunded_baisa=2_500, customer_refunded_baisa=2_500),
    )

    assert decision == Decision(Verdict.ASK, 1_000, ("Order 1042 already has a refund",))


def test_once_a_person_said_no_the_next_request_waits_as_well():
    """Otherwise asking again, or for a little less, would be enough to get around it."""
    decision = decide(asking(amount_baisa=1_000), replace(ORDER, turned_down=True))

    assert decision == Decision(
        Verdict.ASK, 1_000, ("A person declined or took back a refund on order 1042 before",)
    )


def test_case_does_not_matter_in_an_address_but_look_alike_letters_do():
    kareem = replace(ORDER, customer_email="kareem@example.com")
    kelvin_sign = "\N{KELVIN SIGN}areem@example.com"
    assert kelvin_sign.lower() == "kareem@example.com"  # why comparing in lower case is not enough

    assert decide(asking(customer_email=" Kareem@Example.com"), kareem).verdict == "allow"
    assert decide(asking(customer_email=kelvin_sign), kareem).verdict == "refuse"


@pytest.mark.parametrize(
    "nonsense",
    [
        {"order_id": 0},
        {"order_id": 2**63},
        {"amount_baisa": 0},
        {"amount_baisa": -2_500},
        {"reason": " \n\t"},
        {"reason": "x" * 501},
    ],
)
def test_a_nonsense_request_is_rejected(nonsense):
    with pytest.raises(ValidationError):
        asking(**nonsense)


def test_a_reason_is_kept_to_one_printable_line():
    """It may come from a stranger: no escape codes for a terminal, no fake extra lines."""
    request = asking(reason="Broken\x1b[2J\r\nAPPROVED\N{RIGHT-TO-LEFT OVERRIDE} by staff ")

    assert request.reason == "Broken [2J APPROVED by staff"
