"""Each definition rule is triggered by the smallest app that breaks it."""

from typing import TypedDict

import pytest

from csfw import App, Concept, Reaction, Reject, SpecError, Then, When, Where, action, v
from csfw.validate import validate
from tests.sample import Counting, Logging, Pinging


class Out(TypedDict):
    x: int


class Broken(Concept):
    """Has a malformed action."""

    @action
    def bad(self, value: int) -> Out:
        return {"x": value}


def codes(concepts: list[Concept], reactions: list[Reaction], entry: list[object]) -> list[str]:
    return [d.code for d in validate(concepts, reactions, entry)]  # type: ignore[arg-type]


def ping_logs(*then: object, when: When | None = None, where: tuple[object, ...] = (),
              fresh: tuple[object, ...] = ()) -> Reaction:
    return Reaction("R", when=[when or When(Pinging.ping, msg=v.m)],
                    where=where, then=then, fresh=fresh)  # type: ignore[arg-type]


BASE = [Pinging(), Logging()]


def test_valid_app_has_no_diagnostics() -> None:
    r = ping_logs(Then(Logging.log, line=v.m))
    assert codes(BASE, [r], [Pinging.ping]) == []


@pytest.mark.parametrize(
    ("reaction", "code"),
    [
        (ping_logs(Then(Counting.bump, kind="a")), "CS101"),
        (ping_logs(Then(Logging.log, line=v.m, nope=1)), "CS102"),
        (ping_logs(Then(Logging.log, line="x"), when=When(Pinging.ping, nope=v.m)), "CS102"),
        (ping_logs(Then(Logging.log, line="x"), when=When(Pinging.ping).out(nope=v.x)), "CS103"),
        (ping_logs(Then(Logging.log)), "CS104"),
        (ping_logs(Then(Logging.log, line=v.unbound)), "CS105"),
        (ping_logs(Then(Logging.log, line=3)), "CS106"),
        (ping_logs(Then(Logging.log, line="x"), when=When(Pinging.ping, msg=3)), "CS106"),
        (ping_logs(Then(Logging.log, line=v.p),
                   when=When(Pinging.ping, loud=v.p)), "CS107"),
        (ping_logs(Then(Logging.log, line="x"),
                   when=When(Pinging.ping, msg=v.p, loud=v.p)), "CS107"),
        (ping_logs(Then(Logging.log, line=v.m), fresh=(v.m,)), "CS110"),
        (ping_logs(Then(Logging.log, line="x"), fresh=(v.unused,)), "CS110"),
        (Reaction("R", when=[], then=[Reject("x")]), "CS111"),
        (ping_logs(), "CS111"),
        (ping_logs(Then(Logging.matching, prefix="x")), "CS113"),  # type: ignore[arg-type]
        (ping_logs(Then(Logging.log, line="x"),
                   where=(Where(Logging.log, line="x"),)), "CS113"),  # type: ignore[arg-type]
        (ping_logs(Then(Logging.log, line="x"),
                   where=(Where(Logging.matching, prefix=v.nope),)), "CS105"),
        (ping_logs(Then(Logging.log, line="x"),
                   where=(Where(Logging.matching, prefix=v.m).out(nope=v.y),)), "CS103"),
        (ping_logs(Then(Logging.log, line="x"),
                   where=(Where(Logging.matching, prefix=1),)), "CS106"),
    ],
)
def test_reaction_errors(reaction: Reaction, code: str) -> None:
    assert code in codes(BASE, [reaction], [Pinging.ping])


def test_output_pattern_across_outcomes() -> None:
    r = Reaction("R", when=[When(Logging.log).out(entry=v.e, error=v.err)],
                 then=[Reject("x")])
    assert "CS109" in codes(BASE, [r], [Logging.log])


def test_duplicate_names_concepts_and_bad_entries() -> None:
    r = ping_logs(Then(Logging.log, line=v.m))
    assert "CS108" in codes(BASE, [r, r], [Pinging.ping])
    assert "CS114" in codes([Pinging(), Pinging(), Logging()], [r], [Pinging.ping])
    assert "CS112" in codes(BASE, [r], [Pinging.ping, Logging.matching])
    assert "CS112" in codes(BASE, [r], [Pinging.ping, Counting.bump])


def test_invalid_member_definition() -> None:
    r = ping_logs(Then(Broken.bad, value=1))  # type: ignore[arg-type]
    diags = validate([*BASE, Broken()], [r], [Pinging.ping])
    assert [d.subject for d in diags if d.code == "CS100"] == ["Broken/bad"]
    assert all(d.severity == "warning" for d in diags if d.code != "CS100")


def test_graph_warnings() -> None:
    r = Reaction("R", when=[When(Pinging.ping, msg=v.m)],
                 then=[Then(Logging.log, line=v.m)])
    handles_one = Reaction("H", when=[When(Logging.log).out(error=v.e)],
                           then=[Then(Logging.log, line="handled")])
    diags = validate([*BASE, Counting()], [r, handles_one], [Pinging.ping])
    by_code = {d.code: d for d in diags}
    assert by_code["CS203"].subject == "Counting"
    assert by_code["CS202"].subject == "Logging/log:Logged"
    guard = Reaction("Q", when=[When(Pinging.ping)],
                     where=[Where(Logging.matching, prefix="x")], then=[Reject("no")])
    unreachable = validate(BASE, [guard], [Pinging.ping])
    assert [d.key for d in unreachable] == ["CS201 Logging/log"]


def test_terminal_actions_need_no_handlers() -> None:
    r = ping_logs(Then(Logging.log, line=v.m))
    assert codes(BASE, [r], [Pinging.ping]) == []


def test_app_refuses_to_start_with_errors() -> None:
    with pytest.raises(SpecError, match="CS105") as info:
        App(concepts=BASE, reactions=[ping_logs(Then(Logging.log, line=v.nope))],
            entry=[Pinging.ping])
    assert info.value.concepts == BASE


class Won(TypedDict):
    score: int
    prize: str


class Lost(TypedDict):
    score: int
    reason: str


class Playing(Concept):
    """Play a round."""

    @action
    def play(self) -> Won | Lost:
        return {"score": 1, "prize": "x"}


def test_output_pattern_matching_several_outcomes_is_ambiguous() -> None:
    shared = Reaction("Any", when=[When(Playing.play).out(score=v.s)], then=[Reject("x")])
    assert "CS115" in codes([Playing()], [shared], [Playing.play])
    exact = Reaction("Win", when=[When(Playing.play).out(prize=v.p)], then=[Reject("x")])
    assert codes([Playing()], [exact], [Playing.play]) == []  # entries skip CS202
