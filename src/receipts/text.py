"""Text from outside, before it is shown to a person or sent to an agent."""


def visible(text: str) -> str:
    """Leave out what nobody would see: it can hide instructions, or take over a terminal."""
    return "".join(c if c.isprintable() or c == "\n" else " " if c.isspace() else "" for c in text)
