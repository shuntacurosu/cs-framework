from typing import TypedDict

import pytest

from csfw import Concept, ContractViolation, DefinitionError, InvariantViolation, action, query
from tests.sample import Logging, Pinging


class Out(TypedDict):
    x: int


class Same(TypedDict):
    x: int


class Broken(Concept):
    """Members declared wrongly, one per way of getting it wrong."""

    @action
    def positional(self, value: int) -> Out:
        return {"x": value}

    @action
    def unannotated(self, *, value) -> Out:  # type: ignore[no-untyped-def]
        return {"x": value}

    @action
    def no_return(self, *, value: int):  # type: ignore[no-untyped-def]
        return {"x": value}

    @action
    def not_typeddict(self, *, value: int) -> int:
        return value

    @action
    def ambiguous(self, *, value: int) -> Out | Same:
        return {"x": value}

    @query
    def bad_query(self) -> Out:
        return {"x": 1}

    @action
    def unresolvable(self, *, value: "Missing") -> Out:  # type: ignore[name-defined]  # noqa: F821
        return {"x": 1}


@pytest.mark.parametrize(
    ("member", "message"),
    [
        (Broken.positional, "keyword-only"),
        (Broken.unannotated, "type annotation"),
        (Broken.no_return, "missing return annotation"),
        (Broken.not_typeddict, "not a TypedDict"),
        (Broken.ambiguous, "cannot tell them apart"),
        (Broken.bad_query, "queries return rows"),
        (Broken.unresolvable, "cannot resolve annotations"),
    ],
)
def test_definition_errors(member: object, message: str) -> None:
    with pytest.raises(DefinitionError, match=message):
        _ = member.signature  # type: ignore[attr-defined]


def test_member_reference_and_repr() -> None:
    assert Pinging.ping.id == "Pinging/ping"
    assert repr(Pinging.ping) == "<action Pinging/ping>"
    assert set(Logging.csfw_actions()) == {"log"}
    assert set(Logging.csfw_queries()) == {"matching", "count"}
    assert set(Logging.csfw_invariants()) == {"nothing_forbidden"}


def test_direct_call_checks_the_contract() -> None:
    log = Logging()
    assert log.log(line="hi") == {"entry": 1}
    assert log.log(line="bad") == {"error": "bad line"}
    with pytest.raises(ContractViolation, match="keyword only"):
        log.log("hi")
    with pytest.raises(ContractViolation, match="unknown inputs"):
        log.log(line="hi", extra=1)
    with pytest.raises(ContractViolation, match="missing required input"):
        log.log()
    with pytest.raises(ContractViolation, match="expected str"):
        log.log(line=3)
    with pytest.raises(ContractViolation, match="matches no declared outcome"):
        log.log(line="wrong-shape")


def test_defaults_are_applied() -> None:
    assert Pinging.ping.bind({"msg": "m"}) == {"msg": "m", "loud": False}


def test_invariant_checked_after_action() -> None:
    log = Logging()
    with pytest.raises(InvariantViolation, match="nothing_forbidden does not hold"):
        log.log(line="forbidden")


def test_outputs_and_inputs_are_copied() -> None:
    class Keep(TypedDict):
        items: list[int]

    class Keeper(Concept):
        """Keep a list."""

        def __init__(self) -> None:
            self.items: list[int] = []

        @action
        def put(self, *, items: list[int]) -> Keep:
            self.items = items
            return {"items": self.items}

    keeper = Keeper()
    given = [1]
    out = keeper.put(items=given)
    given.append(2)
    out["items"].append(3)
    assert keeper.items == [1]


def test_query_must_not_mutate() -> None:
    class Row(TypedDict):
        n: int

    class Sneaky(Concept):
        """Mutate on read."""

        def __init__(self) -> None:
            self.n = 0

        @query
        def peek(self) -> list[Row]:
            self.n += 1
            return [{"n": self.n}]

        @query
        def not_a_list(self) -> list[Row]:
            return {"n": 1}  # type: ignore[return-value]

        @query
        def bad_row(self) -> list[Row]:
            return [{"n": "x"}]  # type: ignore[list-item]

    s = Sneaky()
    with pytest.raises(ContractViolation, match="query changed concept state"):
        s.peek()
    with pytest.raises(ContractViolation, match="must return a list"):
        s.not_a_list()
    with pytest.raises(ContractViolation, match="row 0"):
        s.bad_row()


def test_action_returning_none_has_empty_outcome() -> None:
    class Quiet(Concept):
        """Do nothing visible."""

        @action
        def hush(self) -> None:
            return None

    assert Quiet().hush() == {}
    assert Quiet.hush.signature.outcomes[0].name == "Done"
