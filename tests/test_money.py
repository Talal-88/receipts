import pytest

from receipts.money import omr, to_baisa


@pytest.mark.parametrize(
    ("written", "baisa"), [("14.9", 14_900), ("14.900", 14_900), ("5", 5_000), ("0.001", 1)]
)
def test_amounts_are_read_exactly(written, baisa):
    assert to_baisa(written) == baisa


@pytest.mark.parametrize("written", ["1.2345", "-5", "1e3", "5,000", "5 OMR", "5\n", "\u0665", ""])
def test_anything_unclear_is_not_an_amount(written):
    with pytest.raises(ValueError, match="is not an amount in OMR"):
        to_baisa(written)


def test_amounts_are_shown_in_rials():
    assert [omr(14_900), omr(5), omr(0)] == ["14.900 OMR", "0.005 OMR", "0.000 OMR"]
