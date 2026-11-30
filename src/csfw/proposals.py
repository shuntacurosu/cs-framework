"""Counterexamples become proposed regression scenarios; the user decides.

`csfw explore` records every shortest counterexample it finds. The agent then fixes
the bug and the counterexample disappears from later runs, but the proposal stays
until the user adopts it into the requirements, where the agent cannot remove it.
That is how a bug, once found, is kept from ever coming back without the implementing
agent getting to decide what the specification says.

The store is JSON (accumulating, deterministic); the ``.py`` file next to it is
regenerated from the store each time, ready to copy into ``SCENARIOS``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .explore import Counterexample
from .scenario import Scenario

HEADER = '''"""Proposed regression scenarios found by `csfw explore` (generated; do not edit).

Each entry is a shortest sequence of requests that once broke the app. To adopt one,
copy it into the requirements module's SCENARIOS and decide its outcome:
"settles" (it must not break), "rejected" (it must be impossible) or "committed"
(it must succeed), optionally adding expect=[...] for the exact result.
"""
'''


@dataclass(frozen=True)
class ProposedStep:
    module: str
    concept: str
    action: str
    inputs: dict[str, Any]

    @property
    def action_id(self) -> str:
        return f"{self.concept}/{self.action}"


@dataclass(frozen=True)
class Proposal:
    key: str
    code: str
    subject: str
    detail: str
    steps: tuple[ProposedStep, ...]

    def signature(self) -> tuple[tuple[str, str], ...]:
        return tuple((s.action_id, _canonical(s.inputs)) for s in self.steps)


def _canonical(inputs: Any) -> str:
    return json.dumps(inputs, sort_keys=True, default=repr)


def from_counterexample(cx: Counterexample) -> Proposal:
    steps = tuple(
        ProposedStep(act.owner.__module__, act.owner.__name__, act.name, dict(inputs))
        for act, inputs in cx.steps
    )
    basis = json.dumps([cx.code, cx.subject, [(s.action_id, s.inputs) for s in steps]],
                       sort_keys=True, default=repr)
    key = hashlib.sha256(basis.encode()).hexdigest()[:12]
    return Proposal(key, cx.code, cx.subject, cx.detail.splitlines()[0], steps)


def _store(py_path: Path) -> Path:
    return py_path.with_suffix(".json")


def load(py_path: Path) -> list[Proposal]:
    store = _store(py_path)
    if not store.is_file():
        return []
    raw = json.loads(store.read_text(encoding="utf-8"))
    return [Proposal(p["key"], p["code"], p["subject"], p["detail"],
                     tuple(ProposedStep(**s) for s in p["steps"])) for p in raw]


def record(py_path: Path, counterexamples: Iterable[Counterexample]) -> list[Proposal]:
    """Add new counterexamples to the store, rewrite the .py file, return the new ones."""
    existing = load(py_path)
    known = {p.key for p in existing}
    new = [p for p in map(from_counterexample, counterexamples) if p.key not in known]
    if not new:
        return []
    proposals = [*existing, *new]
    py_path.parent.mkdir(parents=True, exist_ok=True)
    _store(py_path).write_text(
        json.dumps([asdict(p) for p in proposals], indent=1, default=repr) + "\n",
        encoding="utf-8")
    py_path.write_text(render(proposals), encoding="utf-8")
    return new


def render(proposals: Sequence[Proposal]) -> str:
    imports = sorted({(s.module, s.concept) for p in proposals for s in p.steps})
    lines = [HEADER, "from csfw.scenario import Scenario, step"]
    lines += [f"from {module} import {concept}" for module, concept in imports]
    lines += ["", "PROPOSED = ["]
    for p in proposals:
        lines.append(f"    # {p.code} {p.subject}: {p.detail}")
        lines.append(f"    Scenario({f'explore {p.key}: {p.code} {p.subject}'!r}, [")
        for s in p.steps:
            args = ", ".join(f"{k}={v!r}" for k, v in s.inputs.items())
            lines.append(f"        step({s.concept}.{s.action}{', ' + args if args else ''}),")
        lines.append('    ], outcome="settles"),')
    lines.append("]")
    return "\n".join(lines) + "\n"


def pending(py_path: Path, scenarios: Iterable[Scenario]) -> list[Proposal]:
    """Proposals whose steps are not yet the steps of any requirement scenario."""
    adopted = {
        tuple((st.action.id, _canonical(dict(st.inputs))) for st in sc.steps)
        for sc in scenarios
    }
    return [p for p in load(py_path) if p.signature() not in adopted]
