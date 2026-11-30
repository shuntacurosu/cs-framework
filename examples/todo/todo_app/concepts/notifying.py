from typing import TypedDict

from csfw import Concept, action, query


class Notified(TypedDict):
    notification: str


class NotificationRow(TypedDict):
    notification: str
    user: str
    message: str


class Notifying(Concept):
    """Deliver messages to users."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    @action
    def notify(self, *, user: str, message: str) -> Notified:
        self.sent.append((user, message))
        return {"notification": f"note-{len(self.sent)}"}

    @query
    def all(self) -> list[NotificationRow]:
        return [{"notification": f"note-{i}", "user": u, "message": m}
                for i, (u, m) in enumerate(self.sent, 1)]
