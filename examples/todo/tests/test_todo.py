"""Scenario tests for the todo app. `csfw mutate` checks that they pin down every reaction."""

import pytest
from todo_app.app import build_app
from todo_app.concepts.notifying import Notifying
from todo_app.concepts.registering import Registering
from todo_app.concepts.requesting import Requesting
from todo_app.concepts.tasking import Tasking
from todo_app.reactions import REACTIONS

from csfw import App, AppInvariantError, Flow, Reaction, Then, When, v


def answer(flow: Flow) -> tuple[str, str]:
    """The single response of a committed flow."""
    assert flow.committed, flow.explain()
    records = flow.records_of(Requesting.respond)
    assert len(records) == 1, flow.explain()
    return records[0].input["status"], records[0].input["detail"]


def register(app: App, name: str) -> Flow:
    return app.invoke(Requesting.request, path="/register", name=name)


def add(app: App, user: str, title: str) -> Flow:
    return app.invoke(Requesting.request, path="/add", user=user, title=title)


def complete(app: App, user: str, task: str) -> Flow:
    return app.invoke(Requesting.request, path="/complete", user=user, task=task)


@pytest.fixture
def app() -> App:
    return build_app()


def test_register(app: App) -> None:
    assert answer(register(app, "ann")) == ("ok", "user-1")
    assert app.query(Registering.all) == [{"user": "user-1", "name": "ann"}]


def test_register_taken_name(app: App) -> None:
    register(app, "ann")
    assert answer(register(app, "ann")) == ("error", "name 'ann' is taken")
    assert len(app.query(Registering.all)) == 1


def test_register_empty_name(app: App) -> None:
    assert answer(register(app, "")) == ("error", "name must not be empty")


def test_add_task(app: App) -> None:
    register(app, "ann")
    assert answer(add(app, "user-1", "write docs")) == ("ok", "task-1")
    assert app.query(Tasking.all) == [
        {"task": "task-1", "owner": "user-1", "title": "write docs", "done": False}
    ]


def test_add_task_for_unknown_user(app: App) -> None:
    flow = add(app, "user-9", "write docs")
    assert answer(flow) == ("error", "unknown user")
    assert not flow.called(Tasking.add)


def test_add_task_with_empty_title(app: App) -> None:
    register(app, "ann")
    assert answer(add(app, "user-1", " ")) == ("error", "title must not be empty")


def test_complete_task_notifies_owner(app: App) -> None:
    register(app, "ann")
    add(app, "user-1", "write docs")
    assert answer(complete(app, "user-1", "task-1")) == ("ok", "task-1")
    assert app.query(Tasking.all)[0]["done"] is True
    assert app.query(Notifying.all) == [
        {"notification": "note-1", "user": "user-1", "message": "task completed"}
    ]


def test_complete_someone_elses_task(app: App) -> None:
    register(app, "ann")
    register(app, "bob")
    add(app, "user-1", "write docs")
    assert answer(complete(app, "user-2", "task-1")) == (
        "error", "user-2 has no open task task-1")
    assert app.query(Notifying.all) == []


def test_routes_do_not_cross(app: App) -> None:
    reg = register(app, "ann")
    assert not reg.called(Tasking.add) and not reg.called(Tasking.complete)
    added = add(app, "user-1", "t")
    assert not added.called(Registering.register) and not added.called(Tasking.complete)
    done = complete(app, "user-1", "task-1")
    assert not done.called(Registering.register) and not done.called(Tasking.add)


def test_safety_net_rejects_double_response() -> None:
    """A wrong extra reaction answers /register twice; the whole flow is undone."""
    buggy = Reaction(
        "AnswerAgain",
        when=[When(Requesting.request, path="/register").out(request=v.req),
              When(Registering.register).out(user=v.user)],
        then=[Then(Requesting.respond, request=v.req, status="ok", detail=v.user)],
    )
    app = App(concepts=[Requesting(), Registering(), Tasking(), Notifying()],
              reactions=[*REACTIONS, buggy], entry=[Requesting.request])
    flow = register(app, "ann")
    assert flow.rejected and flow.rejected_by == "NoDoubleResponse"
    assert app.query(Registering.all) == []
    assert app.query(Requesting.all) == []


def test_unanswered_request_breaks_invariant() -> None:
    """Without AddUnknownUser, a request to /add for an unknown user is never answered."""
    reactions = [r for r in REACTIONS if r.name != "AddUnknownUser"]
    app = App(concepts=[Requesting(), Registering(), Tasking(), Notifying()],
              reactions=reactions, entry=[Requesting.request],
              invariants=build_app().invariants)
    with pytest.raises(AppInvariantError, match="every_request_answered"):
        add(app, "user-9", "t")
    assert app.query(Requesting.all) == []
