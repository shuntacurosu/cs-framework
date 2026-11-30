"""A bug found by explore becomes a proposal, survives the fix, and once the user
adopts it, can never come back."""

import importlib.util
import json
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from csfw.cli import main
from csfw.proposals import load, pending, render
from csfw.scenario import Scenario, run_scenarios, step
from tests.project import CONCEPTS, MODULES, make_project

BUGGY = CONCEPTS.replace(
    "self.n += 1",
    "self.n += 1\n        if kind == 'keep' and self.n > 1:\n            raise ValueError(kind)",
)

REQUIREMENTS = '''
from csfw.scenario import Scenario, step
from tinyconcepts import Source

INVARIANTS = []
SCENARIOS = []
'''

ADOPTED = '''
from csfw.scenario import Scenario, step
from tinyconcepts import Source

INVARIANTS = []
SCENARIOS = [
    Scenario("emitting twice keeps working", [
        step(Source.emit, kind='keep'),
        step(Source.emit, kind='keep'),
    ], outcome="settles"),
]
'''

CONFIG = '''
[tool.csfw.requirements]
module = "tinyreq"
paths = ["tinyreq.py"]

[tool.csfw.explore]
depth = 2
'''


@pytest.fixture
def project(tmp_path: Path) -> Iterator[Path]:
    sys.modules.pop("tinyreq", None)
    root = make_project(tmp_path, concepts=BUGGY, extra=CONFIG)
    (root / "tinyreq.py").write_text(REQUIREMENTS, encoding="utf-8")
    yield root
    for name in (*MODULES, "tinyreq"):
        sys.modules.pop(name, None)


def reload(root: Path) -> None:
    for name in (*MODULES, "tinyreq"):
        sys.modules.pop(name, None)
    importlib.invalidate_caches()
    for cache in root.glob("__pycache__"):
        for f in cache.iterdir():
            f.unlink()


def csfw(root: Path, *args: str) -> int:
    reload(root)
    return main(["--project", str(root), *args])


def test_bug_to_adopted_regression(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    proposals = project / ".csfw" / "proposals.py"

    # 1. explore finds the bug and proposes its shortest counterexample
    assert csfw(project, "explore") == 1
    out = capsys.readouterr().out
    assert "1 counterexample(s) proposed" in out
    (proposal,) = load(proposals)
    assert proposal.code == "CS401"
    assert [(s.action_id, s.inputs) for s in proposal.steps] == [
        ("Source/emit", {"kind": "keep"}), ("Source/emit", {"kind": "keep"})]

    # the generated file is valid Python that builds the scenario
    spec = importlib.util.spec_from_file_location("proposed", proposals)
    assert spec is not None and spec.loader is not None
    monkeypatch.syspath_prepend(str(project))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (scenario,) = module.PROPOSED
    assert scenario.outcome == "settles" and len(scenario.steps) == 2

    # 2. running again proposes nothing new
    assert csfw(project, "explore") == 1
    assert "proposed" not in capsys.readouterr().out
    assert len(load(proposals)) == 1

    # 3. the agent fixes the bug: explore is clean, the proposal stays, still pending
    (project / "tinyconcepts.py").write_text(CONCEPTS, encoding="utf-8")
    assert csfw(project, "explore") == 0
    assert len(load(proposals)) == 1
    capsys.readouterr()
    assert csfw(project, "proposals") == 0
    assert "1 pending" in capsys.readouterr().out

    # 4. the user adopts it into the requirements
    (project / "tinyreq.py").write_text(ADOPTED, encoding="utf-8")
    assert csfw(project, "--json", "proposals") == 0
    assert json.loads(capsys.readouterr().out)["pending"] == []
    assert csfw(project, "scenarios") == 0

    # 5. the bug comes back: the adopted scenario catches it
    (project / "tinyconcepts.py").write_text(BUGGY, encoding="utf-8")
    capsys.readouterr()
    assert csfw(project, "scenarios") == 1
    assert "CS603" in capsys.readouterr().out


def test_settles_accepts_either_status() -> None:
    from tests.sample import Pinging
    from tests.test_requirements import app

    for msg in ("ok", "no"):  # committed, rejected
        assert run_scenarios(app, [Scenario("x", [step(Pinging.ping, msg=msg)],
                                            outcome="settles")]) == []
    (diag,) = run_scenarios(app, [Scenario("x", [step(Pinging.ping, msg="boom")],
                                           outcome="settles")])
    assert diag.code == "CS603"


def test_render_and_pending_without_store(tmp_path: Path) -> None:
    assert load(tmp_path / "none.py") == []
    assert pending(tmp_path / "none.py", []) == []
    text = render([])
    assert "PROPOSED = [\n]" in text
