"""A compact, complete rendering of an application: the cheapest way for an agent
to load the whole design into context without reading the code."""

from __future__ import annotations

from typing import Any

from . import _types
from .concept import Concept, Member
from .engine import App
from .reaction import Reaction, Reject, Then, Var, When, Where


def _value(x: Any) -> str:
    return repr(x) if not isinstance(x, Var) else f"?{x.name}"


def _args(values: dict[str, Any]) -> str:
    return ", ".join(f"{k}: {_value(val)}" for k, val in values.items())


def _signature(m: Member) -> str:
    sig = m.signature
    params = ", ".join(
        f"{p.name}: {_types.describe(p.annotation)}" + ("" if p.required else f" = {p.default!r}")
        for p in sig.params.values()
    )
    outs = " | ".join(
        f"{o.name}{{{', '.join(f'{k}: {_types.describe(t)}' for k, t in o.fields.items())}}}"
        for o in sig.outcomes
    )
    if m.kind == "query":
        outs = f"[{outs}]"
    return f"{m.kind} {m.name}({params}) -> {outs}"


def _purpose(cls: type[Concept]) -> str:
    doc = (cls.__doc__ or "").strip().splitlines()
    return doc[0] if doc else "(no purpose)"


def render_text(app: App) -> str:
    lines: list[str] = []
    for inst in app.concepts:
        cls = type(inst)
        lines.append(f"concept {cls.__name__}: {_purpose(cls)}")
        for m in cls.csfw_members().values():
            lines.append(f"  {_signature(m)}")
        for name, fn in cls.csfw_invariants().items():
            doc = (fn.__doc__ or "").strip().splitlines()
            lines.append(f"  invariant {name}" + (f": {doc[0]}" if doc else ""))
    lines.append("entry " + ", ".join(e.id for e in app.entry))
    for inv in app.invariants:
        lines.append(f"invariant {inv.name}" + (f": {inv.doc}" if inv.doc else ""))
    for r in app.reactions:
        lines.append("")
        lines.extend(_reaction_lines(r))
    return "\n".join(lines)


def _reaction_lines(r: Reaction) -> list[str]:
    head = f"reaction {r.name}" + (f"  # {r.doc}" if r.doc else "")
    lines = [head]
    for w in r.when:
        lines.append(f"  when {_clause(w)}")
    for wh in r.where:
        lines.append(f"  where {_clause(wh)}")
    if r.fresh:
        lines.append("  fresh " + ", ".join(f"?{x.name}" for x in r.fresh))
    for t in r.then:
        lines.append(f"  then reject {t.reason!r}" if isinstance(t, Reject)
                     else f"  then {t.member.id}({_args(t.inputs)})")
    return lines


def _clause(c: When | Where | Then) -> str:
    text = f"{c.member.id}({_args(c.inputs)})"
    if c.outputs:
        text += f" => ({_args(c.outputs)})"
    return text


def render_json(app: App) -> dict[str, Any]:
    def clause(c: When | Where | Then) -> dict[str, Any]:
        return {"member": c.member.id, "inputs": {k: _value(x) for k, x in c.inputs.items()},
                "outputs": {k: _value(x) for k, x in c.outputs.items()}}

    return {
        "concepts": [
            {"name": type(inst).__name__, "purpose": _purpose(type(inst)),
             "members": [_signature(m) for m in type(inst).csfw_members().values()],
             "invariants": list(type(inst).csfw_invariants())}
            for inst in app.concepts
        ],
        "entry": [e.id for e in app.entry],
        "invariants": [{"name": i.name, "doc": i.doc} for i in app.invariants],
        "reactions": [
            {"name": r.name, "doc": r.doc,
             "when": [clause(w) for w in r.when], "where": [clause(w) for w in r.where],
             "fresh": [x.name for x in r.fresh],
             "then": [{"reject": t.reason} if isinstance(t, Reject) else clause(t)
                      for t in r.then if isinstance(t, (Then, Reject))]}
            for r in app.reactions
        ],
    }
