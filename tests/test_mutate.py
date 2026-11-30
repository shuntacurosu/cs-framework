import os
import sys
from pathlib import Path

import pytest

from csfw import App, Reaction, Reject, Then, When, Where, v
from csfw.engine import MUTANT_ENV
from csfw.mutate import BaselineError, apply_mutant, mutants, mutate, resolve_command
from tests.project import WEAK_TEST, make_project
from tests.sample import Counting, Logging, Pinging

RICH = Reaction(
    "Rich",
    when=[When(Pinging.ping, msg="go").out(ping=v.p), When(Logging.log, line="x")],
    where=[Where(Counting.total, kind="a").out(total=v.t)],
    then=[Then(Counting.bump, kind="a"), Reject("stop")],
)


def test_mutant_enumeration() -> None:
    assert [m.key for m in mutants([RICH])] == [
        "drop:Rich",
        "drop-then:Rich:0", "drop-then:Rich:1",
        "drop-when:Rich:0", "drop-when:Rich:1",
        "drop-where:Rich:0",
        "drop-literal:Rich:0:in.msg", "drop-literal:Rich:1:in.line",
    ]


def test_apply_each_mutant_kind() -> None:
    other = Reaction("Other", when=[When(Pinging.ping)], then=[Reject("x")])
    assert [r.name for r in apply_mutant([RICH, other], "drop:Rich")] == ["Other"]
    (r, _) = apply_mutant([RICH, other], "drop-then:Rich:1")
    assert len(r.then) == 1 and isinstance(r.then[0], Then)
    (r, _) = apply_mutant([RICH, other], "drop-when:Rich:0")
    assert [w.member for w in r.when] == [Logging.log]
    (r, _) = apply_mutant([RICH, other], "drop-where:Rich:0")
    assert r.where == ()
    (r, _) = apply_mutant([RICH, other], "drop-literal:Rich:0:in.msg")
    assert r.when[0].inputs == {} and r.when[0].outputs == {"ping": v.p}
    assert apply_mutant([other], "drop:Missing") == [other]
    with pytest.raises(ValueError, match="unknown mutant kind"):
        apply_mutant([RICH], "bogus:Rich")


def test_app_applies_mutant_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    r = Reaction("LogPing", when=[When(Pinging.ping, msg=v.m)], then=[Then(Logging.log, line=v.m)])
    monkeypatch.setenv(MUTANT_ENV, "drop:LogPing")
    app = App(concepts=[Pinging(), Logging()], reactions=[r], entry=[Pinging.ping])
    assert app.reactions == []


def test_python_means_the_running_interpreter() -> None:
    assert resolve_command(["python", "-m", "pytest"])[0] == sys.executable
    assert resolve_command(["tox"]) == ["tox"]


def _factory(root: Path, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    monkeypatch.syspath_prepend(str(root))
    import tinyapp  # type: ignore[import-not-found]

    return tinyapp.build


COMMAND = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_tiny.py"]


def test_strong_tests_kill_every_mutant(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = make_project(tmp_path)
    result = mutate(_factory(root, monkeypatch), COMMAND, root, jobs=2)
    assert [m.key for m in result.killed] == ["drop:Forward", "drop-literal:Forward:0:in.kind"]
    assert result.survived == [] and result.diagnostics == []
    assert result.summary().startswith("mutants killed 2/2")
    assert MUTANT_ENV not in os.environ


def test_weak_tests_leave_survivors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = make_project(tmp_path, test=WEAK_TEST)
    result = mutate(_factory(root, monkeypatch), COMMAND, root, jobs=2)
    assert [d.key for d in result.diagnostics] == ["CS501 drop-literal:Forward:0:in.kind"]


def test_invalid_mutants_are_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = make_project(tmp_path)
    app = _factory(root, monkeypatch)
    result = mutate(lambda: _wrap(app), COMMAND, root, jobs=1)
    assert [m.key for m in result.invalid] == ["drop-where:Guarded:0"]


def _wrap(build):  # type: ignore[no-untyped-def]
    base = build()
    guarded = Reaction("Guarded", when=[When(Pinging.ping)],
                       where=[Where(Counting.total, kind="a").out(total=v.t)],
                       then=[Then(Counting.bump, kind="a", by=v.t)])
    return App(concepts=[*base.concepts, Pinging(), Counting()],
               reactions=[*base.reactions, guarded], entry=[*base.entry, Pinging.ping])


def test_failing_baseline_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = make_project(tmp_path, test="def test_fails() -> None:\n    assert False\n")
    with pytest.raises(BaselineError, match="fails without any mutant"):
        mutate(_factory(root, monkeypatch), COMMAND, root)
