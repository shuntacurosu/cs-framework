import io
import json
import sys
from pathlib import Path

import pytest

from csfw.cli import main
from tests.project import APP, CONCEPTS, MODULES, WEAK_TEST, make_project


@pytest.fixture(autouse=True)
def fresh_import() -> None:
    for name in MODULES:
        sys.modules.pop(name, None)


def run(root: Path, *args: str, stdin: object = None,
        monkeypatch: pytest.MonkeyPatch | None = None) -> int:
    if stdin is not None and monkeypatch is not None:
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(stdin)))
    return main(["--project", str(root), *args])


def test_check_ok_and_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_project(tmp_path)
    assert run(root, "check") == 0
    assert "csfw check: ok" in capsys.readouterr().out
    assert run(root, "--json", "check") == 0
    assert json.loads(capsys.readouterr().out) == {
        "ok": True, "summary": "csfw check: ok", "diagnostics": []}


def test_check_reports_definition_and_lint_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = APP.replace("then=[Then(Sink.take, n=v.n)]", "then=[Then(Sink.take, n=v.oops)]")
    sloppy = CONCEPTS.replace('"""Collect numbers."""', "def peek(self) -> None: ...")
    root = make_project(tmp_path, app=broken, concepts=sloppy)
    assert run(root, "--json", "check") == 1
    found = {d["code"] for d in json.loads(capsys.readouterr().out)["diagnostics"]}
    assert {"CS105", "CS304", "CS306"} <= found


def test_check_cannot_load_app(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_project(tmp_path, app="raise ImportError('nope')\n")
    assert run(root, "check") == 1
    assert "CS903" in capsys.readouterr().out


def test_allow_list_is_itself_checked(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_project(tmp_path, extra='[tool.csfw.allow]\n"CS201 Nope/nope" = ""\n')
    assert run(root, "--json", "check") == 1
    codes = [d["code"] for d in json.loads(capsys.readouterr().out)["diagnostics"]]
    assert codes == ["CS902", "CS901"]


def test_allow_entries_only_apply_to_their_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_project(tmp_path, extra='[tool.csfw.allow]\n"CS501 drop:X" = "later"\n')
    assert run(root, "check") == 0  # a CS5xx entry is not stale for check


def test_explore_and_spec(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_project(tmp_path)
    assert run(root, "explore", "--depth", "2") == 0
    assert "csfw explore: explored" in capsys.readouterr().out
    assert run(root, "spec") == 0
    text = capsys.readouterr().out
    assert "reaction Forward" in text and "when Source/emit(kind: 'keep') => (n: ?n)" in text
    assert run(root, "--json", "spec") == 0
    assert json.loads(capsys.readouterr().out)["entry"] == ["Source/emit"]


def test_explore_failure_exit_code(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    crashing = CONCEPTS.replace(
        "self.n += 1",
        "self.n += 1\n        if kind == 'keep':\n            raise ValueError(kind)")
    root = make_project(tmp_path, concepts=crashing)
    assert run(root, "--json", "explore") == 1
    diags = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [d["code"] for d in diags] == ["CS401", "CS406"]
    assert "counterexample" in diags[0]["trace"][0]


def test_mutate_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_project(tmp_path, test=WEAK_TEST)
    assert run(root, "mutate", "--jobs", "2") == 1
    assert "CS501" in capsys.readouterr().out
    failing = make_project(tmp_path / "f" if (tmp_path / "f").mkdir() is None else tmp_path,
                           test="def test_x() -> None:\n    assert False\n")
    sys.modules.pop("tinyapp", None)
    assert run(failing, "mutate") == 1
    assert "fails without any mutant" in capsys.readouterr().err


def test_verify(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_project(tmp_path)
    assert run(root, "verify") == 0
    out = capsys.readouterr().out
    assert "check ok" in out and "tests ok" in out


def test_explain(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["explain", "cs202"]) == 0
    assert "unhandled outcome" in capsys.readouterr().out
    assert main(["explain", "CS999"]) == 1


def test_missing_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--project", str(tmp_path), "check"]) == 1
    assert "no pyproject.toml" in capsys.readouterr().err
    assert main(["--project", str(tmp_path), "hook", "stop"]) == 0


def test_hook_pre_edit_guards_the_editable_area(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_project(tmp_path, extra='[tool.csfw.agent]\neditable = ["src", "tests/"]\n')
    inside = {"tool_input": {"file_path": str(root / "src" / "a.py")}}
    outside = {"tool_input": {"file_path": str(root / "README.md")}}
    assert run(root, "hook", "pre-edit", stdin=inside, monkeypatch=monkeypatch) == 0
    assert run(root, "hook", "pre-edit", stdin=outside, monkeypatch=monkeypatch) == 2
    assert "outside the editable area" in capsys.readouterr().err
    assert run(root, "hook", "pre-edit", stdin={}, monkeypatch=monkeypatch) == 0


def test_hook_pre_edit_without_editable_allows_all_but_protected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_project(tmp_path)
    edit = {"tool_input": {"file_path": str(root / "tinyapp.py")}}
    assert run(root, "hook", "pre-edit", stdin=edit, monkeypatch=monkeypatch) == 0
    config = {"tool_input": {"file_path": str(root / "pyproject.toml")}}
    assert run(root, "hook", "pre-edit", stdin=config, monkeypatch=monkeypatch) == 2


def test_hook_post_edit_feeds_back_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_project(tmp_path, app=APP.replace("Then(Sink.take, n=v.n)",
                                                  "Then(Sink.take, n=v.oops)"))
    edit = {"tool_input": {"file_path": str(root / "tinyapp.py")}}
    assert run(root, "hook", "post-edit", stdin=edit, monkeypatch=monkeypatch) == 2
    assert "CS105" in capsys.readouterr().err
    readme = {"tool_input": {"file_path": str(root / "README.md")}}
    assert run(root, "hook", "post-edit", stdin=readme, monkeypatch=monkeypatch) == 0
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    assert main(["--project", str(root), "hook", "post-edit"]) == 0


def test_hook_post_edit_passes_clean_projects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_project(tmp_path)
    edit = {"tool_input": {"file_path": str(root / "tinyapp.py")}}
    assert run(root, "hook", "post-edit", stdin=edit, monkeypatch=monkeypatch) == 0


def test_hook_stop_blocks_until_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_project(tmp_path, test="def test_x() -> None:\n    assert False\n")
    assert run(root, "hook", "stop", stdin={}, monkeypatch=monkeypatch) == 2
    assert "the work is not done" in capsys.readouterr().err
    again = {"stop_hook_active": True}
    assert run(root, "hook", "stop", stdin=again, monkeypatch=monkeypatch) == 0
    ok = make_project(tmp_path)
    assert run(ok, "hook", "stop", stdin={}, monkeypatch=monkeypatch) == 0
