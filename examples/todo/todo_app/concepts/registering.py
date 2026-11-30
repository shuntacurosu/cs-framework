from typing import TypedDict

from csfw import Concept, action, invariant, query


class Registered(TypedDict):
    user: str


class Taken(TypedDict):
    error: str


class Existence(TypedDict):
    exists: bool


class UserRow(TypedDict):
    user: str
    name: str


class Registering(Concept):
    """Give each person a user identity under a unique name."""

    def __init__(self) -> None:
        self.names: dict[str, str] = {}  # user -> name
        self.count = 0

    @action
    def register(self, *, name: str) -> Registered | Taken:
        if not name:
            return {"error": "name must not be empty"}
        if name in self.names.values():
            return {"error": f"name '{name}' is taken"}
        self.count += 1
        user = f"user-{self.count}"
        self.names[user] = name
        return {"user": user}

    @query
    def exists(self, *, user: str) -> list[Existence]:
        return [{"exists": user in self.names}]

    @query
    def all(self) -> list[UserRow]:
        return [{"user": u, "name": n} for u, n in self.names.items()]

    @invariant
    def names_are_unique(self) -> bool:
        """No two users share a name."""
        return len(set(self.names.values())) == len(self.names)
