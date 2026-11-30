"""Build throwaway csfw projects on disk for CLI, hook and mutation tests."""

import sys
import textwrap
from pathlib import Path

CONCEPTS = '''
from typing import TypedDict
from csfw import Concept, action


class Done(TypedDict):
    n: int


class Source(Concept):
    """Emit numbers."""

    def __init__(self) -> None:
        self.n = 0

    @action
    def emit(self, *, kind: str) -> Done:
        self.n += 1
        return {"n": self.n}


class Sink(Concept):
    """Collect numbers."""

    def __init__(self) -> None:
        self.seen: list[int] = []

    @action
    def take(self, *, n: int) -> Done:
        self.seen.append(n)
        return {"n": len(self.seen)}
'''

APP = '''
from csfw import App, Reaction, Then, When, v
from tinyconcepts import Sink, Source

REACTIONS = [
    Reaction("Forward", when=[When(Source.emit, kind="keep").out(n=v.n)],
             then=[Then(Sink.take, n=v.n)]),
]


def build() -> App:
    return App(concepts=[Source(), Sink()], reactions=REACTIONS, entry=[Source.emit])
'''

STRONG_TEST = '''
from tinyapp import build
from tinyconcepts import Sink, Source


def test_forward_only_kept() -> None:
    app = build()
    assert app.invoke(Source.emit, kind="keep").called(Sink.take, n=1)
    assert not app.invoke(Source.emit, kind="drop").called(Sink.take)
'''

WEAK_TEST = '''
from tinyapp import build
from tinyconcepts import Sink, Source


def test_forward() -> None:
    app = build()
    assert app.invoke(Source.emit, kind="keep").called(Sink.take)
'''


MODULES = ("tinyapp", "tinyconcepts")


def make_project(
    root: Path, app: str = APP, test: str = STRONG_TEST, extra: str = "",
    concepts: str = CONCEPTS,
) -> Path:
    for name in MODULES:
        sys.modules.pop(name, None)
    (root / "tinyconcepts.py").write_text(textwrap.dedent(concepts), encoding="utf-8")
    (root / "tinyapp.py").write_text(textwrap.dedent(app), encoding="utf-8")
    (root / "test_tiny.py").write_text(textwrap.dedent(test), encoding="utf-8")
    exe = sys.executable.replace("\\", "/")
    (root / "pyproject.toml").write_text(textwrap.dedent(f'''
        [tool.csfw]
        app = "tinyapp:build"
        pythonpath = ["."]
        test = ["{exe}", "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_tiny.py"]
        {extra}
    '''), encoding="utf-8")
    return root
