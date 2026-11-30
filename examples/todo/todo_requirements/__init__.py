"""Requirements of the todo app, owned by the user.

The implementing agent cannot edit this package: it is a protected path, guarded by
permission rules, the shell guard and `csfw guard` in CI. Everything here states what
the app must do; how it does it lives in todo_app.
"""

from .invariants import INVARIANTS
from .scenarios import SCENARIOS

__all__ = ["INVARIANTS", "SCENARIOS"]
