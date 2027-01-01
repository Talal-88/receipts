"""Amounts are stored as whole baisa and shown in rials: 1 OMR is 1000 baisa."""


def omr(baisa: int) -> str:
    """Write an amount the way people read it: 14900 is "14.900 OMR"."""
    return f"{baisa // 1000}.{baisa % 1000:03d} OMR"
