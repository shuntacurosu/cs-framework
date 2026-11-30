"""Requirements: scenarios, installed invariants, and protection of owned files."""

import io
import json
import subprocess
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

from csfw import App, Invariant, Reaction, Reject, Then, When, v
from csfw.cli import main
from csfw.guard import GitError, changed_vs, compare_and_restore, snapshot
from csfw.mutate import BaselineError, mutate
from csfw.scenario import Scenario, expect, run_scenarios, step
from tests.project import MODULES, make_project
from tests.sample import Counting, Logging, Pinging

LOG = Reaction("LogPing", when=[When(Pinging.ping, msg=v.m)], then=[Then(Logging.log, line=v.m)])
STOP = Reaction("Stop", when=[When(Logging.log, line="no")], then=[Reject("not allowed")])


def app() -> App:
    return App(concepts=[Pinging(), Logging(), Counting()], reactions=[LOG, STOP],
               entry=[Pinging.ping])


def test_passing_scenarios() -> None:
    ok = Scenario("logs", [step(Pinging.ping, msg="a"), step(Pinging.ping, msg="b")],
                  expect=[expect(Logging.matching, [{"line": "a"}], prefix="a")])
    nok = Scenario("refuses", [step(Pinging.ping, msg="no")], outcome="rejected")
    assert run_scenarios(app, [ok, nok]) == []


@pytest.mark.parametrize(
    ("scenario", "message"),
    [
        (Scenario("x", [step(Pinging.ping, msg="no")]), "step 1 was rejected by Stop"),
        (Scenario("x", [step(Pinging.ping, msg="no"), step(Pinging.ping, msg="a")]),
         "step 1 was rejected"),
        (Scenario("x", [step(Pinging.ping, msg="a")], outcome="rejected"),
         "step 1 was committed, expected rejected"),
        (Scenario("x", [step(Pinging.ping, msg="boom")]), "step 1 failed: Logging/log"),
        (Scenario("x", [step(Pinging.ping, msg="a")],
                  expect=[expect(Logging.count, [{"entry": 2}])]),
         "Logging/count returned unexpected rows"),
    ],
)
def test_failing_scenarios(scenario: Scenario, message: str) -> None:
    (diag,) = run_scenarios(app, [scenario])
    assert diag.code == "CS603" and message in diag.message
    assert diag.trace[0] == "steps:"


def test_scenarios_kill_mutants_in_process(tmp_path: Path) -> None:
    root = make_project(tmp_path, test="def test_nothing() -> None:\n    pass\n")
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_tiny.py"]
    logs = Scenario("logs", [step(Pinging.ping, msg="a")],
                    expect=[expect(Logging.count, [{"entry": 1}])])
    refuses = Scenario("refuses", [step(Pinging.ping, msg="no")], outcome="rejected")
    only_logs = mutate(app, command, root, scenarios=[logs])
    # Without its literal, Stop rejects every log, which the "logs" scenario notices.
    assert [m.key for m in only_logs.survived] == ["drop:Stop"]
    both = mutate(app, command, root, scenarios=[logs, refuses])
    assert both.survived == [] and len(both.killed) == 3
    with pytest.raises(BaselineError, match="scenarios fail without any mutant: broken"):
        mutate(app, command, root, scenarios=[Scenario("broken", [step(Pinging.ping, msg="no")])])


# -- protected files -----------------------------------------------------------

