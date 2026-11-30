from typing import TypedDict

from csfw import App, Concept, Invariant, Reaction, Then, When, action, v
from csfw.explore import ExploreConfig, explore
from tests.sample import Counting, Logging, Pinging


class Issued(TypedDict):
    token: str


class Unknown(TypedDict):
    error: str


class Tokens(Concept):
    """Issue tokens that can be redeemed once (with a planted double-redeem crash)."""

    def __init__(self) -> None:
        self.open: set[str] = set()
        self.used: set[str] = set()

    @action
    def issue(self) -> Issued:
        token = f"t{len(self.open) + len(self.used) + 1}"
        self.open.add(token)
        return {"token": token}

    @action
    def redeem(self, *, token: str) -> Issued | Unknown:
        if token in self.used:
            raise KeyError(token)  # the bug: should be an Unknown outcome
        if token not in self.open:
            return {"error": "unknown token"}
        self.open.remove(token)
        self.used.add(token)
        return {"token": token}


def tokens_app() -> App:
    return App(concepts=[Tokens()], reactions=[], entry=[Tokens.issue, Tokens.redeem])


def logging_app(*reactions: Reaction, invariants: tuple[Invariant, ...] = ()) -> App:
    return App(concepts=[Pinging(), Logging(), Counting()],
               reactions=[Reaction("LogPing", when=[When(Pinging.ping, msg=v.m)],
                                   then=[Then(Logging.log, line=v.m)]), *reactions],
               entry=[Pinging.ping, Counting.bump], invariants=invariants)


def test_finds_shortest_counterexample_through_harvested_ids() -> None:
    result = explore(tokens_app, ExploreConfig(depth=3))
    (crash,) = result.diagnostics
    assert (crash.code, crash.subject) == ("CS401", "Tokens/redeem:KeyError")
    steps = [line.strip() for line in crash.trace if line.strip()[:2] in ("1.", "2.", "3.")]
    assert steps == [
        "1. app.invoke(Tokens.issue, )",
        "2. app.invoke(Tokens.redeem, token='t1')",
        "3. app.invoke(Tokens.redeem, token='t1')",
    ]


def test_depth_bounds_the_search() -> None:
    assert explore(tokens_app, ExploreConfig(depth=2)).diagnostics == []


def domains(*values: str) -> ExploreConfig:
    return ExploreConfig(depth=2, domains={"Pinging/ping.msg": list(values)})


def test_reports_each_kind_of_bug_once() -> None:
    result = explore(logging_app, domains("ok", "boom", "wrong-shape", "forbidden"))
    assert {d.code for d in result.diagnostics} == {"CS401", "CS402", "CS403"}
    assert result.fired == {"LogPing"}


def test_application_invariant_needs_two_steps() -> None:
    one_line = Invariant("one_line", lambda q: q(Logging.count)[0]["entry"] <= 1)
    result = explore(lambda: logging_app(invariants=(one_line,)), domains("x"))
    (diag,) = result.diagnostics
    assert diag.code == "CS404" and diag.subject == "one_line"
    assert sum(1 for line in diag.trace if "app.invoke(" in line) == 2


def test_runaway_and_never_fired() -> None:
    loop = Reaction("Loop", when=[When(Logging.log, line="loop")],
                    then=[Then(Logging.log, line="loop")])
    never = Reaction("Never", when=[When(Logging.log, line="never")],
                     then=[Then(Counting.bump, kind="a")])
    result = explore(lambda: logging_app(loop, never), domains("x", "loop"))
    assert {(d.code, d.subject) for d in result.diagnostics} == {
        ("CS405", "Pinging/ping"), ("CS406", "Never")}


def test_reaction_patterns_guide_inputs() -> None:
    """Without guidance msg would only take '', 'a', 'b'; the when literal adds 'magic'."""
    magic = Reaction("Magic", when=[When(Pinging.ping, msg="magic")],
                     then=[Then(Counting.bump, kind="b")])
    result = explore(lambda: logging_app(magic), ExploreConfig(depth=1))
    assert "Magic" in result.fired


def test_state_limit_and_skipped_entries() -> None:
    class Weird(Concept):
        """Takes an input explore cannot generate."""

        @action
        def odd(self, *, thing: object) -> Issued:
            return {"token": "x"}

    def app() -> App:
        return App(concepts=[Weird(), Counting()], reactions=[],
                   entry=[Weird.odd, Counting.bump])

    result = explore(app, ExploreConfig(depth=4, max_states=3))
    assert result.truncated and result.skipped == ["Weird/odd"]
    assert "state limit reached" in result.summary() and "Weird/odd" in result.summary()
