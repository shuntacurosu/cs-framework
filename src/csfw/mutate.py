"""Mutation testing at the level of reactions (CS501).

Reactions are data, so they can be weakened precisely: drop a reaction, drop one
of its then items, drop a when or where clause, or drop a literal constraint. Each
mutant is activated through the ``CSFW_MUTANT`` environment variable, which every
``App`` honors, and the project's test command is run against it. A mutant that
survives means no test depends on that piece of behavior.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

from .diagnostics import Diagnostic, SpecError
from .engine import MUTANT_ENV, App
from .reaction import Reaction, Var
from .scenario import Scenario, run_scenarios

T = TypeVar("T")


class BaselineError(Exception):
    """The tests fail before mutation, so mutation results would mean nothing."""


@dataclass(frozen=True)
class Mutant:
    key: str
    description: str


def mutants(reactions: Sequence[Reaction]) -> list[Mutant]:
    found: list[Mutant] = []
    for r in reactions:
        found.append(Mutant(f"drop:{r.name}", f"remove reaction {r.name}"))
        if len(r.then) > 1:
            for i in range(len(r.then)):
                found.append(Mutant(f"drop-then:{r.name}:{i}", f"remove then[{i}] of {r.name}"))
        if len(r.when) > 1:
            for i in range(len(r.when)):
                found.append(Mutant(f"drop-when:{r.name}:{i}", f"remove when[{i}] of {r.name}"))
        for i in range(len(r.where)):
            found.append(Mutant(f"drop-where:{r.name}:{i}", f"remove where[{i}] of {r.name}"))
        for i, w in enumerate(r.when):
            for side, values in (("in", w.inputs), ("out", w.outputs)):
                for k, val in values.items():
                    if not isinstance(val, Var):
                        found.append(Mutant(
                            f"drop-literal:{r.name}:{i}:{side}.{k}",
                            f"stop requiring {k}={val!r} in when[{i}] of {r.name}"))
    return found


def apply_mutant(reactions: Sequence[Reaction], key: str) -> list[Reaction]:
    kind, _, rest = key.partition(":")
    name, _, detail = rest.partition(":")
    out: list[Reaction] = []
    for r in reactions:
        if r.name != name:
            out.append(r)
            continue
        if kind == "drop":
            continue
        if kind == "drop-then":
            i = int(detail)
            out.append(r.replace(then=[t for j, t in enumerate(r.then) if j != i]))
        elif kind == "drop-when":
            i = int(detail)
            out.append(r.replace(when=[w for j, w in enumerate(r.when) if j != i]))
        elif kind == "drop-where":
            i = int(detail)
            out.append(r.replace(where=[w for j, w in enumerate(r.where) if j != i]))
        elif kind == "drop-literal":
            idx, _, field = detail.partition(":")
            side, _, k = field.partition(".")
            i = int(idx)
            when = list(r.when)
            w = when[i]
            inputs = {a: b for a, b in w.inputs.items() if not (side == "in" and a == k)}
            outputs = {a: b for a, b in w.outputs.items() if not (side == "out" and a == k)}
            when[i] = w.replace(inputs, outputs)
            out.append(r.replace(when=when))
        else:
            raise ValueError(f"unknown mutant kind in {MUTANT_ENV}={key!r}")
    return out


@dataclass
class MutationResult:
    killed: list[Mutant]
    survived: list[Mutant]
    invalid: list[Mutant]
    diagnostics: list[Diagnostic]

    def summary(self) -> str:
        total = len(self.killed) + len(self.survived)
        score = f"{len(self.killed)}/{total}" if total else "0/0"
        return (f"mutants killed {score}; {len(self.survived)} survived; "
                f"{len(self.invalid)} skipped as invalid definitions")


def _with_mutant(key: str, fn: Callable[[], T]) -> T:
    previous = os.environ.get(MUTANT_ENV)
    os.environ[MUTANT_ENV] = key
    try:
        return fn()
    finally:
        if previous is None:
            os.environ.pop(MUTANT_ENV, None)
        else:
            os.environ[MUTANT_ENV] = previous


def _valid(factory: Callable[[], App], key: str) -> bool:
    def build() -> bool:
        try:
            factory()
            return True
        except SpecError:
            return False

    return _with_mutant(key, build)


def resolve_command(command: Sequence[str]) -> list[str]:
    """``python`` means the interpreter running csfw, so the project's venv is used."""
    cmd = list(command)
    if cmd and cmd[0] in ("python", "python3"):
        cmd[0] = sys.executable
    return cmd


def run_tests(command: Sequence[str], cwd: Path, mutant: str | None, timeout: float) -> bool:
    return run_tests_output(command, cwd, mutant, timeout)[0]


def run_tests_output(
    command: Sequence[str], cwd: Path, mutant: str | None, timeout: float
) -> tuple[bool, str]:
    env = dict(os.environ)
    env.pop(MUTANT_ENV, None)
    if mutant:
        env[MUTANT_ENV] = mutant
    try:
        proc = subprocess.run(resolve_command(command), cwd=cwd, env=env, timeout=timeout,
                              capture_output=True, text=True, check=False)
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s"
    return proc.returncode == 0, (proc.stdout + proc.stderr)[-2000:]


def mutate(
    factory: Callable[[], App], command: Sequence[str], cwd: Path,
    jobs: int = 4, timeout: float = 300.0, scenarios: Sequence[Scenario] = (),
) -> MutationResult:
    """Scenarios from the requirements run first, in process; the test command runs
    only for mutants the scenarios do not already kill."""
    ok, output = run_tests_output(command, cwd, None, timeout)
    if not ok:
        raise BaselineError(
            f"the test command fails without any mutant: {' '.join(command)}\n{output}"
        )
    if baseline := run_scenarios(factory, scenarios):
        raise BaselineError(
            "scenarios fail without any mutant: " + ", ".join(d.subject for d in baseline)
        )
    app = factory()
    candidates = mutants(app.reactions)
    valid = [m for m in candidates if _valid(factory, m.key)]
    invalid = [m for m in candidates if m not in valid]
    by_scenario = {m.key for m in valid if scenarios and _with_mutant(
        m.key, lambda: bool(run_scenarios(factory, scenarios)))}
    remaining = [m for m in valid if m.key not in by_scenario]
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        passed = dict(zip(
            (m.key for m in remaining),
            pool.map(lambda m: run_tests(command, cwd, m.key, timeout), remaining),
            strict=True,
        ))
    killed = [m for m in valid if m.key in by_scenario or not passed[m.key]]
    survived = [m for m in valid if m.key not in by_scenario and passed[m.key]]
    diags = [Diagnostic("CS501", m.key, f"tests pass after: {m.description}", "mutate")
             for m in survived]
    return MutationResult(killed, survived, invalid, diags)
