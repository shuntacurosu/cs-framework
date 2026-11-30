"""Keep an App's state, and its action log, across processes.

Hooks run as a fresh process for every event, so an application that lives in hooks
(the code of conduct) is restored from disk before each event and saved after it.
The log is append-only JSON lines: every committed record with its provenance, which
is the trace a user reads to see why the agent was stopped.
"""

from __future__ import annotations

import json
import pickle
from collections.abc import Callable
from pathlib import Path

from .engine import App, Flow


def load(factory: Callable[[], App], state: Path) -> App:
    app = factory()
    if state.is_file():
        snap = pickle.loads(state.read_bytes())
        app.restore(snap)
        app._flows = snap.get("flows", 0)  # flow ids stay unique across processes
    return app


def save(app: App, state: Path) -> None:
    state.parent.mkdir(parents=True, exist_ok=True)
    tmp = state.with_suffix(state.suffix + ".tmp")
    tmp.write_bytes(pickle.dumps(app.snapshot(), protocol=pickle.HIGHEST_PROTOCOL))
    tmp.replace(state)


def append_log(flow: Flow, log: Path) -> None:
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as f:
        for r in flow.records:
            f.write(json.dumps({
                "flow": flow.id, "status": flow.status, "id": r.id, "reaction": r.reaction,
                "after": list(r.after), "action": r.action.id, "input": dict(r.input),
                "outcome": r.outcome, "output": dict(r.output),
            }, default=repr) + "\n")
