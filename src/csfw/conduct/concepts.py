"""Concepts of the agent's code of conduct. Each is independent of the others."""

from typing import TypedDict

from csfw import Concept, action, invariant, query


class Observed(TypedDict):
    event: int


class Observing(Concept):
    """Receive Claude Code hook events: the only way anything enters the code of conduct."""

    def __init__(self) -> None:
        self.events = 0

    def _next(self) -> Observed:
        self.events += 1
        return {"event": self.events}

    @action
    def stop_requested(self, *, workspace: str) -> Observed:
        """The agent wants to end its turn; ``workspace`` fingerprints the files now."""
        return self._next()

    @action
    def verified(
        self, *, workspace: str, passed: bool, failure: list[str], summary: str, limit: int
    ) -> Observed:
        """The hook ran the gate itself; these values come from that run, not the agent."""
        return self._next()

    @action
    def prompt_submitted(self) -> Observed:
        """The user gave a new instruction."""
        return self._next()


class Comparison(TypedDict):
    verified: bool


class Fingerprint(TypedDict):
    workspace: str


class Marked(TypedDict):
    workspace: str


class Workspace(Concept):
    """Remember which state of the files last passed verification."""

    def __init__(self) -> None:
        self.verified = ""

    @action
    def mark_verified(self, *, workspace: str) -> Marked:
        self.verified = workspace
        return {"workspace": workspace}

    @query
    def compare(self, *, workspace: str) -> list[Comparison]:
        return [{"verified": bool(self.verified) and self.verified == workspace}]

    @query
    def current(self) -> list[Fingerprint]:
        return [{"workspace": self.verified}] if self.verified else []


class Demanded(TypedDict):
    workspace: str


class Passed(TypedDict):
    workspace: str
    summary: str


class Failed(TypedDict):
    failure: list[str]
    summary: str


class Result(TypedDict):
    workspace: str
    passed: bool


class Verifying(Concept):
    """Demand verification, and keep the latest result produced by actually running it."""

    def __init__(self) -> None:
        self.pending: str | None = None
        self.latest: tuple[str, bool] | None = None

    @action
    def demand(self, *, workspace: str) -> Demanded:
        self.pending = workspace
        return {"workspace": workspace}

    @action
    def record(
        self, *, workspace: str, passed: bool, failure: list[str], summary: str
    ) -> Passed | Failed:
        self.pending = None
        self.latest = (workspace, passed)
        if passed:
            return {"workspace": workspace, "summary": summary}
        return {"failure": failure, "summary": summary}

    @query
    def last(self) -> list[Result]:
        if self.latest is None:
            return []
        return [{"workspace": self.latest[0], "passed": self.latest[1]}]


class Again(TypedDict):
    attempt: int
    limit: int


class GiveUp(TypedDict):
    reason: str


class Reset(TypedDict):
    attempts: int


class Retrying(Concept):
    """Bound how often an agent is sent back to fix the same work, and notice no progress."""

    def __init__(self) -> None:
        self.attempts = 0
        self.last: list[str] | None = None

    @action
    def count(self, *, failure: list[str], limit: int) -> Again | GiveUp:
        stalled = self.last == failure
        self.attempts += 1
        self.last = list(failure)
        if stalled:
            return {"reason": "the same failure repeated, so further attempts are unlikely "
                              "to help"}
        if self.attempts > limit:
            return {"reason": f"{limit} attempts did not fix it"}
        return {"attempt": self.attempts, "limit": limit}

    @action
    def reset(self) -> Reset:
        spent = self.attempts
        self.attempts = 0
        self.last = None
        return {"attempts": spent}

    @invariant
    def counts_up_from_zero(self) -> bool:
        """Attempts are never negative, and a failure is remembered once counted."""
        return self.attempts >= 0 and (self.attempts == 0) == (self.last is None)


class Allowed(TypedDict):
    allowed: bool


class Denied(TypedDict):
    reason: str
    attempt: int
    limit: int


class HandedOff(TypedDict):
    handoff: str


class Decision(TypedDict):
    kind: str


class Finishing(Concept):
    """Decide whether the agent may end its turn now."""

    def __init__(self) -> None:
        self.decision = ""

    @action
    def allow(self) -> Allowed:
        self.decision = "allow"
        return {"allowed": True}

    @action
    def deny(self, *, reason: str, attempt: int, limit: int) -> Denied:
        self.decision = "deny"
        return {"reason": reason, "attempt": attempt, "limit": limit}

    @action
    def hand_off(self, *, reason: str) -> HandedOff:
        self.decision = "hand_off"
        return {"handoff": reason}

    @query
    def last(self) -> list[Decision]:
        return [{"kind": self.decision}] if self.decision else []
