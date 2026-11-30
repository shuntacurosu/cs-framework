"""Execution semantics: provenance, determinism, joins, fan-out, transactions."""

import pytest

from csfw import (
    App,
    AppInvariantError,
    ConceptInvariantError,
    ContractError,
    ContractViolation,
    CrashError,
    Invariant,
    Reaction,
    Reject,
    RunawayError,
    Then,
    When,
    Where,
    v,
)
from tests.sample import Counting, Logging, Pinging


def make(*reactions: Reaction, invariants: tuple[Invariant, ...] = (), **kw: object) -> App:
    return App(concepts=[Pinging(), Logging(), Counting()], reactions=list(reactions),
               entry=[Pinging.ping], invariants=invariants, **kw)  # type: ignore[arg-type]


LOG_PING = Reaction("LogPing", when=[When(Pinging.ping, msg=v.m)],
                    then=[Then(Logging.log, line=v.m)])


def test_flow_records_provenance() -> None:
    app = make(LOG_PING)
    flow = app.invoke(Pinging.ping, msg="hi")
    assert flow.committed
    first, second = flow.records
    assert (first.reaction, first.after) == (None, ())
    assert (second.reaction, second.after, second.input) == ("LogPing", (1,), {"line": "hi"})
    assert first.input == {"msg": "hi", "loud": False}  # defaults are recorded
    assert flow.output(Logging.log) == {"entry": 1}
    assert flow.called(Logging.log, line="hi") and not flow.called(Logging.log, line="no")
    assert flow.fired == ["LogPing"]
    assert "[LogPing] Logging/log(line='hi') => Logged(entry=1)" in flow.explain()


def test_only_entries_can_be_invoked() -> None:
    with pytest.raises(ContractViolation, match="not an entry action"):
        make(LOG_PING).invoke(Logging.log, line="x")


def test_reactions_fire_in_declaration_order_fifo() -> None:
    a = Reaction("A", when=[When(Pinging.ping)], then=[Then(Logging.log, line="a1"),
                                                       Then(Logging.log, line="a2")])
    b = Reaction("B", when=[When(Pinging.ping)], then=[Then(Logging.log, line="b")])
    c = Reaction("C", when=[When(Logging.log, line="a1")], then=[Then(Logging.log, line="c")])
    flow = make(a, b, c).invoke(Pinging.ping, msg="x")
    assert [r.input.get("line") for r in flow.records[1:]] == ["a1", "a2", "b", "c"]


def test_join_across_clauses_fires_once_per_combination() -> None:
    both = Reaction(
        "Both",
        when=[When(Pinging.ping).out(ping=v.p), When(Logging.log).out(entry=v.e)],
        then=[Then(Counting.bump, kind="a", by=v.e)],
    )
    flow = make(LOG_PING, both).invoke(Pinging.ping, msg="hi")
    bumps = flow.records_of(Counting.bump)
    assert len(bumps) == 1 and bumps[0].after == (1, 2)
    assert "(also after #1)" in flow.explain()


def test_variables_unify_across_clauses() -> None:
    same = Reaction("Same", when=[When(Pinging.ping, msg=v.x), When(Logging.log, line=v.x)],
                    then=[Then(Counting.bump, kind="a")])
    echo = Reaction("Echo", when=[When(Pinging.ping)], then=[Then(Logging.log, line="other")])
    assert not make(echo, same).invoke(Pinging.ping, msg="hi").called(Counting.bump)
    assert make(LOG_PING, same).invoke(Pinging.ping, msg="hi").called(Counting.bump)


def test_where_fans_out_over_rows_and_filters() -> None:
    app = make(LOG_PING, Reaction(
        "PerLine", when=[When(Pinging.ping, msg="count")],
        where=[Where(Logging.matching, prefix="a").out(line=v.line)],
        then=[Then(Counting.bump, kind="b")]))
    app.invoke(Pinging.ping, msg="ab")
    app.invoke(Pinging.ping, msg="ac")
    flow = app.invoke(Pinging.ping, msg="count")
    # "count" itself is logged after PerLine's query ran, so two rows match.
    assert len(flow.records_of(Counting.bump)) == 2
    assert app.query(Counting.total, kind="b") == [{"total": 2}]


