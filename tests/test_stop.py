"""The Stop gate retries within a budget, notices when nothing changes, and hands off."""

import io
import json
import sys
from pathlib import Path

import pytest

from csfw.cli import StopBudget, main
from tests.project import MODULES, make_project

FAILING = "def test_x() -> None:\n    assert False\n"


@pytest.fixture(autouse=True)
def fresh_import() -> None:
    for name in MODULES:
        sys.modules.pop(name, None)


def stop(root: Path, monkeypatch: pytest.MonkeyPatch, event: str = "stop",
         session: str = "s1") -> int:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": session})))
    return main(["--project", str(root), "hook", event])


def test_blocks_then_hands_off_when_nothing_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_project(tmp_path, test=FAILING)
    assert stop(root, monkeypatch) == 2
    assert "attempt 1/3" in capsys.readouterr().err
    # Same failure again: retrying will not help, so the user gets it now.
    assert stop(root, monkeypatch) == 0
    message = json.loads(capsys.readouterr().out)["systemMessage"]
    assert "the same failure repeated" in message and ".csfw/handoff.md" in message
    assert "tests FAILED" in (root / ".csfw" / "handoff.md").read_text(encoding="utf-8")
    assert not (root / ".csfw" / "stop" / "s1.json").exists()  # next request starts fresh


def test_success_resets_the_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_project(tmp_path, test=FAILING)
    assert stop(root, monkeypatch) == 2
    make_project(tmp_path)  # the agent fixes it
    assert stop(root, monkeypatch) == 0
    assert capsys.readouterr().out == ""
    assert not (root / ".csfw" / "stop" / "s1.json").exists()


def test_new_prompt_resets_and_sessions_are_separate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_project(tmp_path, test=FAILING)
    assert stop(root, monkeypatch, session="a") == 2
    assert stop(root, monkeypatch, session="b") == 2  # another session: its own budget
    assert stop(root, monkeypatch, event="prompt", session="a") == 0
    assert stop(root, monkeypatch, session="a") == 2  # fresh budget after the prompt
    assert (root / ".csfw" / "stop" / "b.json").exists()


def test_budget_counts_attempts_and_detects_stalls(tmp_path: Path) -> None:
    budget = StopBudget(tmp_path, "weird/id:1", limit=3)
    assert budget.path.name == "weird_id_1.json"
    assert budget.fail(["CS401 a"]) == (1, False)
    assert budget.fail(["CS402 b"]) == (2, False)  # progress: a different failure
    assert budget.fail(["CS401 a"]) == (3, False)
    assert budget.fail(["CS401 a"]) == (4, True)
    budget.reset()
    budget.reset()  # resetting twice is harmless
    assert budget.fail(["CS401 a"]) == (1, False)


def test_exhausted_budget_hands_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_project(tmp_path, test=FAILING,
                        extra="[tool.csfw.agent]\nmax_stop_retries = 1\n")
    budget = StopBudget(root, "s1", 1)
    budget.fail(["something else"])  # one attempt already spent, on a different failure
    assert stop(root, monkeypatch) == 0
    assert "1 attempts did not fix it" in json.loads(capsys.readouterr().out)["systemMessage"]
