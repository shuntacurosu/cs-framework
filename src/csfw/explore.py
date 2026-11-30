"""Bounded exhaustive exploration of the real implementation (CS4xx).

This is explicit-state model checking without a model. Starting from the initial
state, every entry action is tried with every input drawn from small domains, to a
fixed depth, deduplicating states. Because the search is breadth-first, the first
counterexample found for each problem is a shortest one.

Inputs come from the annotation (Literal, bool, small ints, a few strings) plus
output values of earlier flows whose field name equals the parameter name, so an id
returned as ``task`` is fed back into a later ``task`` input. Reactions guide which
inputs matter: literals in a when pattern are fixed, its variables are varied.
"""

from __future__ import annotations

import itertools
import math
import pickle
import random
import types
import zlib
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Union, get_args, get_origin, is_typeddict

from . import _types
from .concept import Action
from .diagnostics import Diagnostic
from .engine import App, Flow, FlowError
from .reaction import Var

_UNIONS: tuple[Any, ...] = (Union, types.UnionType)


@dataclass
class ExploreConfig:
    depth: int = 3
    max_states: int = 5000
    max_inputs: int = 64
    domains: Mapping[str, list[Any]] = field(default_factory=dict)  # "Concept/action.param"


@dataclass(frozen=True)
class Counterexample:
    """A shortest sequence of entry invocations that ends in a bug."""

    code: str
    subject: str
    detail: str
    steps: tuple[tuple[Any, dict[str, Any]], ...]  # (Action, inputs)


@dataclass
class ExploreResult:
    diagnostics: list[Diagnostic]
    states: int
    flows: int
    fired: set[str]
    truncated: bool
    skipped: list[str]
    counterexamples: list[Counterexample] = field(default_factory=list)

    def summary(self) -> str:
        bound = " (state limit reached; raise max_states)" if self.truncated else ""
        skipped = f"; skipped entries with ungeneratable inputs: {self.skipped}" \
            if self.skipped else ""
        return f"explored {self.states} states / {self.flows} flows{bound}{skipped}"


Step = tuple[Action, dict[str, Any]]
Pool = dict[str, list[Any]]


def explore(factory: Callable[[], App], cfg: ExploreConfig | None = None) -> ExploreResult:
    cfg = cfg or ExploreConfig()
    app = factory()
    root = app.snapshot()
    seen = {_fingerprint(app)}
    frontier: deque[tuple[dict[str, Any], list[Step], Pool]] = deque([(root, [], {})])
    failures: dict[tuple[str, str], Diagnostic] = {}
    found: list[Counterexample] = []
    fired: set[str] = set()
    flows = 0
    truncated = False
    skipped: set[str] = set()

    while frontier:
        snap, path, pool = frontier.popleft()
        if len(path) >= cfg.depth:
            continue
        for act in app.entry:
            candidates = _inputs(act, cfg, pool, app)
            if candidates is None:
                skipped.add(act.id)
                continue
            for inputs in candidates:
                app.restore(snap)
                steps = [*path, (act, inputs)]
                flows += 1
                try:
                    flow = app.invoke(act, **inputs)
                except FlowError as exc:
                    fired.update(exc.flow.fired)
                    key = (exc.code, exc.subject)
                    if key not in failures:
                        found.append(Counterexample(exc.code, exc.subject, exc.detail,
                                                    tuple(steps)))
                        failures[key] = Diagnostic(
                            exc.code, exc.subject, exc.detail, "explore",
                            tuple(_trace(steps, exc)),
                        )
                    continue
                fired.update(flow.fired)
                fp = _fingerprint(app)
                if fp in seen:
                    continue
                if len(seen) >= cfg.max_states:
                    truncated = True
                    continue
                seen.add(fp)
                frontier.append((app.snapshot(), steps, _grow(pool, flow)))

    diags = list(failures.values())
    for r in app.reactions:
        if r.name not in fired:
            diags.append(Diagnostic(
                "CS406", r.name,
                f"reaction {r.name} never fired within depth {cfg.depth}", "explore"))
    return ExploreResult(diags, len(seen), flows, fired, truncated, sorted(skipped), found)


def _trace(steps: list[Step], exc: FlowError) -> list[str]:
    lines = ["counterexample (shortest, from the initial state):"]
    for i, (act, inputs) in enumerate(steps, 1):
        args = ", ".join(f"{k}={v!r}" for k, v in inputs.items())
        lines.append(f"  {i}. app.invoke({act.owner.__name__ if act.owner else '?'}."
                     f"{act.name}, {args})")
    lines.append("failing flow:")
    lines.extend("  " + line for line in exc.flow.explain().splitlines())
    return lines


