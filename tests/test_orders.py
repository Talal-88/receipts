import pytest
from sqlalchemy.orm import Session

from receipts.models import Refund, RefundCancellation
from receipts.tasks import use_task


def test_shows_an_order_with_amounts_in_baisa(client):
    order = client.get("/api/orders/1042").json()

    assert (order["customer"], order["status"]) == ("Mariam Said", "delivered")
    assert order["currency"] == "OMR"
    assert order["total_baisa"] == order["paid_baisa"] == 14_900  # 14.900 OMR
    assert order["refunded_baisa"] == 0


def test_history_holds_only_this_order(client):
    history = client.get("/api/orders/1042").json()["history"]

    assert sorted(change["table"] for change in history) == [
        "order_items",
        "order_items",
        "orders",
        "payments",
    ]
    assert {change["task"] for change in history} == {"Add the made-up shop"}


def test_history_shows_what_a_later_task_changed(client, app_engine, task_id):
    with Session(app_engine) as session, session.begin():
        use_task(session, task_id)
        session.add(Refund(order_id=1042, amount_baisa=14_900, reason="Arrived broken"))

    order = client.get("/api/orders/1042").json()

    assert order["refunded_baisa"] == 14_900
    latest = order["history"][-1]
    assert (latest["task"], latest["table"]) == ("Test task", "refunds")
    assert (latest["operation"], latest["before"]) == ("insert", None)
    assert latest["after"]["amount_baisa"] == 14_900


def test_a_cancelled_refund_stays_in_the_history_but_does_not_count(client, app_engine, task_id):
    with Session(app_engine) as session, session.begin():
        use_task(session, task_id)
        refund = Refund(order_id=1042, amount_baisa=14_900, reason="Arrived broken")
        session.add(RefundCancellation(refund=refund))

    order = client.get("/api/orders/1042").json()
    another = client.get("/api/orders/1040").json()

    assert order["refunded_baisa"] == 0
    tables = [change["table"] for change in order["history"]]
    assert tables[-2:] == ["refunds", "refund_cancellations"]
    assert "refund_cancellations" not in [change["table"] for change in another["history"]]


def test_unknown_order_is_not_found(client):
    response = client.get("/api/orders/9999")

    assert response.status_code == 404
    assert response.json() == {"detail": "There is no order 9999"}


@pytest.mark.parametrize("number", ["99999999999999999999", "0", "abc"])
def test_nonsense_order_numbers_are_rejected(client, number):
    assert client.get(f"/api/orders/{number}").status_code == 422
