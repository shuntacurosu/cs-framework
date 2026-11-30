from todo_app.concepts.notifying import Notifying
from todo_app.concepts.requesting import Requesting
from todo_app.concepts.tasking import Tasking

from csfw.scenario import Scenario, expect, step


def register(name: str):  # type: ignore[no-untyped-def]
    return step(Requesting.request, path="/register", name=name)


def add(user: str, title: str):  # type: ignore[no-untyped-def]
    return step(Requesting.request, path="/add", user=user, title=title)


def complete(user: str, task: str):  # type: ignore[no-untyped-def]
    return step(Requesting.request, path="/complete", user=user, task=task)


def answers(*rows: tuple[str, str, str, str]) -> list[dict[str, object]]:
    return [{"request": r, "path": p, "answered": True, "status": s, "detail": d}
            for r, p, s, d in rows]


SCENARIOS = [
    Scenario(
        "a registered user adds and completes a task and is notified",
        [register("ann"), add("user-1", "write docs"), complete("user-1", "task-1")],
        expect=[
            expect(Tasking.all, [{"task": "task-1", "owner": "user-1",
                                  "title": "write docs", "done": True}]),
            expect(Notifying.all, [{"notification": "note-1", "user": "user-1",
                                    "message": "task completed"}]),
        ],
    ),
    Scenario(
        "names are unique",
        [register("ann"), register("ann")],
        expect=[expect(Requesting.all, answers(
            ("req-1", "/register", "ok", "user-1"),
            ("req-2", "/register", "error", "name 'ann' is taken")))],
    ),
    Scenario(
        "only registered users can add tasks",
        [add("user-1", "write docs")],
        expect=[expect(Tasking.all, []),
                expect(Requesting.all, answers(("req-1", "/add", "error", "unknown user")))],
    ),
    Scenario(
        "nobody completes someone else's task",
        [register("ann"), register("bob"), add("user-1", "t"), complete("user-2", "task-1")],
        expect=[expect(Notifying.all, [])],
    ),
]
