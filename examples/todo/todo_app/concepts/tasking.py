from typing import TypedDict

from csfw import Concept, action, invariant, query


class Added(TypedDict):
    task: str


class Invalid(TypedDict):
    error: str


class Completed(TypedDict):
    task: str
    owner: str


class NotFound(TypedDict):
    reason: str


class TaskRow(TypedDict):
    task: str
    owner: str
    title: str
    done: bool


class Tasking(Concept):
    """Keep track of work items that their owner can mark as done."""

    def __init__(self) -> None:
        self.tasks: dict[str, dict[str, str]] = {}
        self.done: set[str] = set()
        self.count = 0

    @action
    def add(self, *, owner: str, title: str) -> Added | Invalid:
        if not title.strip():
            return {"error": "title must not be empty"}
        self.count += 1
        task = f"task-{self.count}"
        self.tasks[task] = {"owner": owner, "title": title}
        return {"task": task}

    @action
    def complete(self, *, task: str, owner: str) -> Completed | NotFound:
        item = self.tasks.get(task)
        if item is None or item["owner"] != owner or task in self.done:
            return {"reason": f"{owner} has no open task {task}"}
        self.done.add(task)
        return {"task": task, "owner": owner}

    @query
    def all(self) -> list[TaskRow]:
        return [{"task": t, "owner": i["owner"], "title": i["title"], "done": t in self.done}
                for t, i in self.tasks.items()]

    @invariant
    def done_tasks_exist(self) -> bool:
        """Only existing tasks can be done."""
        return self.done <= set(self.tasks)