def test_where_literal_output_filters() -> None:
    gate = Reaction("Gate", when=[When(Pinging.ping, msg=v.m)],
                    where=[Where(Counting.total, kind="a").out(total=0)],
                    then=[Then(Counting.bump, kind="a")])
    app = make(gate)
    assert app.invoke(Pinging.ping, msg="x").called(Counting.bump)
    assert not app.invoke(Pinging.ping, msg="x").called(Counting.bump)


def test_fresh_variables_are_deterministic() -> None:
    r = Reaction("Fresh", when=[When(Pinging.ping)], fresh=[v.id],
                 then=[Then(Logging.log, line=v.id)])
    app = make(r)
    lines = [app.invoke(Pinging.ping, msg="x").records[1].input["line"] for _ in range(2)]
    assert lines == ["id#1", "id#2"]


def test_reject_rolls_back_everything() -> None:
    stop = Reaction("Stop", when=[When(Logging.log, line="no")], then=[Reject("not allowed")])
    app = make(LOG_PING, stop)
    app.invoke(Pinging.ping, msg="yes")
    flow = app.invoke(Pinging.ping, msg="no")
    assert flow.rejected and flow.rejected_by == "Stop" and flow.reason == "not allowed"
    assert "rejected by Stop: not allowed" in flow.explain()
    assert app.query(Logging.count) == [{"entry": 1}]
    assert app.concept(Pinging).count == 1  # type: ignore[attr-defined]
    assert app.invoke(Pinging.ping, msg="yes").records[0].id == 3  # record ids rolled back too


@pytest.mark.parametrize(
    ("msg", "error", "match"),
    [
        ("boom", CrashError, "raised RuntimeError: boom"),
        ("wrong-shape", ContractError, "matches no declared outcome"),
        ("forbidden", ConceptInvariantError, "nothing_forbidden does not hold"),
    ],
)
def test_bugs_raise_and_roll_back(msg: str, error: type[Exception], match: str) -> None:
    app = make(LOG_PING)
    with pytest.raises(error, match=match) as info:
        app.invoke(Pinging.ping, msg=msg)
    assert info.value.flow.records  # type: ignore[attr-defined]
    assert app.query(Logging.count) == [{"entry": 0}]
    assert app.concept(Pinging).count == 0  # type: ignore[attr-defined]


def test_bad_arguments_from_reaction_are_contract_errors() -> None:
    r = Reaction("Bad", when=[When(Pinging.ping, msg=v.m)], then=[Then(Counting.bump, kind=v.m)])
    with pytest.raises(ContractError, match="expected one of"):
        make(r).invoke(Pinging.ping, msg="zzz")


def test_where_query_failures_are_reported() -> None:
    r = Reaction("Q", when=[When(Pinging.ping, msg=v.m)],
                 where=[Where(Counting.total, kind=v.m)], then=[Reject("x")])
    app = make(r)
    app.concept(Counting).totals = None  # type: ignore[attr-defined]
    with pytest.raises(CrashError, match="in reaction Q"):
        app.invoke(Pinging.ping, msg="a")


def test_app_invariant_checked_when_settled() -> None:
    at_most_one = Invariant("at_most_one_line",
                            lambda q: q(Logging.count)[0]["entry"] <= 1, "one line max")
    app = make(LOG_PING, invariants=(at_most_one,))
    app.invoke(Pinging.ping, msg="a")
    with pytest.raises(AppInvariantError, match="at_most_one_line does not hold"):
        app.invoke(Pinging.ping, msg="b")
    assert app.query(Logging.count) == [{"entry": 1}]
    crashing = Invariant("crashes", lambda q: 1 / 0 > 0)
    with pytest.raises(AppInvariantError, match="crashes raised ZeroDivisionError"):
        make(invariants=(crashing,)).invoke(Pinging.ping, msg="a")


def test_runaway_flows_are_stopped() -> None:
    loop = Reaction("Loop", when=[When(Logging.log).out(entry=v.e)],
                    then=[Then(Logging.log, line="again")])
    with pytest.raises(RunawayError, match="exceeded 50 actions"):
        make(LOG_PING, loop, max_steps=50).invoke(Pinging.ping, msg="x")


def test_verify_off_skips_runtime_checks() -> None:
    app = make(LOG_PING, verify=False)
    assert app.invoke(Pinging.ping, msg="forbidden").committed


def test_flow_output_requires_exactly_one_record() -> None:
    flow = make(LOG_PING).invoke(Pinging.ping, msg="x")
    with pytest.raises(AssertionError, match="exactly one"):
        flow.output(Counting.bump)
