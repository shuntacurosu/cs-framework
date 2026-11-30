"""The engine: runs flows, records provenance, enforces transactions and invariants.

Execution model
---------------
* The outside world may only invoke *entry* actions (``App.invoke``). Every other
  action runs because a reaction fired; the action log records which one.
* A flow is one entry invocation plus everything reactions trigger from it. Actions
  run one at a time in FIFO order, and reactions are evaluated in declaration order,
  so a flow is fully deterministic.
* A reaction fires at most once per combination of matching records in the flow.
  Its ``where`` queries run against the state at firing time.
* A flow is a transaction. If a ``Reject`` fires, or anything goes wrong, every
  concept is restored to the state before the flow began.
* Concept invariants are checked after every action; application invariants are
  checked when a flow settles, before it commits.
"""

from __future__ import annotations

import os
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from .concept import (
    Action,
    Concept,
    ContractViolation,
    InvariantViolation,
    Member,
    Query,
    restore_state,
    snapshot_state,
)
from .diagnostics import SpecError
from .reaction import Reaction, Reject, Then, Var, When
from .validate import validate

MUTANT_ENV = "CSFW_MUTANT"
_EXPLAIN_LIMIT = 60


@dataclass(frozen=True)
class Record:
    """One completed action in the log."""

    id: int
    action: Any  # the Action descriptor; Any keeps type checkers from binding it
    input: Mapping[str, Any]
    output: Mapping[str, Any]
    outcome: str
    reaction: str | None  # None for the entry invocation
    after: tuple[int, ...]  # ids of the records the reaction matched

    def render(self) -> str:
        by = f"[{self.reaction}] " if self.reaction else ""
        return (f"#{self.id} {by}{self.action.id}{_fmt(self.input)} => "
                f"{self.outcome}{_fmt(self.output)}")


@dataclass
class Flow:
    id: int
    records: list[Record] = field(default_factory=list)
    status: Literal["committed", "rejected"] = "committed"
    reason: str | None = None
    rejected_by: str | None = None
    fired: list[str] = field(default_factory=list)

    @property
    def committed(self) -> bool:
        return self.status == "committed"

    @property
    def rejected(self) -> bool:
        return self.status == "rejected"

    def records_of(self, act: Action, **inputs: Any) -> list[Record]:
        return [r for r in self.records
                if r.action is act and all(r.input.get(k) == val for k, val in inputs.items())]

    def called(self, act: Action, **inputs: Any) -> bool:
        return bool(self.records_of(act, **inputs))

    def output(self, act: Action, **inputs: Any) -> Mapping[str, Any]:
        """Output of the single matching record; raises if there is not exactly one."""
        found = self.records_of(act, **inputs)
        if len(found) != 1:
            raise AssertionError(
                f"expected exactly one {act.id} record, found {len(found)}\n{self.explain()}"
            )
        return found[0].output

    def explain(self) -> str:
        """The causal tree of the flow, for humans and agents alike."""
        children: dict[int | None, list[Record]] = {}
        for rec in self.records:
            parent = max(rec.after) if rec.after else None
            children.setdefault(parent, []).append(rec)
        lines = [f"flow {self.id}: {self.status}"
                 + (f" by {self.rejected_by}: {self.reason}" if self.rejected else "")]

        stack: list[tuple[Record, int | None, int]] = [
            (rec, None, 1) for rec in reversed(children.get(None, []))
        ]
        while stack:
            rec, parent, depth = stack.pop()
            extra = [i for i in rec.after if i != parent]
            also = f"  (also after #{', #'.join(map(str, extra))})" if extra else ""
            indent = "  " * depth if depth <= 12 else "  " * 12 + f"[depth {depth}] "
            lines.append(indent + rec.render() + also)
            stack.extend((c, rec.id, depth + 1) for c in reversed(children.get(rec.id, [])))
        if len(lines) > _EXPLAIN_LIMIT:
            hidden = len(lines) - _EXPLAIN_LIMIT
            lines = [*lines[: _EXPLAIN_LIMIT - 10], f"  ... {hidden} more records ...",
                     *lines[-10:]]
        return "\n".join(lines)


class FlowError(Exception):
    """A flow failed because of a bug (not a modeled rejection). State was rolled back."""

    code = "CS401"

    def __init__(self, message: str, flow: Flow, subject: str = "") -> None:
        self.flow = flow
        self.detail = message
        self.subject = subject
        super().__init__(f"{message}\n{flow.explain()}")


class CrashError(FlowError):
    code = "CS401"


class ContractError(FlowError):
    code = "CS402"


class ConceptInvariantError(FlowError):
    code = "CS403"


class AppInvariantError(FlowError):
    code = "CS404"


class RunawayError(FlowError):
    code = "CS405"


