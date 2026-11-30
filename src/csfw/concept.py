"""Concepts: independent units of state whose only surface is actions and queries.

The decorators here make malformed concepts impossible to use: signatures are
resolved and validated before anything runs, and every call is checked against
its declared contract.
"""

from __future__ import annotations

import copy
import functools
import inspect
import pickle
import typing
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, get_args, get_origin, is_typeddict

from . import _types


class DefinitionError(TypeError):
    """A concept member is declared in a way the framework cannot check."""


class ContractViolation(Exception):
    """An action or query was called, or returned, outside its declared contract."""


class InvariantViolation(Exception):
    """A concept invariant does not hold."""

    def __init__(self, message: str, subject: str = "") -> None:
        super().__init__(message)
        self.subject = subject


@dataclass(frozen=True)
class Param:
    name: str
    annotation: Any
    required: bool
    default: Any = None


@dataclass(frozen=True)
class Outcome:
    """One possible result shape of an action (or the row shape of a query)."""

    name: str
    typeddict: Any
    fields: Mapping[str, Any]
    required: frozenset[str]

    def check(self, value: Any) -> str | None:
        return _types.check_typeddict(value, self.typeddict, "output")


@dataclass(frozen=True)
class Signature:
    params: Mapping[str, Param]
    outcomes: tuple[Outcome, ...]

    def output_fields(self) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        for outcome in self.outcomes:
            merged.update(outcome.fields)
        return merged


class Member:
    """Base for ``@action`` and ``@query`` descriptors.

    Accessed on the class (``User.register``) it is a reference used in reactions.
    Accessed on an instance it is a checked, callable method.
    """

    kind: ClassVar[str] = "member"

    def __init__(self, fn: Callable[..., Any]) -> None:
        self.fn = fn
        self.name: str = fn.__name__
        self.owner: type[Concept] | None = None
        self.__doc__ = fn.__doc__
        self._signature: Signature | None = None

    def __set_name__(self, owner: type, name: str) -> None:
        self.owner = owner  # type: ignore[assignment]
        self.name = name

    @typing.overload
    def __get__(self, inst: None, owner: type | None = None) -> typing.Self: ...
    @typing.overload
    def __get__(self, inst: object, owner: type | None = None) -> Callable[..., Any]: ...
    def __get__(self, inst: object | None, owner: type | None = None) -> Any:
        if inst is None:
            return self
        return functools.partial(self._call_direct, inst)

    @property
    def id(self) -> str:
        owner = self.owner.__name__ if self.owner else "?"
        return f"{owner}/{self.name}"

    def __repr__(self) -> str:
        return f"<{self.kind} {self.id}>"

    @property
    def signature(self) -> Signature:
        if self._signature is None:
            self._signature = self._resolve()
        return self._signature

    def _resolve(self) -> Signature:
        try:
            hints = typing.get_type_hints(self.fn)
        except Exception as exc:
            raise DefinitionError(f"{self.id}: cannot resolve annotations ({exc})") from exc
        params: dict[str, Param] = {}
        for p in list(inspect.signature(self.fn).parameters.values())[1:]:
            if p.kind is not inspect.Parameter.KEYWORD_ONLY:
                raise DefinitionError(
                    f"{self.id}: parameter '{p.name}' must be keyword-only, because reactions "
                    f"bind arguments by name. Fix: def {self.name}(self, *, {p.name}: ...)"
                )
            if p.name not in hints:
                raise DefinitionError(
                    f"{self.id}: parameter '{p.name}' needs a type annotation so that "
                    f"reactions can be type-checked."
                )
            required = p.default is inspect.Parameter.empty
            params[p.name] = Param(p.name, hints[p.name], required, None if required else p.default)
        if "return" not in hints:
            raise DefinitionError(f"{self.id}: missing return annotation. {self._return_hint()}")
        return Signature(params, self._outcomes(hints["return"]))

    def _return_hint(self) -> str:
        raise NotImplementedError

    def _outcomes(self, ret: Any) -> tuple[Outcome, ...]:
        raise NotImplementedError

    def bind(self, inputs: Mapping[str, Any]) -> dict[str, Any]:
        """Validate inputs against the signature and apply defaults."""
        sig = self.signature
        unknown = sorted(set(inputs) - set(sig.params))
        if unknown:
            raise ContractViolation(
                f"{self.id}: unknown inputs {unknown}; expected {sorted(sig.params)}"
            )
        bound: dict[str, Any] = {}
        for name, param in sig.params.items():
            if name in inputs:
                value = inputs[name]
            elif param.required:
                raise ContractViolation(f"{self.id}: missing required input '{name}'")
            else:
                value = param.default
            if err := _types.check(value, param.annotation, f"{self.id} input '{name}'"):
                raise ContractViolation(err)
            bound[name] = value
        return copy.deepcopy(bound)

    def _call_direct(self, inst: Any, /, *args: Any, **inputs: Any) -> Any:
        if args:
            raise ContractViolation(f"{self.id}: pass inputs by keyword only")
        return self.execute(inst, inputs, verify=True)[0]

    def execute(self, inst: Concept, inputs: Mapping[str, Any], verify: bool) -> tuple[Any, str]:
        raise NotImplementedError


