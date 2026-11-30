"""Every rule the framework enforces, with its rationale and fix.

The rationale lives next to the check instead of in prose instructions, so that an
agent receives it exactly when it breaks the rule (``csfw explain CS202``).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

Severity = Literal["error", "warning"]


@dataclass(frozen=True)
class Rule:
    code: str
    severity: Severity
    title: str
    why: str
    fix: str


_RULES = [
    # --- definitions and reactions (checked when the App is built) ---
    Rule("CS100", "error", "invalid concept member",
         "Action and query signatures are the contract reactions are checked against.",
         "Use keyword-only annotated parameters and TypedDict return types."),
    Rule("CS101", "error", "concept not registered",
         "A reaction refers to a concept that is not part of the application.",
         "Pass an instance of the concept to App(concepts=[...]) or remove the reference."),
    Rule("CS102", "error", "unknown input",
         "The action or query has no parameter with this name.",
         "Use one of the declared parameter names."),
    Rule("CS103", "error", "unknown output field",
         "No outcome of the action (or row of the query) has this field.",
         "Match only fields declared in the return TypedDicts."),
    Rule("CS104", "error", "missing required input",
         "The invoked action or query would fail at runtime without this argument.",
         "Supply the argument from a literal or a bound variable."),
    Rule("CS105", "error", "unbound variable",
         "A variable is used before any when/where clause binds it.",
         "Bind it in a when/where pattern, or declare it in fresh=[...] for a new id."),
    Rule("CS106", "error", "literal type mismatch",
         "The literal can never be accepted by the annotated parameter or field.",
         "Use a value of the declared type."),
    Rule("CS107", "error", "variable type mismatch",
         "The variable is bound from a field whose type cannot flow into this parameter.",
         "Bind from a compatible field, or change one of the annotations."),
    Rule("CS108", "error", "duplicate reaction name",
         "Reaction names identify provenance in the action log and must be unique.",
         "Rename one of the reactions."),
    Rule("CS109", "error", "output pattern spans outcomes",
         "The matched fields do not all exist in any single outcome, so it can never match.",
         "Match fields from exactly one outcome per when clause."),
    Rule("CS110", "error", "invalid fresh variable",
         "A fresh variable must be generated, so it cannot also be bound or left unused.",
         "Remove it from fresh=[...] or stop binding it in when/where."),
    Rule("CS111", "error", "empty reaction",
         "A reaction needs at least one when clause and one then item.",
         "Add the missing clause or delete the reaction."),
    Rule("CS112", "error", "invalid entry",
         "Entries are the actions the outside world may invoke; they must be registered actions.",
         "List registered actions in App(entry=[...])."),
    Rule("CS113", "error", "wrong member kind",
         "when/then take actions and where takes queries.",
         "Use When/Then with @action members and Where with @query members."),
    Rule("CS114", "error", "duplicate concept",
         "Each concept class has exactly one instance in an application.",
         "Register each concept once."),
    Rule("CS115", "error", "ambiguous output pattern",
         "Output patterns match every outcome that has the named fields, so a pattern "
         "using only shared fields fires for success and failure alike.",
         "Match at least one field that only the intended outcome has."),
    # --- graph properties (checked when the App is built) ---
    Rule("CS201", "warning", "unreachable action",
         "The action is not an entry and no reaction invokes it, so it can never run.",
         "Invoke it from a reaction, add it to entry=[...], or delete it."),
    Rule("CS202", "warning", "unhandled outcome",
         "Reactions handle some outcomes of this action but not this one, so this branch "
         "silently does nothing.",
         "Add a reaction whose when clause matches this outcome (e.g. respond with the error)."),
    Rule("CS203", "warning", "isolated concept",
         "The concept is registered but no reaction or entry touches it.",
         "Connect it with a reaction or remove it from the application."),
    # --- concept source code (static analysis) ---
    Rule("CS301", "error", "concept imports another concept",
         "Concepts must be independent; coupling belongs in reactions.",
         "Remove the import and express the interaction as a reaction."),
    Rule("CS302", "error", "concept references another concept",
         "Concepts must be independent; coupling belongs in reactions.",
         "Remove the reference and express the interaction as a reaction."),
    Rule("CS303", "error", "concept uses framework internals",
         "Concepts may only use the authoring API, so that they stay plain state machines.",
         "Import only Concept, action, query, invariant from csfw."),
    Rule("CS304", "warning", "public method outside the contract",
         "A concept's surface is its actions and queries; other public methods are "
         "invisible to the log and to reactions.",
         "Decorate it with @action/@query/@invariant or make it private (_name)."),
    Rule("CS305", "warning", "action calls an action",
         "Calling an action from inside the concept bypasses the action log and reactions.",
         "Move the shared logic into a private helper, or chain the actions with a reaction."),
    Rule("CS306", "warning", "concept without purpose",
         "The class docstring is the concept's purpose; agents read it to decide where "
         "behavior belongs.",
         "Add a one-line docstring stating what the concept is for."),
    Rule("CS307", "error", "concept uses global state",
         "Global state is shared outside the concept boundary and escapes snapshots.",
         "Keep all state in instance attributes."),
    # --- bounded exploration (csfw explore) ---
    Rule("CS401", "error", "crash",
         "An action, query or invariant raised an exception. Expected failures must be "
         "declared outcomes, not exceptions.",
         "Return an error outcome or guard the input; see the counterexample trace."),
    Rule("CS402", "error", "contract violation",
         "An action received or returned data outside its declared signature.",
         "Fix the implementation or the signature; see the counterexample trace."),
    Rule("CS403", "error", "concept invariant violated",
         "A concept invariant failed after an action.",
         "Fix the action or reject the situation; see the counterexample trace."),
    Rule("CS404", "error", "application invariant violated",
         "An application invariant failed when a flow settled.",
         "Add or fix reactions (possibly a Reject) so every settled state satisfies it."),
    Rule("CS405", "error", "runaway flow",
         "Reactions kept triggering each other without settling.",
         "Break the cycle by narrowing a when pattern; see the counterexample trace."),
    Rule("CS406", "warning", "reaction never fired",
         "Within the exploration bound no flow fired this reaction; it may be dead or "
         "its pattern may be wrong.",
         "Check the pattern, widen explore domains, or raise the depth."),
    # --- mutation testing (csfw mutate) ---
    Rule("CS501", "error", "surviving mutant",
         "The tests still pass after this reaction was weakened, so they do not pin it down.",
         "Add a scenario test that fails without this exact reaction behavior."),
    # --- requirements (owned by the user, not the implementing agent) ---
    Rule("CS601", "error", "requirement invariant not installed",
         "Invariants in the requirements module state the owner's intent; an app that "
         "leaves one out silently weakens the specification.",
         "Pass every invariant from the requirements module to App(invariants=[...])."),
    Rule("CS602", "error", "protected file changed",
         "Requirements, configuration and gates belong to the user. If the implementing "
         "agent could change them, any implementation could be made to pass.",
         "Undo the change and satisfy the requirement through concepts and reactions. "
         "If the requirement itself is wrong, ask the user."),
    Rule("CS603", "error", "scenario failed",
         "A scenario is behavior the requirements owner said must (or must not) happen.",
         "Change concepts or reactions until it passes; never edit the scenario."),
    # --- meta ---
    Rule("CS901", "error", "stale suppression",
         "An allow entry matches nothing; stale suppressions hide future problems.",
         "Delete the entry from [tool.csfw.allow]."),
    Rule("CS902", "error", "suppression without reason",
         "A suppression must state why the rule does not apply.",
         "Give the allow entry a non-empty reason string."),
    Rule("CS903", "error", "cannot load application",
         "The configured app factory could not be imported or called.",
         "Fix [tool.csfw] app = 'module:factory' or the import error shown."),
]

RULES: dict[str, Rule] = {r.code: r for r in _RULES}


@dataclass(frozen=True)
class Diagnostic:
    code: str
    subject: str
    message: str
    location: str = ""
    trace: tuple[str, ...] = ()

    @property
    def rule(self) -> Rule:
        return RULES[self.code]

    @property
    def severity(self) -> Severity:
        return self.rule.severity

    @property
    def key(self) -> str:
        """Stable identifier used by [tool.csfw.allow]."""
        return f"{self.code} {self.subject}"

    def render(self) -> str:
        where = f" [{self.location}]" if self.location else ""
        lines = [f"{self.severity} {self.code} {self.rule.title}: {self.message}{where}"]
        lines.append(f"  fix: {self.rule.fix}")
        lines.extend(f"  | {t}" for t in self.trace)
        lines.append(f"  suppress: \"{self.key}\" = \"<reason>\"")
        return "\n".join(lines)

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data.update(severity=self.severity, title=self.rule.title, fix=self.rule.fix,
                    key=self.key, trace=list(self.trace))
        return data


class SpecError(Exception):
    """The application definition has errors; nothing can run until they are fixed."""

    def __init__(self, diagnostics: list[Diagnostic], concepts: list[Any] | None = None) -> None:
        self.diagnostics = diagnostics
        self.concepts = concepts or []
        errors = [d for d in diagnostics if d.severity == "error"]
        super().__init__(
            f"{len(errors)} definition error(s):\n" + "\n".join(d.render() for d in errors)
        )


def apply_allow(
    diagnostics: list[Diagnostic], allow: dict[str, str]
) -> tuple[list[Diagnostic], list[Diagnostic]]:
    """Return (remaining diagnostics, diagnostics about the allow list itself)."""
    used: set[str] = set()
    remaining: list[Diagnostic] = []
    for d in diagnostics:
        if d.key in allow:
            used.add(d.key)
        else:
            remaining.append(d)
    meta: list[Diagnostic] = []
    for key, reason in allow.items():
        if not str(reason).strip():
            meta.append(Diagnostic("CS902", key, f"allow entry '{key}' has no reason"))
        if key not in used:
            meta.append(Diagnostic("CS901", key, f"allow entry '{key}' matches nothing"))
    return remaining, meta