def _fingerprint(app: App) -> bytes:
    parts: list[bytes] = []
    for inst in app.concepts:
        try:
            parts.append(pickle.dumps(vars(inst), protocol=pickle.HIGHEST_PROTOCOL))
        except Exception:
            parts.append(repr(vars(inst)).encode())
    return b"\x00".join(parts)


def _grow(pool: Pool, flow: Flow) -> Pool:
    """Remember output values by field name, newest last, so that ids produced by
    one flow can be passed to a later one through a parameter of the same name."""
    grown = {k: list(vals) for k, vals in pool.items()}
    for rec in flow.records:
        for field_name, value in rec.output.items():
            if isinstance(value, (str, int)) and not isinstance(value, bool):
                vals = grown.setdefault(field_name, [])
                if value in vals:
                    vals.remove(value)
                vals.append(value)
    return grown


def _inputs(
    act: Action, cfg: ExploreConfig, pool: Pool, app: App
) -> list[dict[str, Any]] | None:
    """Candidate inputs for an entry action.

    Reactions say which inputs matter: for every when clause on this action, its
    literals are fixed and only its variable-bound inputs vary (others keep their
    defaults). A generic sample over all inputs is added on top.
    """
    params = act.signature.params
    full: dict[str, list[Any]] = {}
    for name, param in params.items():
        override = cfg.domains.get(f"{act.id}.{name}")
        values = list(override) if override is not None else _domain(param.annotation)
        values += [x for x in pool.get(name, [])[-3:] if _types.check(x, param.annotation) is None]
        if not values:
            return None
        full[name] = _unique(values)
    plans: list[dict[str, list[Any]]] = []
    for r in app.reactions:
        for w in r.when:
            if w.member is not act:
                continue
            plan: dict[str, list[Any]] = {}
            for name, param in params.items():
                if name in w.inputs and not isinstance(w.inputs[name], Var):
                    plan[name] = [w.inputs[name]]
                elif name in w.inputs or param.required:
                    plan[name] = full[name]
                else:
                    plan[name] = [param.default]
            if plan not in plans:
                plans.append(plan)
    chosen: dict[tuple[Any, ...], dict[str, Any]] = {}
    budgets = [(plan, cfg.max_inputs) for plan in plans]
    budgets.append((full, max(1, cfg.max_inputs // 4) if plans else cfg.max_inputs))
    for plan, budget in budgets:
        for combo in _sample(act.id, list(plan.values()), budget):
            inputs = dict(zip(plan, combo, strict=True))
            chosen.setdefault(tuple(repr(inputs[k]) for k in params), inputs)
    return list(chosen.values())


def _sample(seed: str, domains: list[list[Any]], limit: int) -> list[tuple[Any, ...]]:
    total = math.prod(len(d) for d in domains)
    if total <= limit:
        return list(itertools.product(*domains))
    # Deterministic sample that still covers every value of every parameter.
    rng = random.Random(zlib.crc32(seed.encode()))
    chosen: dict[tuple[int, ...], None] = {}
    for i in range(max(len(d) for d in domains)):
        chosen[tuple(min(i, len(d) - 1) for d in domains)] = None
    attempts = 0
    while len(chosen) < limit and attempts < limit * 20:
        attempts += 1
        chosen[tuple(rng.randrange(len(d)) for d in domains)] = None
    return [tuple(d[i] for d, i in zip(domains, idx, strict=True)) for idx in chosen]


def _domain(tp: Any) -> list[Any]:
    origin = get_origin(tp)
    if tp is type(None) or tp is None:
        return [None]
    if origin is Literal:
        return list(get_args(tp))
    if origin in _UNIONS:
        return [v for a in get_args(tp) for v in _domain(a)]
    if tp is bool:
        return [False, True]
    if tp is int:
        return [0, 1]
    if tp is float:
        return [0.0, 1.5]
    if tp is str:
        return ["", "a", "b"]
    if origin is list:
        inner = _domain(get_args(tp)[0]) if get_args(tp) else []
        return [[], [inner[0]]] if inner else [[]]
    if origin is dict:
        return [{}]
    if is_typeddict(tp):
        value: dict[str, Any] = {}
        for k, ftp in _types.typeddict_fields(tp).items():
            if k in tp.__required_keys__:
                d = _domain(ftp)
                if not d:
                    return []
                value[k] = d[0]
        return [value]
    return []


def _unique(values: list[Any]) -> list[Any]:
    out: list[Any] = []
    for v in values:
        if not any(type(v) is type(o) and v == o for o in out):
            out.append(v)
    return out
