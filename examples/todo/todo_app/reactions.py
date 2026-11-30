"""Every interaction between concepts in the todo app. Nothing else couples them."""

from csfw import Reaction, Reject, Then, When, Where, v

from .concepts.notifying import Notifying
from .concepts.registering import Registering
from .concepts.requesting import Requesting
from .concepts.tasking import Tasking

register_request = When(Requesting.request, path="/register", name=v.name).out(request=v.req)
add_request = When(Requesting.request, path="/add", user=v.user, title=v.title).out(request=v.req)
complete_request = When(Requesting.request, path="/complete", user=v.user, task=v.task).out(
    request=v.req
)
# Each flow starts with exactly one request, so answering reactions need no route:
# the action they wait for already implies it.
this_request = When(Requesting.request).out(request=v.req)

REACTIONS = [
    # /register
    Reaction("Register", when=[register_request],
             then=[Then(Registering.register, name=v.name)]),
    Reaction("RegisterOk",
             when=[this_request, When(Registering.register).out(user=v.new)],
             then=[Then(Requesting.respond, request=v.req, status="ok", detail=v.new)]),
    Reaction("RegisterTaken",
             when=[this_request, When(Registering.register).out(error=v.error)],
             then=[Then(Requesting.respond, request=v.req, status="error", detail=v.error)]),
    # /add
    Reaction("AddTask", when=[add_request],
             where=[Where(Registering.exists, user=v.user).out(exists=True)],
             then=[Then(Tasking.add, owner=v.user, title=v.title)]),
    Reaction("AddUnknownUser", when=[add_request],
             where=[Where(Registering.exists, user=v.user).out(exists=False)],
             then=[Then(Requesting.respond, request=v.req, status="error",
                        detail="unknown user")]),
    Reaction("AddOk", when=[this_request, When(Tasking.add).out(task=v.task)],
             then=[Then(Requesting.respond, request=v.req, status="ok", detail=v.task)]),
    Reaction("AddInvalid", when=[this_request, When(Tasking.add).out(error=v.error)],
             then=[Then(Requesting.respond, request=v.req, status="error", detail=v.error)]),
    # /complete
    Reaction("Complete", when=[complete_request],
             then=[Then(Tasking.complete, task=v.task, owner=v.user)]),
    Reaction("CompleteOk",
             when=[this_request, When(Tasking.complete).out(task=v.task, owner=v.owner)],
             then=[Then(Requesting.respond, request=v.req, status="ok", detail=v.task),
                   Then(Notifying.notify, user=v.owner, message="task completed")]),
    Reaction("CompleteNotFound",
             when=[this_request, When(Tasking.complete).out(reason=v.reason)],
             then=[Then(Requesting.respond, request=v.req, status="error", detail=v.reason)]),
    # safety net
    Reaction("NoDoubleResponse", when=[When(Requesting.respond).out(error=v.error)],
             then=[Reject("a request was answered twice")]),
]
