"""The Stop hook, end to end: hook events go into the code of conduct, decisions come out."""

import io
import json
import sys
from pathlib import Path

import pytest

import csfw.cli as cli
from csfw.cli import main
from tests.project import CONCEPTS, MODULES, make_project

FAILING = "def test_x() -> None:\n    assert False\n"


@pytest.fixture(autouse=True)
def fresh_import() -> None:
    for name in MODULES:
        sys.modules.pop(name, None)


def hook(root: Path, monkeypatch: pytest.MonkeyPatch, event: str = "stop",
         session: str = "s1") -> int:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": session})))
    return main(["--project", str(root), "hook", event])


def reactions_in_log(root: Path, session: str = "s1") -> list[str]:
    log = root / ".csfw" / "conduct" / f"{session}.jsonl"
    return [r["reaction"] for r in map(json.loads, log.read_text("utf-8").splitlines())
            if r["reaction"]]


def test_blocks_then_hands_off_when_nothing_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_project(tmp_path, test=FAILING)
    assert hook(root, monkeypatch) == 2
    assert "attempt 1/3" in capsys.readouterr().err
    assert hook(root, monkeypatch) == 0
    message = json.loads(capsys.readouterr().out)["systemMessage"]
    assert "the same failure repeated" in message and ".csfw/handoff.md" in message
    handoff = (root / ".csfw" / "handoff.md").read_text(encoding="utf-8")
    assert "tests FAILED" in handoff and ".csfw/conduct/s1.jsonl" in handoff
    assert reactions_in_log(root) == [
        "DemandVerification", "RecordResult", "CountFailure", "SendBack",
        "DemandVerification", "RecordResult", "CountFailure", "HandOff", "HandOff"]


def test_passing_once_is_enough_until_something_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_project(tmp_path, test=FAILING)
    assert hook(root, monkeypatch) == 2
    make_project(tmp_path)  # the agent fixes the test
    assert hook(root, monkeypatch) == 0
    runs: list[int] = []
    real = cli._verify
    monkeypatch.setattr(cli, "_verify", lambda cfg: (runs.append(1), real(cfg))[1])
    assert hook(root, monkeypatch) == 0  # nothing changed: allowed without running the gate
    assert runs == []
    (root / "notes.txt").write_text("a change from anywhere, even a shell", encoding="utf-8")
    assert hook(root, monkeypatch) == 0
    assert runs == [1]
    assert reactions_in_log(root)[-6:] == [
        "AllowWhenAlreadyVerified", "DemandVerification", "RecordResult",
        "AcceptPassing", "AcceptPassing", "AcceptPassing"]  # one record per then item


def test_new_prompt_resets_and_sessions_are_separate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_project(tmp_path, test=FAILING)
    assert hook(root, monkeypatch, session="a") == 2
    assert hook(root, monkeypatch, session="b") == 2  # its own budget, not stalled
    assert hook(root, monkeypatch, event="prompt", session="a") == 0
    assert hook(root, monkeypatch, session="a") == 2  # fresh budget, so not stalled either
    assert reactions_in_log(root, "a")[-1] == "SendBack"


def test_exhausted_budget_hands_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_project(tmp_path, test=FAILING,
                        extra="[tool.csfw.agent]\nmax_stop_retries = 1\n")
    assert hook(root, monkeypatch) == 2
    # A different failure (progress of a sort), but the single attempt is spent.
    make_project(tmp_path, test=FAILING, extra="[tool.csfw.agent]\nmax_stop_retries = 1\n",
                 concepts=CONCEPTS.replace('"""Emit numbers."""', "pass"))
    assert hook(root, monkeypatch) == 0
    assert "1 attempts did not fix it" in json.loads(capsys.readouterr().out)["systemMessage"]
