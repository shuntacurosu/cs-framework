"""Reactions: declarative rules that are the only way concepts affect each other.

    Reaction(
        "RegisterOnSignup",
        when=[When(Web.request, path="/signup", name=v.name).out(request=v.req)],
        where=[Where(User.by_name, name=v.name).out(user=v.existing)],  # optional
        then=[Then(User.register, name=v.name)],
    )

Values in patterns are literals (must be equal) or variables (``v.x``) that bind on
first occurrence and must agree on every later one.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .concept import Action, Member, Query


class Var:
    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Var) and other.name == self.name

    def __hash__(self) -> int:
        return hash(("csfw.Var", self.name))

    def __repr__(self) -> str:
        return f"?{self.name}"


class _VarFactory:
    """``v.name`` creates ``Var("name")``."""

    def __getattr__(self, name: str) -> Var:
        if name.startswith("__"):
            raise AttributeError(name)
        return Var(name)


v = _VarFactory()


class _Clause:
    __slots__ = ("inputs", "member", "outputs")

    def __init__(
        self, member: Member, inputs: Mapping[str, Any], outputs: Mapping[str, Any]
    ) -> None:
        self.member = member
        self.inputs = dict(inputs)
        self.outputs = dict(outputs)

    def vars(self) -> set[Var]:
        return {x for x in [*self.inputs.values(), *self.outputs.values()] if isinstance(x, Var)}


class When(_Clause):
    """Matches a completed action: its inputs and (optionally) the outcome fields."""

    __slots__ = ()

    def __init__(self, act: Action, /, **inputs: Any) -> None:
        super().__init__(act, inputs, {})

    def out(self, **outputs: Any) -> When:
        clone = When(self.member, **self.inputs)  # type: ignore[arg-type]
        clone.outputs = {**self.outputs, **outputs}
        return clone

    def replace(self, inputs: Mapping[str, Any], outputs: Mapping[str, Any]) -> When:
        clone = When(self.member, **inputs)  # type: ignore[arg-type]
        clone.outputs = dict(outputs)
        return clone


class Where(_Clause):
    """Runs a query with bound inputs; each returned row extends the bindings."""

    __slots__ = ()

    def __init__(self, q: Query, /, **inputs: Any) -> None:
        super().__init__(q, inputs, {})

    def out(self, **outputs: Any) -> Where:
        clone = Where(self.member, **self.inputs)  # type: ignore[arg-type]
        clone.outputs = {**self.outputs, **outputs}
        return clone


class Then(_Clause):
    """Invokes an action with arguments built from literals and bound variables."""

    __slots__ = ()

    def __init__(self, act: Action, /, **args: Any) -> None:
        super().__init__(act, args, {})


class Reject:
    """Abort the whole flow: nothing it did is committed. Use for forbidden situations."""

    __slots__ = ("reason",)

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def __repr__(self) -> str:
        return f"Reject({self.reason!r})"


ThenItem = Then | Reject


class Reaction:
    __slots__ = ("doc", "fresh", "name", "then", "when", "where")

    def __init__(
        self,
        name: str,
        *,
        when: Iterable[When],
        then: Iterable[ThenItem],
        where: Iterable[Where] = (),
        fresh: Iterable[Var] = (),
        doc: str = "",
    ) -> None:
        self.name = name
        self.when = tuple(when)
        self.where = tuple(where)
        self.then = tuple(then)
        self.fresh = tuple(fresh)
        self.doc = doc

    def replace(self, **changes: Any) -> Reaction:
        fields = {
            "when": self.when,
            "where": self.where,
            "then": self.then,
            "fresh": self.fresh,
            "doc": self.doc,
        }
        name = changes.pop("name", self.name)
        fields.update(changes)
        return Reaction(name, **fields)

    def __repr__(self) -> str:
        return f"<Reaction {self.name}>"
