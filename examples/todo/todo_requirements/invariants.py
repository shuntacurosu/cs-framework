from todo_app.concepts.registering import Registering
from todo_app.concepts.requesting import Requesting
from todo_app.concepts.tasking import Tasking

from csfw import Invariant, QueryView


def every_request_answered(q: QueryView) -> bool:
    return all(row["answered"] for row in q(Requesting.all))


def tasks_have_registered_owners(q: QueryView) -> bool:
    users = {row["user"] for row in q(Registering.all)}
    return all(row["owner"] in users for row in q(Tasking.all))


INVARIANTS = [
    Invariant("every_request_answered", every_request_answered,
              "a settled flow leaves no request without a response"),
    Invariant("tasks_have_registered_owners", tasks_have_registered_owners,
              "every task belongs to a registered user"),
]
