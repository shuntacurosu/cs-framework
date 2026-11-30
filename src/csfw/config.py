"""Project configuration from ``[tool.csfw]`` in pyproject.toml."""

from __future__ import annotations

import importlib
import sys
import tomllib
import typing
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .engine import App
from .explore import ExploreConfig


class ConfigError(Exception):
    pass


@dataclass
class Config:
    root: Path
    app: str
    pythonpath: list[str] = field(default_factory=list)
    test: list[str] = field(default_factory=lambda: ["python", "-m", "pytest", "-q", "-x"])
    allow: dict[str, str] = field(default_factory=dict)
    explore: ExploreConfig = field(default_factory=ExploreConfig)
    editable: list[str] = field(default_factory=list)
    protected: list[str] = field(default_factory=list)
    requirements: str | None = None  # module exposing INVARIANTS and SCENARIOS
    base: str = "HEAD"  # revision protected files are compared against by `csfw guard`
    proposals: str = ".csfw/proposals.py"  # where explore proposes regression scenarios
    max_stop_retries: int = 3  # failed Stop attempts before handing off to the user

    def factory(self) -> Callable[[], App]:
        for p in self.pythonpath:
            resolved = str((self.root / p).resolve())
            if resolved not in sys.path:
                sys.path.insert(0, resolved)
        module_name, _, attr = self.app.partition(":")
        if not attr:
            raise ConfigError(f"app = {self.app!r} must look like 'package.module:factory'")
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:
            raise ConfigError(f"cannot import {module_name}: {type(exc).__name__}: {exc}") from exc
        fn = getattr(module, attr, None)
        if not callable(fn):
            raise ConfigError(f"{module_name} has no callable {attr!r}")
        return typing.cast(Callable[[], App], fn)

    def load_requirements(self) -> tuple[list[Any], list[Any]]:
        """(INVARIANTS, SCENARIOS) from the requirements module, or empty lists."""
        if self.requirements is None:
            return [], []
        self.factory()  # puts pythonpath in place
        try:
            module = importlib.import_module(self.requirements)
        except Exception as exc:
            raise ConfigError(
                f"cannot import requirements {self.requirements}: {type(exc).__name__}: {exc}"
            ) from exc
        return list(getattr(module, "INVARIANTS", [])), list(getattr(module, "SCENARIOS", []))


def find_pyproject(start: Path) -> Path:
    for d in [start, *start.parents]:
        candidate = d / "pyproject.toml"
        if candidate.is_file():
            with candidate.open("rb") as f:
                if "csfw" in tomllib.load(f).get("tool", {}):
                    return candidate
    raise ConfigError(f"no pyproject.toml with [tool.csfw] found from {start}")


def load(start: Path | None = None) -> Config:
    path = find_pyproject((start or Path.cwd()).resolve())
    with path.open("rb") as f:
        raw: dict[str, Any] = tomllib.load(f)["tool"]["csfw"]
    if "app" not in raw:
        raise ConfigError(f"{path}: [tool.csfw] needs app = 'package.module:factory'")
    ex = raw.get("explore", {})
    agent = raw.get("agent", {})
    req = raw.get("requirements", {})
    cfg = Config(
        root=path.parent,
        app=raw["app"],
        pythonpath=list(raw.get("pythonpath", [])),
        allow={str(k): str(v) for k, v in raw.get("allow", {}).items()},
        explore=ExploreConfig(
            depth=int(ex.get("depth", 3)),
            max_states=int(ex.get("max_states", 5000)),
            max_inputs=int(ex.get("max_inputs", 64)),
            domains={str(k): list(v) for k, v in ex.get("domains", {}).items()},
        ),
        editable=list(agent.get("editable", [])),
        max_stop_retries=int(agent.get("max_stop_retries", 3)),
        requirements=req.get("module"),
        base=str(req.get("base", "HEAD")),
        proposals=str(req.get("proposals", ".csfw/proposals.py")),
    )
    defaults = ["pyproject.toml", ".claude/settings.json", ".github"]
    cfg.protected = [*req.get("paths", []), *agent.get("protected", defaults)]
    if "test" in raw:
        cfg.test = list(raw["test"])
    return cfg
