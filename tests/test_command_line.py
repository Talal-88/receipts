"""python -m receipts.refunds, without starting another program."""

import pytest

from receipts import refunds


@pytest.fixture
def run(shop, database, capsys):
    def command(*arguments: str) -> tuple[int, str]:
        code = refunds.main(arguments, database)
        return code, capsys.readouterr().out

    return command


def test_prints_what_changed_and_the_receipt(run):
    code, printed = run("1042", "mariam@example.com", "Arrived broken", "--amount", "5")

    assert code == 0
    assert printed.startswith("Task 2: Refund order 1042\nDone\n")
    assert (
        "insert in refunds, row 3: amount_baisa 5000, order_id 1042, reason Arrived broken\n"
        in printed
    )
    assert printed.count("[x]") == 4


def test_a_refused_request_says_why_and_is_not_an_error(run):
    code, printed = run("1031", "mariam@example.com", "Arrived broken")

    assert code == 0
    assert printed == (
        "Task 2: Refund order 1031\nRefused\n  Order 1031 was placed more than 30 days ago\n"
    )


def test_a_failed_task_is_an_error(run, monkeypatch):
    monkeypatch.setattr(refunds, "issue_refund", lambda session, request: "Done!")

    code, printed = run("1042", "mariam@example.com", "Arrived broken")

    assert code == 1
    assert "\nFailed\n  Every planned change was made: no new row in refunds" in printed
    assert "Receipt" not in printed


@pytest.mark.parametrize(
    "arguments",
    [
        ("0", "mariam@example.com", "Arrived broken"),
        ("1042", "mariam@example.com", "  "),
        ("1042", "mariam@example.com", "Arrived broken", "--amount", "1.2345"),
        ("1042", "mariam@example.com", "Arrived broken", "--amount", "0"),
    ],
)
def test_nonsense_is_turned_away_before_it_becomes_a_task(run, arguments):
    with pytest.raises(SystemExit) as stopped:
        run(*arguments)

    assert stopped.value.code == 2


def test_a_missing_database_gives_a_message_and_not_a_traceback(database):
    elsewhere = database.model_copy(update={"db_name": "no_such_database"})

    with pytest.raises(SystemExit, match="The database cannot be used: .*no_such_database"):
        refunds.main(["1042", "mariam@example.com", "Arrived broken"], elsewhere)
