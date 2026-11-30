from pathlib import Path

from csfw.lint import concept_files, lint_files
from tests.sample import Logging, Pinging

CLEAN = '''
from typing import TypedDict
from csfw import Concept, action, query, invariant

class Out(TypedDict):
    n: int

class Alpha(Concept):
    """Count things."""

    def __init__(self) -> None:
        self.n = 0

    @action
    def bump(self, *, by: int) -> Out:
        self._add(by)
        return {"n": self.n}

    def _add(self, by: int) -> None:
        self.n += by
'''

DIRTY = '''
import csfw.engine
from csfw import Concept, action, App
from alpha import Alpha
from . import alpha

class Beta(Concept):
    def helper(self) -> None:
        global COUNTER
        Alpha()

    @action
    def go(self, *, x: int) -> dict:
        return self.stop(x=x)

    @action
    def stop(self, *, x: int) -> dict:
        return {}
'''


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_clean_concept_has_no_findings(tmp_path: Path) -> None:
    assert lint_files([write(tmp_path, "alpha.py", CLEAN)], tmp_path) == []


def test_every_independence_rule(tmp_path: Path) -> None:
    alpha = write(tmp_path, "alpha.py", CLEAN)
    beta = write(tmp_path, "beta.py", DIRTY)
    found = {(d.code, d.subject): d for d in lint_files([alpha, beta], tmp_path)}
    keys = set(found)
    assert ("CS301", "Beta->Alpha") in keys
    assert ("CS302", "Beta->Alpha") in keys
    assert ("CS303", "beta:csfw.engine") in keys
    assert ("CS303", "beta:csfw") in keys  # App is not part of the authoring API
    assert ("CS304", "Beta.helper") in keys
    assert ("CS305", "Beta.stop") in keys
    assert ("CS306", "Beta") in keys
    assert ("CS307", "Beta:COUNTER") in keys
    assert found[("CS302", "Beta->Alpha")].location.startswith("beta.py:")


def test_import_of_module_defining_a_concept(tmp_path: Path) -> None:
    write(tmp_path, "alpha.py", CLEAN)
    gamma = write(tmp_path, "gamma.py", '''
import alpha
from csfw import Concept

class Gamma(Concept):
    """Uses nothing."""
''')
    found = lint_files([tmp_path / "alpha.py", gamma], tmp_path)
    assert [(d.code, d.subject) for d in found] == [("CS301", "Gamma->Alpha")]


def test_concept_files_come_from_the_classes() -> None:
    files = concept_files([Pinging, Logging])
    assert len(files) == 1 and files[0].name == "sample.py"
    assert lint_files(files) == []