class QueryView:
    """Read-only access to concept state for application invariants."""

    def __init__(self, app: App) -> None:
        self._app = app

    def __call__(self, q: Query, /, **inputs: Any) -> list[dict[str, Any]]:
        return self._app.query(q, **inputs)


@dataclass(frozen=True)
class Invariant:
    """A property of the whole application that must hold whenever a flow settles."""

    name: str
    check: Callable[[QueryView], bool]
    doc: str = ""


class App:
    def __init__(
        self,
        *,
        concepts: Iterable[Concept],
        reactions: Iterable[Reaction],
        entry: Iterable[Action],
        invariants: Iterable[Invariant] = (),
        verify: bool = True,
        max_steps: int = 1000,
    ) -> None:
        self.concepts = list(concepts)
        self.reactions = list(reactions)
        self.entry = list(entry)
        self.invariants = list(invariants)
        self.verify = verify
        self.max_steps = max_steps
        mutant = os.environ.get(MUTANT_ENV)
        if mutant:
            from .mutate import apply_mutant

            self.reactions = apply_mutant(self.reactions, mutant)
        self.diagnostics = validate(self.concepts, self.reactions, self.entry)
        if any(d.severity == "error" for d in self.diagnostics):
            raise SpecError(self.diagnostics, self.concepts)
        self._instances: dict[type[Concept], Concept] = {type(c): c for c in self.concepts}
        self._entry_set = set(self.entry)
        self._fresh: dict[str, int] = {}
        self._flows = 0
        self._next_record = 1

    # -- public API ------------------------------------------------------

    def invoke(self, act: Action, /, **inputs: Any) -> Flow:
        """Run one flow from an entry action. Returns the flow, committed or rejected."""
        if act not in self._entry_set:
            raise ContractViolation(
                f"{act.id} is not an entry action. Only entries may be invoked from outside; "
                f"everything else runs through reactions. Entries: "
                f"{[e.id for e in self.entry]}"
            )
        self._flows += 1
        flow = Flow(self._flows)
        saved = self.snapshot()
        try:
            self._run(flow, act, dict(inputs))
        except BaseException:
            self.restore(saved)
            raise
        if flow.rejected:
            self.restore(saved)
        return flow

    def query(self, q: Query, /, **inputs: Any) -> list[dict[str, Any]]:
        inst = self._instance(q)
        rows, _ = q.execute(inst, inputs, self.verify)
        return rows

    def concept(self, cls: type[Concept]) -> Concept:
        return self._instances[cls]

    def snapshot(self) -> dict[str, Any]:
        return {
            "concepts": {cls: snapshot_state(inst) for cls, inst in self._instances.items()},
            "fresh": dict(self._fresh),
            "next_record": self._next_record,
            "flows": self._flows,
        }

    def restore(self, snap: Mapping[str, Any]) -> None:
        for cls, state in snap["concepts"].items():
            restore_state(self._instances[cls], state)
        self._fresh = dict(snap["fresh"])
        self._next_record = snap["next_record"]

    # -- execution -------------------------------------------------------

    def _instance(self, member: Member) -> Concept:
        assert member.owner is not None
        return self._instances[member.owner]

    def _run(self, flow: Flow, act: Action, inputs: dict[str, Any]) -> None:
        queue: deque[tuple[Action, dict[str, Any], str | None, tuple[int, ...]]] = deque()
        queue.append((act, inputs, None, ()))
        fired: set[tuple[str, tuple[int, ...]]] = set()
        steps = 0
        while queue:
            steps += 1
            if steps > self.max_steps:
                recent = flow.fired[-10:]
                raise RunawayError(
                    f"flow exceeded {self.max_steps} actions; last reactions fired: {recent}",
                    flow, act.id,
                )
            member, args, reaction, after = queue.popleft()
            record = self._execute(flow, member, args, reaction, after)
            flow.records.append(record)
            for r in self.reactions:
                for combo, bindings in self._matches(r, record, flow):
                    key = (r.name, combo)
                    if key in fired:
                        continue
                    fired.add(key)
                    for b in self._where(r, bindings, flow):
                        flow.fired.append(r.name)
                        for item in r.then:
                            if isinstance(item, Reject):
                                flow.status = "rejected"
                                flow.reason = item.reason
                                flow.rejected_by = r.name
                                return
                            queue.append((item.member, _resolve(item, b), r.name, combo))  # type: ignore[arg-type]
        if self.verify:
            self._check_app_invariants(flow)

    def _execute(
        self, flow: Flow, member: Action, args: dict[str, Any], reaction: str | None,
        after: tuple[int, ...],
    ) -> Record:
        inst = self._instance(member)
        try:
            # The record holds the inputs with defaults applied: reactions match on
            # what the action actually received, not on what the caller spelled out.
            args = member.bind(args)
            output, outcome = member.execute(inst, args, self.verify)
        except ContractViolation as exc:
            raise ContractError(f"{exc} (while running {member.id})", flow, member.id) from exc
        except InvariantViolation as exc:
            raise ConceptInvariantError(
                f"{exc} (after {member.id}{_fmt(args)})", flow, exc.subject
            ) from exc
        except Exception as exc:
            raise CrashError(
                f"{member.id}{_fmt(args)} raised {type(exc).__name__}: {exc}", flow,
                f"{member.id}:{type(exc).__name__}",
            ) from exc
        record = Record(self._next_record, member, args, output, outcome, reaction, after)
        self._next_record += 1
        return record

    def _matches(
        self, r: Reaction, record: Record, flow: Flow
    ) -> Iterator[tuple[tuple[int, ...], dict[Var, Any]]]:
        """Every way the reaction's when clauses match, using ``record`` at least once."""
        earlier = flow.records[:-1]
        for i, clause in enumerate(r.when):
            start = _match_clause(clause, record, {})
            if start is None:
                continue
            others = [c for j, c in enumerate(r.when) if j != i]
            for ids, bindings in _complete(others, earlier, start):
                combo = (*ids[:i], record.id, *ids[i:])
                yield combo, bindings

    def _where(self, r: Reaction, bindings: dict[Var, Any], flow: Flow) -> list[dict[Var, Any]]:
        results = [bindings]
        for clause in r.where:
            extended: list[dict[Var, Any]] = []
            for b in results:
                args = {k: (b[x] if isinstance(x, Var) else x) for k, x in clause.inputs.items()}
                inst = self._instance(clause.member)
                try:
                    rows, _ = clause.member.execute(inst, args, self.verify)
                except ContractViolation as exc:
                    raise ContractError(
                        f"{exc} (in reaction {r.name})", flow, clause.member.id
                    ) from exc
                except Exception as exc:
                    raise CrashError(
                        f"{clause.member.id}{_fmt(args)} raised {type(exc).__name__}: {exc} "
                        f"(in reaction {r.name})", flow,
                        f"{clause.member.id}:{type(exc).__name__}",
                    ) from exc
                for row in rows:
                    nb = _match_map(clause.outputs, row, b)
                    if nb is not None:
                        extended.append(nb)
            results = extended
        out: list[dict[Var, Any]] = []
        for b in results:
            b = dict(b)
            for var in r.fresh:
                n = self._fresh.get(var.name, 0) + 1
                self._fresh[var.name] = n
                b[var] = f"{var.name}#{n}"
            out.append(b)
        return out

    def _check_app_invariants(self, flow: Flow) -> None:
        view = QueryView(self)
        for inv in self.invariants:
            try:
                ok = inv.check(view)
            except Exception as exc:
                raise AppInvariantError(
                    f"invariant {inv.name} raised {type(exc).__name__}: {exc}", flow, inv.name
                ) from exc
            if not ok:
                detail = f" ({inv.doc})" if inv.doc else ""
                raise AppInvariantError(
                    f"invariant {inv.name} does not hold{detail}", flow, inv.name
                )