def _as_outcome(td: Any) -> Outcome:
    fields = _types.typeddict_fields(td)
    return Outcome(td.__name__, td, fields, frozenset(td.__required_keys__))


class Action(Member):
    """A state transition. Returns one of the declared outcome TypedDicts."""

    kind = "action"

    def _return_hint(self) -> str:
        return "Fix: annotate with a TypedDict, or a union of TypedDicts for distinct outcomes."

    def _outcomes(self, ret: Any) -> tuple[Outcome, ...]:
        if ret is None or ret is type(None):

            class Done(typing.TypedDict):
                pass

            return (_as_outcome(Done),)
        candidates = get_args(ret) if get_origin(ret) in _types._UNION_ORIGINS else (ret,)
        outcomes: list[Outcome] = []
        for td in candidates:
            if not is_typeddict(td):
                raise DefinitionError(
                    f"{self.id}: return type {_types.describe(td)} is not a TypedDict. "
                    f"{self._return_hint()}"
                )
            outcome = _as_outcome(td)
            for other in outcomes:
                if set(other.fields) == set(outcome.fields):
                    raise DefinitionError(
                        f"{self.id}: outcomes {other.name} and {outcome.name} have the same "
                        f"fields {sorted(outcome.fields)}, so reactions cannot tell them apart. "
                        f"Fix: give each outcome a distinguishing field, e.g. 'error'."
                    )
            outcomes.append(outcome)
        return tuple(outcomes)

    def match_outcome(self, result: Any) -> Outcome:
        errors: list[str] = []
        for outcome in self.signature.outcomes:
            err = outcome.check(result)
            if err is None:
                return outcome
            errors.append(f"{outcome.name}: {err}")
        raise ContractViolation(
            f"{self.id}: returned {result!r}, which matches no declared outcome ("
            + "; ".join(errors)
            + ")"
        )

    def execute(self, inst: Concept, inputs: Mapping[str, Any], verify: bool) -> tuple[Any, str]:
        bound = self.bind(inputs)
        result = self.fn(inst, **bound)
        if result is None:
            result = {}
        outcome = self.match_outcome(result)
        if verify:
            check_concept_invariants(inst)
        return copy.deepcopy(result), outcome.name


