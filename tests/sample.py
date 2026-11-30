"""Small concepts shared by the framework tests."""

from typing import Literal, TypedDict

from csfw import Concept, action, invariant, query


class Pinged(TypedDict):
    ping: str


class Pinging(Concept):
    """Receive pings from outside."""

    def __init__(self) -> None:
        self.count = 0

    @action
    def ping(self, *, msg: str, loud: bool = False) -> Pinged:
        self.count += 1
        return {"ping": f"p{self.count}"}


class Logged(TypedDict):
    entry: int


class Failed(TypedDict):
    error: str


class Line(TypedDict):
    line: str


class Logging(Concept):
    """Keep an append-only list of lines."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    @action
    def log(self, *, line: str) -> Logged | Failed:
        if line == "bad":
            return {"error": "bad line"}
        if line == "boom":
            raise RuntimeError("boom")
        if line == "wrong-shape":
            return {"entry": "not an int"}  # type: ignore[return-value]
        self.lines.append(line)
        return {"entry": len(self.lines)}

    @query
    def matching(self, *, prefix: str) -> list[Line]:
        return [{"line": x} for x in self.lines if x.startswith(prefix)]

    @query
    def count(self) -> list[Logged]:
        return [{"entry": len(self.lines)}]

    @invariant
    def nothing_forbidden(self) -> bool:
        """The word 'forbidden' is never logged."""
        return "forbidden" not in self.lines


class Counted(TypedDict):
    total: int


class Counting(Concept):
    """Count events by kind."""

    def __init__(self) -> None:
        self.totals: dict[str, int] = {}

    @action
    def bump(self, *, kind: Literal["a", "b"], by: int = 1) -> Counted:
        self.totals[kind] = self.totals.get(kind, 0) + by
        return {"total": self.totals[kind]}

    @query
    def total(self, *, kind: str) -> list[Counted]:
        return [{"total": self.totals.get(kind, 0)}]
