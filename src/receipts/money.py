"""Amounts are stored as whole baisa and shown in rials: 1 OMR is 1000 baisa."""

import re


def omr(baisa: int) -> str:
    """Write an amount the way people read it: 14900 is "14.900 OMR"."""
    return f"{baisa // 1000}.{baisa % 1000:03d} OMR"


def to_baisa(amount: str) -> int:
    """Read an amount in OMR, such as "14.9". Refuses anything that would have to be rounded."""
    if not re.fullmatch(r"[0-9]{1,12}(\.[0-9]{1,3})?", amount):
        raise ValueError(f"{amount!r} is not an amount in OMR, such as 14.900")
    rials, _, rest = amount.partition(".")
    return int(rials) * 1000 + int(rest.ljust(3, "0"))
