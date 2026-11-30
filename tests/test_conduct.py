"""The code of conduct as an application: its rules, explored and pinned down."""

from csfw import App, Flow
from csfw.conduct import build_conduct
from csfw.conduct.concepts import Finishing, Observing, Retrying, Verifying, Workspace
from csfw.explore import ExploreConfig, explore
from csfw.lint import concept_files, lint_files


def stop(app: App, workspace: str = "w1") -> Flow:
    return app.invoke(Observing.stop_requested, workspace=workspace)


def gate(app: App, passed: bool, failure: list[str] | None = None, workspace: str = "w1",
         limit: int = 3) -> Flow:
    return app.invoke(Observing.verified, workspace=workspace, passed=passed,
                      failure=failure or [], summary="gate summary", limit=limit)


def decision(flow: Flow) -> str:
    """The single decision the flow made; anything else is a bug in the conduct."""
    made = [name for act, name in [(Finishing.allow, "allow"), (Finishing.deny, "deny"),
                                   (Finishing.hand_off, "hand_off"),
                                   (Verifying.demand, "verify")]
            if flow.called(act)]
    assert len(made) == 1, f"expected exactly one decision, got {made}\n{flow.explain()}"
    return made[0]


def test_definition_is_clean() -> None:
    app = build_conduct()
    assert app.diagnostics == []
    assert lint_files(concept_files(type(c) for c in app.concepts)) == []


def test_first_stop_demands_verification() -> None:
    app = build_conduct()
    flow = stop(app)
    assert decision(flow) == "verify"
    assert flow.output(Verifying.demand) == {"workspace": "w1"}


def test_passing_gate_allows_and_is_remembered() -> None:
    app = build_conduct()
    stop(app)
    assert decision(gate(app, True)) == "allow"
    assert app.query(Workspace.current) == [{"workspace": "w1"}]
    assert decision(stop(app)) == "allow"
    assert decision(stop(app, "w2")) == "verify"  # the files changed


def test_failure_sends_back_with_attempt_numbers() -> None:
    app = build_conduct()
    stop(app)
    flow = gate(app, False, ["CS401 a"])
    assert flow.output(Finishing.deny) == {"reason": "gate summary", "attempt": 1, "limit": 3}
    assert app.query(Workspace.current) == []
    stop(app, "w2")
    flow = gate(app, False, ["CS402 b"], workspace="w2")
    assert flow.output(Finishing.deny)["attempt"] == 2


def test_identical_failure_hands_off_and_resets() -> None:
    app = build_conduct()
    gate(app, False, ["tests"])
    flow = gate(app, False, ["tests"])
    assert flow.output(Finishing.hand_off) == {
        "handoff": "the same failure repeated, so further attempts are unlikely to help"}
    assert flow.called(Retrying.reset)
    assert decision(gate(app, False, ["tests"])) == "deny"  # a fresh budget afterwards


def test_budget_exhausted_by_different_failures() -> None:
    app = build_conduct()
    assert decision(gate(app, False, ["a"], limit=2)) == "deny"
    assert decision(gate(app, False, ["b"], limit=2)) == "deny"
    flow = gate(app, False, ["a"], limit=2)
    assert flow.output(Finishing.hand_off)["handoff"] == "2 attempts did not fix it"


def test_passing_resets_the_budget() -> None:
    app = build_conduct()
    gate(app, False, ["a"], limit=1)
    gate(app, True)
    assert decision(gate(app, False, ["a"], limit=1)) == "deny"


def test_new_instruction_resets_the_budget() -> None:
    app = build_conduct()
    gate(app, False, ["a"])
    assert app.invoke(Observing.prompt_submitted).output(Retrying.reset) == {"attempts": 1}
    assert decision(gate(app, False, ["a"])) == "deny"  # not stalled: the budget restarted


def test_exploration_finds_no_way_to_break_the_rules() -> None:
    result = explore(build_conduct, ExploreConfig(depth=4, domains={
        "Observing/stop_requested.workspace": ["w1", "w2"],
        "Observing/verified.workspace": ["w1", "w2"],
        "Observing/verified.failure": [[], ["a"], ["b"]],
        "Observing/verified.summary": ["s"],
        "Observing/verified.limit": [1, 2],
    }))
    assert result.diagnostics == []
    assert len(result.fired) == len(build_conduct().reactions)