def test_shell_guard_restores_only_what_the_command_changed(tmp_path: Path) -> None:
    req = tmp_path / "req"
    req.mkdir()
    (req / "a.py").write_text("A", encoding="utf-8")
    (req / "b.py").write_text("B", encoding="utf-8")
    assert compare_and_restore(tmp_path, ["req"]) == []  # no snapshot yet
    snapshot(tmp_path, ["req"])
    (req / "a.py").write_text("changed", encoding="utf-8")
    (req / "b.py").unlink()
    (req / "c.py").write_text("new", encoding="utf-8")
    assert compare_and_restore(tmp_path, ["req"]) == ["req/a.py", "req/b.py", "req/c.py"]
    assert (req / "a.py").read_text(encoding="utf-8") == "A"
    assert (req / "b.py").read_text(encoding="utf-8") == "B"
    assert not (req / "c.py").exists()
    (req / "a.py").write_text("owner edit between commands", encoding="utf-8")
    snapshot(tmp_path, ["req"])
    assert compare_and_restore(tmp_path, ["req"]) == []
    assert (req / "a.py").read_text(encoding="utf-8") == "owner edit between commands"


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def test_changed_vs_base_revision(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "t")
    (tmp_path / "req").mkdir()
    (tmp_path / "req" / "a.py").write_text("A", encoding="utf-8")
    (tmp_path / "free.py").write_text("x", encoding="utf-8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    assert changed_vs(tmp_path, ["req"], "HEAD") == []
    (tmp_path / "req" / "a.py").write_text("changed", encoding="utf-8")
    (tmp_path / "req" / "new.py").write_text("n", encoding="utf-8")
    (tmp_path / "free.py").write_text("changed", encoding="utf-8")
    assert changed_vs(tmp_path, ["req"], "HEAD") == ["req/a.py", "req/new.py"]
    assert changed_vs(tmp_path, [], "HEAD") == []
    # Two revisions, as CI compares them with the base branch's own tooling: a pull
    # request that also edits the guard's configuration is judged by the base's.
    git(tmp_path, "switch", "-q", "-c", "pr")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "pr")
    git(tmp_path, "switch", "-q", "-")
    assert (tmp_path / "req" / "a.py").read_text(encoding="utf-8") == "A"
    assert changed_vs(tmp_path, ["req"], "HEAD", "pr") == ["req/a.py", "req/new.py"]
    assert changed_vs(tmp_path, ["free.py"], "HEAD", "pr") == ["free.py"]
    assert changed_vs(tmp_path, ["req"], "HEAD", "HEAD") == []
    with pytest.raises(GitError):
        changed_vs(tmp_path, ["req"], "no-such-ref")


# -- configuration and CLI -----------------------------------------------------

REQUIREMENTS = '''
from csfw import Invariant
from csfw.scenario import Scenario, step
from tinyconcepts import Source

ALWAYS = Invariant("always", lambda q: True)
INVARIANTS = [ALWAYS]
SCENARIOS = [Scenario("emit", [step(Source.emit, kind="keep")])]
'''

APP_WITH_INVARIANT = '''
from csfw import App, Reaction, Then, When, v
from tinyconcepts import Sink, Source
from tinyreq import INVARIANTS

REACTIONS = [
    Reaction("Forward", when=[When(Source.emit, kind="keep").out(n=v.n)],
             then=[Then(Sink.take, n=v.n)]),
]


def build() -> App:
    return App(concepts=[Source(), Sink()], reactions=REACTIONS, entry=[Source.emit],
               invariants=INVARIANTS)
'''

REQ_CONFIG = '''
[tool.csfw.requirements]
module = "tinyreq"
paths = ["tinyreq.py"]

[tool.csfw.agent]
editable = ["tinyapp.py", "tinyconcepts.py"]
'''


@pytest.fixture
def project(tmp_path: Path) -> Iterator[Path]:
    sys.modules.pop("tinyreq", None)
    root = make_project(tmp_path, app=APP_WITH_INVARIANT, extra=REQ_CONFIG)
    (root / "tinyreq.py").write_text(REQUIREMENTS, encoding="utf-8")
    yield root
    for name in (*MODULES, "tinyreq"):
        sys.modules.pop(name, None)


