"""Runtime type checks and a conservative static assignability test.

Only the shapes that appear in action signatures are understood. Anything else is
treated as "unknown" so that checks never produce false positives.
"""

from __future__ import annotations

import types
import typing
from typing import Any, Literal, Union, get_args, get_origin, is_typeddict

_UNION_ORIGINS: tuple[Any, ...] = (Union, types.UnionType)


def describe(tp: Any) -> str:
    """Short, stable rendering of an annotation for messages and specs."""
    if tp is Any:
        return "Any"
    if tp is None or tp is type(None):
        return "None"
    origin = get_origin(tp)
    args = get_args(tp)
    if origin is Literal:
        return " | ".join(repr(a) for a in args)
    if origin in _UNION_ORIGINS:
        return " | ".join(describe(a) for a in args)
    if is_typeddict(tp):
        return tp.__name__
    if origin is not None:
        name = getattr(origin, "__name__", str(origin))
        return f"{name}[{', '.join(describe(a) for a in args)}]"
    return getattr(tp, "__name__", repr(tp))


def check(value: Any, tp: Any, path: str = "value") -> str | None:
    """Return an error message if ``value`` does not conform to ``tp``."""
    if tp is Any or tp is object:
        return None
    if tp is None or tp is type(None):
        return None if value is None else _mismatch(path, tp, value)

    origin = get_origin(tp)
    args = get_args(tp)

    if origin is Literal:
        return None if value in args else f"{path}: expected one of {args!r}, got {value!r}"
    if origin in _UNION_ORIGINS:
        if any(check(value, a, path) is None for a in args):
            return None
        return _mismatch(path, tp, value)
    if is_typeddict(tp):
        return check_typeddict(value, tp, path)
    if origin in (list, set, frozenset):
        if not isinstance(value, origin):
            return _mismatch(path, tp, value)
        if args:
            for i, item in enumerate(value):
                if err := check(item, args[0], f"{path}[{i}]"):
                    return err
        return None
    if origin is tuple:
        if not isinstance(value, tuple):
            return _mismatch(path, tp, value)
        if len(args) == 2 and args[1] is Ellipsis:
            items = [(item, args[0]) for item in value]
        elif len(args) != len(value):
            return f"{path}: expected {len(args)} items, got {len(value)}"
        else:
            items = list(zip(value, args, strict=True))
        for i, (item, item_tp) in enumerate(items):
            if err := check(item, item_tp, f"{path}[{i}]"):
                return err
        return None
    if origin is dict:
        if not isinstance(value, dict):
            return _mismatch(path, tp, value)
        if args:
            key_tp, val_tp = args
            for k, val in value.items():
                if err := check(k, key_tp, f"{path} key {k!r}"):
                    return err
                if err := check(val, val_tp, f"{path}[{k!r}]"):
                    return err
        return None
    if isinstance(tp, type):
        if tp is float:
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        elif tp is int:
            ok = isinstance(value, int) and not isinstance(value, bool)
        else:
            ok = isinstance(value, tp)
        return None if ok else _mismatch(path, tp, value)
    return None  # unknown annotation: do not guess


def check_typeddict(value: Any, td: Any, path: str = "value") -> str | None:
    if not isinstance(value, dict):
        return _mismatch(path, td, value)
    fields = typeddict_fields(td)
    required: frozenset[str] = td.__required_keys__
    missing = sorted(required - value.keys())
    if missing:
        return f"{path}: missing keys {missing} for {td.__name__}"
    extra = sorted(value.keys() - fields.keys())
    if extra:
        return f"{path}: unexpected keys {extra} for {td.__name__}"
    for key, val in value.items():
        if err := check(val, fields[key], f"{path}[{key!r}]"):
            return err
    return None


def typeddict_fields(td: Any) -> dict[str, Any]:
    hints = typing.get_type_hints(td)
    return {k: _strip_required(v) for k, v in hints.items()}


def _strip_required(tp: Any) -> Any:
    origin = get_origin(tp)
    if origin in (typing.Required, typing.NotRequired):
        return get_args(tp)[0]
    return tp


def assignable(src: Any, dst: Any) -> bool | None:
    """Can a value typed ``src`` be passed where ``dst`` is expected?

    Returns ``None`` when the answer is not knowable from annotations alone.
    """
    if src is Any or dst is Any or dst is object:
        return True
    if src == dst:
        return True
    s_origin, d_origin = get_origin(src), get_origin(dst)
    if d_origin in _UNION_ORIGINS:
        results = [assignable(src, d) for d in get_args(dst)]
        if any(r is True for r in results):
            return True
        if s_origin not in _UNION_ORIGINS:
            return None if None in results else False
    if s_origin in _UNION_ORIGINS:
        results = [assignable(s, dst) for s in get_args(src)]
        if all(r is True for r in results):
            return True
        return False if any(r is False for r in results) else None
    if s_origin is Literal:
        return all(check(v, dst) is None for v in get_args(src))
    if d_origin is Literal:
        return None  # a wider type may still carry an allowed value at runtime
    if src is type(None) or dst is type(None):
        return False
    if isinstance(src, type) and isinstance(dst, type) and s_origin is None and d_origin is None:
        if dst is float and src is int:
            return True
        if src is bool and dst is int:
            return False
        return issubclass(src, dst)
    if s_origin is not None and s_origin == d_origin:
        s_args, d_args = get_args(src), get_args(dst)
        if len(s_args) != len(d_args):
            return None
        results = [assignable(a, b) for a, b in zip(s_args, d_args, strict=True)]
        if all(r is True for r in results):
            return True
        return False if any(r is False for r in results) else None
    return None


def _mismatch(path: str, tp: Any, value: Any) -> str:
    return f"{path}: expected {describe(tp)}, got {type(value).__name__} {value!r}"
