"""Scenarios: concrete behaviors the requirements owner says must (or must not) happen.

A scenario is a sequence of entry invocations from a fresh app. Every step but the
last must commit; the last must end as ``outcome``: ``committed`` for behavior that
must be possible, ``rejected`` for behavior that must be impossible, or ``settles``
when either is acceptable as long as nothing breaks (no crash, contract or invariant
violation). ``expect`` then compares query results exactly.

Scenarios live in the requirements module, which agents cannot edit, so they pin
down intent the way tests written by the implementing agent cannot.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from .concept import Action, Query
from .diagnostics import Diagnostic
from .engine import App, FlowError


@dataclass(frozen=True)
class Step:
    action: Any  # Action descriptor
    inputs: Mapping[str, Any]

    def render(self) -> str:
        args = ", ".join(f"{k}={v!r}" for k, v in self.inputs.items())
        return f"{self.action.id}({args})"


def step(act: Action, /, **inputs: Any) -> Step:
    return Step(act, inputs)


@dataclass(frozen=True)
class Expect:
    query: Any  # Query descriptor
    inputs: Mapping[str, Any]
    rows: list[dict[str, Any]]


def expect(q: Query, rows: list[dict[str, Any]], /, **inputs: Any) -> Expect:
    return Expect(q, inputs, rows)


Outcome = Literal["committed", "rejected", "settles"]


@dataclass(frozen=True)
class Scenario:
    name: str
    steps: tuple[Step, ...]
    outcome: Outcome = "committed"
    expect: tuple[Expect, ...] = field(default_factory=tuple)

    def __init__(
        self, name: str, steps: Iterable[Step], *,
        outcome: Outcome = "committed",
        expect: Iterable[Expect] = (),
    ) -> None:
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "steps", tuple(steps))
        object.__setattr__(self, "outcome", outcome)
        object.__setattr__(self, "expect", tuple(expect))


def run_scenarios(factory: Callable[[], App], scenarios: Iterable[Scenario]) -> list[Diagnostic]:
    diags: list[Diagnostic] = []
    for sc in scenarios:
        problem = _run(factory, sc)
        if problem is not None:
            message, trace = problem
            steps = [f"  {i}. {s.render()}" for i, s in enumerate(sc.steps, 1)]
            diags.append(Diagnostic("CS603", sc.name, message, "scenario",
                                    ("steps:", *steps, *trace)))
    return diags


def _run(factory: Callable[[], App], sc: Scenario) -> tuple[str, tuple[str, ...]] | None:
    app = factory()
    last = len(sc.steps)
    for i, s in enumerate(sc.steps, 1):
        try:
            flow = app.invoke(s.action, **s.inputs)
        except FlowError as exc:
            return (f"step {i} failed: {exc.detail}",
                    ("flow:", *exc.flow.explain().splitlines()))
        wanted = sc.outcome if i == last else "committed"
        if wanted != "settles" and flow.status != wanted:
            why = f" by {flow.rejected_by}: {flow.reason}" if flow.rejected else ""
            return (f"step {i} was {flow.status}{why}, expected {wanted}",
                    ("flow:", *flow.explain().splitlines()))
    for e in sc.expect:
        rows = app.query(e.query, **e.inputs)
        if rows != e.rows:
            return (f"{e.query.id} returned unexpected rows",
                    (f"expected: {e.rows!r}", f"actual:   {rows!r}"))
    return None
