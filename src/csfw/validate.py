"""Static checks over concepts, reactions and entries (CS1xx, CS2xx)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from . import _types
from .concept import Action, Concept, DefinitionError, Member, Query
from .diagnostics import Diagnostic
from .reaction import Reaction, Reject, Then, Var, When, Where


def validate(
    concepts: Iterable[Concept], reactions: Iterable[Reaction], entry: Iterable[Member]
) -> list[Diagnostic]:
    return _Validator(list(concepts), list(reactions), list(entry)).run()


class _Validator:
    def __init__(
        self, concepts: list[Concept], reactions: list[Reaction], entry: list[Member]
    ) -> None:
        self.concepts = concepts
        self.reactions = reactions
        self.entry = entry
        self.diags: list[Diagnostic] = []
        self.classes: dict[type[Concept], Concept] = {}
        self.broken: set[Member] = set()

    def emit(self, code: str, subject: str, message: str, location: str = "") -> None:
        self.diags.append(Diagnostic(code, subject, message, location))

    def run(self) -> list[Diagnostic]:
        for inst in self.concepts:
            cls = type(inst)
            if cls in self.classes:
                self.emit("CS114", cls.__name__, f"{cls.__name__} is registered twice")
            self.classes[cls] = inst
            for member in cls.csfw_members().values():
                try:
                    _ = member.signature
                except DefinitionError as exc:
                    self.broken.add(member)
                    self.emit("CS100", member.id, str(exc))
        for e in self.entry:
            if not isinstance(e, Action):
                self.emit("CS112", repr(e), f"{e!r} is not an @action")
            elif e.owner not in self.classes:
                self.emit("CS112", e.id, f"entry {e.id} belongs to an unregistered concept")
        seen: set[str] = set()
        for r in self.reactions:
            if r.name in seen:
                self.emit("CS108", r.name, f"reaction name '{r.name}' is used twice")
            seen.add(r.name)
            self._reaction(r)
        self._graph()
        return self.diags

    # -- reactions -------------------------------------------------------

    def _usable(self, member: Member, want: type[Member], loc: str, subject: str) -> bool:
        if not isinstance(member, want):
            kind = "query" if want is Query else "action"
            self.emit("CS113", subject, f"{member!r} used where a {kind} is required", loc)
            return False
        if member.owner not in self.classes:
            self.emit(
                "CS101", subject,
                f"{member.id} belongs to {member.owner.__name__ if member.owner else '?'}, "
                f"which is not registered", loc,
            )
            return False
        return member not in self.broken

    def _reaction(self, r: Reaction) -> None:
        loc = f"reaction {r.name}"
        if not r.when or not r.then:
            self.emit("CS111", r.name, "reaction needs at least one when and one then", loc)
        bound: dict[Var, Any] = {}
        fresh = set(r.fresh)
        for i, w in enumerate(r.when):
            self._when(r, w, f"{loc} when[{i}]", bound, fresh)
        for i, wh in enumerate(r.where):
            self._where(r, wh, f"{loc} where[{i}]", bound, fresh)
        for var in r.fresh:
            bound[var] = str
        used: set[Var] = set()
        for i, t in enumerate(r.then):
            if isinstance(t, Reject):
                continue
            self._then(r, t, f"{loc} then[{i}]", bound)
            used |= t.vars()
        for wh in r.where:
            used |= {x for x in wh.inputs.values() if isinstance(x, Var)}
        for var in r.fresh:
            if var not in used:
                self.emit("CS110", f"{r.name}:{var.name}",
                          f"fresh variable {var!r} is never used", loc)

    def _when(
        self, r: Reaction, w: When, loc: str, bound: dict[Var, Any], fresh: set[Var]
    ) -> None:
        if not self._usable(w.member, Action, loc, r.name):
            return
        sig = w.member.signature
        for name, value in w.inputs.items():
            param = sig.params.get(name)
            if param is None:
                self.emit("CS102", f"{r.name}:{w.member.id}.{name}",
                          f"{w.member.id} has no input '{name}' (has {sorted(sig.params)})", loc)
                continue
            self._pattern(r, value, param.annotation, f"{w.member.id} input '{name}'",
                          loc, bound, fresh)
        if not w.outputs:
            return
        fields = sig.output_fields()
        unknown = [k for k in w.outputs if k not in fields]
        for k in unknown:
            self.emit("CS103", f"{r.name}:{w.member.id}.{k}",
                      f"no outcome of {w.member.id} has field '{k}' "
                      f"(outcomes: {_outcome_summary(sig.outcomes)})", loc)
        if unknown:
            return
        matching = [o for o in sig.outcomes if set(w.outputs) <= set(o.fields)]
        if not matching:
            self.emit("CS109", f"{r.name}:{w.member.id}",
                      f"fields {sorted(w.outputs)} are not all in one outcome "
                      f"({_outcome_summary(sig.outcomes)})", loc)
            return
        if len(matching) > 1:
            self.emit("CS115", f"{r.name}:{w.member.id}",
                      f"fields {sorted(w.outputs)} match outcomes "
                      f"{[o.name for o in matching]}; it would fire for all of them", loc)
        for name, value in w.outputs.items():
            self._pattern(r, value, matching[0].fields[name],
                          f"{w.member.id} output '{name}'", loc, bound, fresh)

    def _where(
        self, r: Reaction, wh: Where, loc: str, bound: dict[Var, Any], fresh: set[Var]
    ) -> None:
        if not self._usable(wh.member, Query, loc, r.name):
            return
        sig = wh.member.signature
        self._arguments(r, wh.member, wh.inputs, loc, bound)
        row = sig.outcomes[0]
        for name, value in wh.outputs.items():
            if name not in row.fields:
                self.emit("CS103", f"{r.name}:{wh.member.id}.{name}",
                          f"rows of {wh.member.id} have no field '{name}' "
                          f"(fields: {sorted(row.fields)})", loc)
                continue
            self._pattern(r, value, row.fields[name], f"{wh.member.id} row '{name}'",
                          loc, bound, fresh)

    def _then(self, r: Reaction, t: Then, loc: str, bound: dict[Var, Any]) -> None:
        if self._usable(t.member, Action, loc, r.name):
            self._arguments(r, t.member, t.inputs, loc, bound)

    def _arguments(
        self, r: Reaction, member: Member, args: Mapping[str, Any], loc: str,
        bound: dict[Var, Any],
    ) -> None:
        sig = member.signature
        for name, value in args.items():
            param = sig.params.get(name)
            if param is None:
                self.emit("CS102", f"{r.name}:{member.id}.{name}",
                          f"{member.id} has no input '{name}' (has {sorted(sig.params)})", loc)
                continue
            what = f"{member.id} input '{name}'"
            if isinstance(value, Var):
                if value not in bound:
                    self.emit("CS105", f"{r.name}:{value.name}",
                              f"{value!r} is passed to {what} but never bound", loc)
                elif _types.assignable(bound[value], param.annotation) is False:
                    self.emit("CS107", f"{r.name}:{value.name}",
                              f"{value!r} has type {_types.describe(bound[value])} but {what} "
                              f"expects {_types.describe(param.annotation)}", loc)
            elif err := _types.check(value, param.annotation, what):
                self.emit("CS106", f"{r.name}:{member.id}.{name}", err, loc)
        for name, param in sig.params.items():
            if param.required and name not in args:
                self.emit("CS104", f"{r.name}:{member.id}.{name}",
                          f"{member.id} requires input '{name}'", loc)

    def _pattern(
        self, r: Reaction, value: Any, annotation: Any, what: str, loc: str,
        bound: dict[Var, Any], fresh: set[Var],
    ) -> None:
        if isinstance(value, Var):
            if value in fresh:
                self.emit("CS110", f"{r.name}:{value.name}",
                          f"fresh variable {value!r} is also bound by {what}", loc)
                return
            if value in bound:
                if _types.assignable(bound[value], annotation) is False and \
                        _types.assignable(annotation, bound[value]) is False:
                    self.emit("CS107", f"{r.name}:{value.name}",
                              f"{value!r} is {_types.describe(bound[value])} elsewhere but "
                              f"{what} is {_types.describe(annotation)}; it can never match",
                              loc)
            else:
                bound[value] = annotation
        elif err := _types.check(value, annotation, what):
            self.emit("CS106", f"{r.name}:{what}", err, loc)

    # -- graph -----------------------------------------------------------

    def _graph(self) -> None:
        invoked: set[Member] = set()
        observed: dict[Member, set[str]] = {}
        touched: set[type[Concept]] = set()
        for r in self.reactions:
            members = [*(c.member for c in r.when), *(c.member for c in r.where),
                       *(t.member for t in r.then if isinstance(t, Then))]
            touched.update(m.owner for m in members if m.owner is not None)
            for w in r.when:
                if not isinstance(w.member, Action) or w.member in self.broken:
                    continue
                outcomes = w.member.signature.outcomes
                names = {o.name for o in outcomes if set(w.outputs) <= set(o.fields)}
                observed.setdefault(w.member, set()).update(names)
            invoked.update(t.member for t in r.then if isinstance(t, Then))
        entries = set(self.entry)
        touched |= {e.owner for e in self.entry if e.owner}
        for cls in self.classes:
            if cls not in touched:
                self.emit("CS203", cls.__name__,
                          f"{cls.__name__} is not used by any reaction or entry")
                continue
            for act in cls.csfw_actions().values():
                if act in self.broken:
                    continue
                if act not in entries and act not in invoked:
                    self.emit("CS201", act.id,
                              f"{act.id} is never invoked by a reaction and is not an entry")
                    continue
                outcomes = act.signature.outcomes
                if len(outcomes) < 2 or act in entries:
                    continue
                seen = observed.get(act, set())
                if not seen:
                    continue  # no reaction looks at any outcome: the action is terminal
                for o in outcomes:
                    if o.name not in seen:
                        self.emit("CS202", f"{act.id}:{o.name}",
                                  f"{act.id} can return {o.name} {sorted(o.fields)} "
                                  f"but no reaction handles it")


def _outcome_summary(outcomes: Iterable[Any]) -> str:
    return ", ".join(f"{o.name}{sorted(o.fields)}" for o in outcomes)
