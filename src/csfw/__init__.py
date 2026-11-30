"""Concept-Synchronization framework whose rules are enforced by code, not prose.

Concept authors use: Concept, action, query, invariant.
Application authors use: App, Reaction, When, Where, Then, Reject, v, Invariant.
"""

from .concept import (
    Concept,
    ContractViolation,
    DefinitionError,
    InvariantViolation,
    action,
    invariant,
    query,
)
from .diagnostics import Diagnostic, SpecError
from .engine import (
    App,
    AppInvariantError,
    ConceptInvariantError,
    ContractError,
    CrashError,
    Flow,
    FlowError,
    Invariant,
    QueryView,
    Record,
    RunawayError,
)
from .reaction import Reaction, Reject, Then, Var, When, Where, v

__all__ = [
    "App",
    "AppInvariantError",
    "Concept",
    "ConceptInvariantError",
    "ContractError",
    "ContractViolation",
    "CrashError",
    "DefinitionError",
    "Diagnostic",
    "Flow",
    "FlowError",
    "Invariant",
    "InvariantViolation",
    "QueryView",
    "Reaction",
    "Record",
    "Reject",
    "RunawayError",
    "SpecError",
    "Then",
    "Var",
    "When",
    "Where",
    "action",
    "invariant",
    "query",
    "v",
]