def _match_map(
    pattern: Mapping[str, Any], actual: Mapping[str, Any], bindings: dict[Var, Any]
) -> dict[Var, Any] | None:
    out = bindings
    for key, p in pattern.items():
        if key not in actual:
            return None
        value = actual[key]
        if isinstance(p, Var):
            if p in out:
                if out[p] != value:
                    return None
            else:
                out = {**out, p: value}
        elif p != value:
            return None
    return out


def _match_clause(clause: When, record: Record, bindings: dict[Var, Any]) -> dict[Var, Any] | None:
    if clause.member is not record.action:
        return None
    b = _match_map(clause.inputs, record.input, bindings)
    if b is None:
        return None
    return _match_map(clause.outputs, record.output, b)


def _complete(
    clauses: list[When], records: list[Record], bindings: dict[Var, Any]
) -> Iterator[tuple[tuple[int, ...], dict[Var, Any]]]:
    if not clauses:
        yield (), bindings
        return
    head, rest = clauses[0], clauses[1:]
    for rec in records:
        b = _match_clause(head, rec, bindings)
        if b is None:
            continue
        for ids, final in _complete(rest, records, b):
            yield (rec.id, *ids), final


def _resolve(item: Then, bindings: dict[Var, Any]) -> dict[str, Any]:
    return {k: (bindings[x] if isinstance(x, Var) else x) for k, x in item.inputs.items()}


def _fmt(values: Mapping[str, Any]) -> str:
    return "(" + ", ".join(f"{k}={val!r}" for k, val in values.items()) + ")"