def test_requirements_pass_end_to_end(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--project", str(project), "check"]) == 0
    assert main(["--project", str(project), "scenarios"]) == 0
    assert "1 scenario(s); ok" in capsys.readouterr().out
    assert main(["--project", str(project), "verify"]) == 0
    assert "scenarios 1 ok" in capsys.readouterr().out


def test_dropping_a_requirement_invariant_is_caught(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = (project / "tinyapp.py").read_text(encoding="utf-8")
    (project / "tinyapp.py").write_text(app.replace("invariants=INVARIANTS", "invariants=[]"),
                                        encoding="utf-8")
    assert main(["--project", str(project), "--json", "check"]) == 1
    (diag,) = json.loads(capsys.readouterr().out)["diagnostics"]
    assert (diag["code"], diag["subject"]) == ("CS601", "always")


def test_broken_requirements_module(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / "tinyreq.py").write_text("raise RuntimeError('bad')\n", encoding="utf-8")
    sys.modules.pop("tinyreq", None)
    (project / "tinyapp.py").write_text(
        APP_WITH_INVARIANT.replace("from tinyreq import INVARIANTS\n", "INVARIANTS = []\n"),
        encoding="utf-8")
    assert main(["--project", str(project), "check"]) == 1
    assert main(["--project", str(project), "scenarios"]) == 1
    assert main(["--project", str(project), "mutate"]) == 1
    out = capsys.readouterr()
    assert "CS903" in out.out and "cannot import requirements" in out.err


def hook(project: Path, event: str, payload: Mapping[str, object],
         monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    return main(["--project", str(project), "hook", event])


def test_pre_edit_blocks_protected_even_inside_editable(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for target, code in [("tinyreq.py", 2), ("pyproject.toml", 2), ("tinyapp.py", 0),
                         ("other.py", 2)]:
        payload = {"tool_input": {"file_path": str(project / target)}}
        assert hook(project, "pre-edit", payload, monkeypatch) == code, target
    err = capsys.readouterr().err
    assert "'tinyreq.py' is protected" in err and "outside the editable area" in err


def test_shell_hooks_restore_protected_files(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shell = {"tool_name": "Bash", "tool_input": {"command": "echo hi > tinyreq.py"}}
    assert hook(project, "pre-shell", shell, monkeypatch) == 0
    (project / "tinyreq.py").write_text("hi", encoding="utf-8")
    assert hook(project, "post-shell", shell, monkeypatch) == 2
    assert "CS602" in capsys.readouterr().err
    assert (project / "tinyreq.py").read_text(encoding="utf-8") == REQUIREMENTS
    assert hook(project, "pre-shell", shell, monkeypatch) == 0
    assert hook(project, "post-shell", shell, monkeypatch) == 0


def test_guard_command(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(project, "init", "-q")
    git(project, "config", "user.email", "t@example.com")
    git(project, "config", "user.name", "t")
    git(project, "add", ".")
    git(project, "commit", "-qm", "base")
    assert main(["--project", str(project), "guard"]) == 0
    (project / "tinyreq.py").write_text("changed", encoding="utf-8")
    assert main(["--project", str(project), "--json", "guard", "--base", "HEAD"]) == 1
    (diag,) = json.loads(capsys.readouterr().out.split("\n", 1)[1])["diagnostics"]
    assert diag["key"] == "CS602 tinyreq.py"
    git(project, "stash", "-q")
    assert main(["--project", str(project), "guard", "--base", "HEAD", "--head", "HEAD"]) == 0
    git(project, "stash", "pop", "-q")
    assert main(["--project", str(project), "guard", "--base", "nope"]) == 1
    assert "git diff" in capsys.readouterr().err


def test_agent_settings(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / ".github").mkdir()
    assert main(["--project", str(project), "agent-settings"]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["permissions"]["deny"] == [
        "Edit(/tinyreq.py)", "Edit(/pyproject.toml)", "Edit(/.claude/settings.json)",
        "Edit(/.github/**)"]
    events = {e: [h["hooks"][0]["command"] for h in hs] for e, hs in settings["hooks"].items()}
    assert events == {
        "PreToolUse": ["csfw hook pre-edit", "csfw hook pre-shell"],
        "PostToolUse": ["csfw hook post-edit", "csfw hook post-shell"],
        "Stop": ["csfw hook stop"],
        "UserPromptSubmit": ["csfw hook prompt"],
    }


def test_invariant_identity_matters() -> None:
    """A look-alike invariant with the same name does not satisfy the requirement."""
    original = Invariant("same", lambda q: True)
    lookalike = Invariant("same", lambda q: True)
    assert original != lookalike