class Query(Member):
    """A read-only lookup. Returns a list of row TypedDicts and must not change state."""

    kind = "query"

    def _return_hint(self) -> str:
        return "Fix: annotate with list[SomeRowTypedDict]."

    def _outcomes(self, ret: Any) -> tuple[Outcome, ...]:
        args = get_args(ret)
        if get_origin(ret) is not list or len(args) != 1 or not is_typeddict(args[0]):
            raise DefinitionError(
                f"{self.id}: queries return rows, got {_types.describe(ret)}. {self._return_hint()}"
            )
        return (_as_outcome(args[0]),)

    def execute(self, inst: Concept, inputs: Mapping[str, Any], verify: bool) -> tuple[Any, str]:
        bound = self.bind(inputs)
        before = state_fingerprint(inst) if verify else None
        rows = self.fn(inst, **bound)
        if not isinstance(rows, list):
            raise ContractViolation(f"{self.id}: must return a list of rows, got {rows!r}")
        row = self.signature.outcomes[0]
        for i, r in enumerate(rows):
            if err := row.check(r):
                raise ContractViolation(f"{self.id} row {i}: {err}")
        if before is not None and before != state_fingerprint(inst):
            raise ContractViolation(
                f"{self.id}: query changed concept state. Queries must be read-only; "
                f"move the change into an action."
            )
        return copy.deepcopy(rows), row.name


def action(fn: Callable[..., Any]) -> Any:
    """Declare a concept action (keyword-only, annotated, returns TypedDict outcomes)."""
    return Action(fn)


def query(fn: Callable[..., Any]) -> Any:
    """Declare a read-only concept query returning ``list[RowTypedDict]``."""
    return Query(fn)


_INVARIANT_FLAG = "__csfw_invariant__"


def invariant(fn: Callable[[Any], bool]) -> Callable[[Any], bool]:
    """Declare a predicate over one concept's own state, checked after every action."""
    setattr(fn, _INVARIANT_FLAG, True)
    return fn


class Concept:
    """Base class for concepts. The class docstring states the concept's purpose."""

    @classmethod
    def csfw_members(cls) -> dict[str, Member]:
        found: dict[str, Member] = {}
        for klass in reversed(cls.__mro__):
            for name, value in vars(klass).items():
                if isinstance(value, Member):
                    found[name] = value
        return found

    @classmethod
    def csfw_actions(cls) -> dict[str, Action]:
        return {n: m for n, m in cls.csfw_members().items() if isinstance(m, Action)}

    @classmethod
    def csfw_queries(cls) -> dict[str, Query]:
        return {n: m for n, m in cls.csfw_members().items() if isinstance(m, Query)}

    @classmethod
    def csfw_invariants(cls) -> dict[str, Callable[[Any], bool]]:
        found: dict[str, Callable[[Any], bool]] = {}
        for klass in reversed(cls.__mro__):
            for name, value in vars(klass).items():
                if callable(value) and getattr(value, _INVARIANT_FLAG, False):
                    found[name] = typing.cast(Callable[[Any], bool], value)
        return found


def check_concept_invariants(inst: Concept) -> None:
    for name, fn in type(inst).csfw_invariants().items():
        try:
            ok = fn(inst)
        except Exception as exc:
            raise InvariantViolation(
                f"{type(inst).__name__}.{name} raised {type(exc).__name__}: {exc}",
                f"{type(inst).__name__}.{name}",
            ) from exc
        if not ok:
            doc = (fn.__doc__ or "").strip().splitlines()
            detail = f" ({doc[0]})" if doc else ""
            raise InvariantViolation(
                f"{type(inst).__name__}.{name} does not hold{detail}",
                f"{type(inst).__name__}.{name}",
            )


def state_fingerprint(inst: Concept) -> bytes | None:
    """Byte fingerprint of a concept's state, or None if it cannot be serialized."""
    try:
        return pickle.dumps(vars(inst), protocol=pickle.HIGHEST_PROTOCOL)
    except Exception:
        return None


def snapshot_state(inst: Concept) -> dict[str, Any]:
    return copy.deepcopy(vars(inst))


def restore_state(inst: Concept, snapshot: Mapping[str, Any]) -> None:
    inst.__dict__.clear()
    inst.__dict__.update(copy.deepcopy(dict(snapshot)))
