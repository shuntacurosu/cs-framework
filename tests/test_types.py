from typing import Any, Literal, NotRequired, Optional, TypedDict

import pytest

from csfw._types import assignable, check, describe


class Row(TypedDict):
    a: int
    b: NotRequired[str]


@pytest.mark.parametrize(
    ("value", "tp"),
    [
        (1, int), (1, float), (1.5, float), ("x", str), (None, None),
        (None, Optional[int]),  # noqa: UP045  typing.Union is a different origin than |
        ("a", Literal["a", "b"]), ([1, 2], list[int]), ((1, "x"), tuple[int, str]),
        ((1, 2, 3), tuple[int, ...]), ({"k": 1}, dict[str, int]), ({1, 2}, set[int]),
        ({"a": 1}, Row), ({"a": 1, "b": "x"}, Row), (object(), Any), (3, int | str),
    ],
)
def test_check_accepts(value: Any, tp: Any) -> None:
    assert check(value, tp) is None


@pytest.mark.parametrize(
    ("value", "tp"),
    [
        (True, int), (True, float), ("1", int), (1, str), (1, None), ("c", Literal["a", "b"]),
        ([1, "x"], list[int]), ((1,), tuple[int, str]), ((1, "x"), tuple[int, ...]),
        ({"k": "v"}, dict[str, int]), ({1: 1}, dict[str, int]), ([], set[int]),
        ({}, Row), ({"a": 1, "z": 0}, Row), ({"a": "x"}, Row), ([], Row), (1.5, int | str),
        ([1], tuple[int]),
    ],
)
def test_check_rejects(value: Any, tp: Any) -> None:
    assert check(value, tp) is not None


@pytest.mark.parametrize(
    ("src", "dst", "expected"),
    [
        (int, int, True), (int, float, True), (bool, int, False), (str, int, False),
        (Any, int, True), (int, Any, True), (Literal["a"], str, True), (Literal["a"], int, False),
        (str, Literal["a"], None), (int, int | None, True), (int | None, int, False),
        (int | str, int | str, True), (list[int], list[int], True), (list[str], list[int], False),
        (list[int], dict[str, int], None), (type(None), int, False), (Row, Row, True),
        (str | int, str, False), (Literal["a"] | Literal["b"], str, True),
        (dict[str, int], dict[str, int], True), (tuple[int, str], tuple[int], None),
    ],
)
def test_assignable(src: Any, dst: Any, expected: bool | None) -> None:
    assert assignable(src, dst) is expected


def test_describe() -> None:
    assert describe(Literal["a", "b"]) == "'a' | 'b'"
    assert describe(list[int]) == "list[int]"
    assert describe(int | None) == "int | None"
    assert describe(Row) == "Row"
    assert describe(Any) == "Any"
