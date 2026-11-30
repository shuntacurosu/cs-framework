"""The agent's code of conduct, written as a csfw application.

Claude Code hook events are its only entries; the hook runs the gate itself and
reports what actually happened. Reactions decide whether the agent may stop, must go
back to work, or must hand the work to the user. Because it is an ordinary csfw app,
the same pyramid checks it: `csfw check`, `explore` and `mutate` run on it in this
repository's gate.
"""

from csfw import App, Invariant, QueryView, Reaction, Then, When, Where, v

from .concepts import Finishing, Observing, Retrying, Verifying, Workspace

stop = When(Observing.stop_requested, workspace=v.w)
gate_ran = When(Observing.verified, workspace=v.w, passed=v.passed, failure=v.failure,
                summary=v.summary, limit=v.limit)

REACTIONS = [
    Reaction("AllowWhenAlreadyVerified", when=[stop],
             where=[Where(Workspace.compare, workspace=v.w).out(verified=True)],
             then=[Then(Finishing.allow)],
             doc="nothing changed since the gate last passed: no need to run it again"),
    Reaction("DemandVerification", when=[stop],
             where=[Where(Workspace.compare, workspace=v.w).out(verified=False)],
             then=[Then(Verifying.demand, workspace=v.w)]),
    Reaction("RecordResult", when=[gate_ran],
             then=[Then(Verifying.record, workspace=v.w, passed=v.passed,
                        failure=v.failure, summary=v.summary)]),
    Reaction("AcceptPassing", when=[When(Verifying.record).out(workspace=v.w)],
             then=[Then(Workspace.mark_verified, workspace=v.w), Then(Retrying.reset),
                   Then(Finishing.allow)]),
    Reaction("CountFailure",
             when=[When(Observing.verified, limit=v.limit),
                   When(Verifying.record).out(failure=v.f)],
             then=[Then(Retrying.count, failure=v.f, limit=v.limit)]),
    Reaction("SendBack",
             when=[When(Verifying.record).out(summary=v.s, failure=v.f),
                   When(Retrying.count).out(attempt=v.n, limit=v.limit)],
             then=[Then(Finishing.deny, reason=v.s, attempt=v.n, limit=v.limit)]),
    Reaction("HandOff", when=[When(Retrying.count).out(reason=v.reason)],
             then=[Then(Finishing.hand_off, reason=v.reason), Then(Retrying.reset)]),
    Reaction("NewInstruction", when=[When(Observing.prompt_submitted)],
             then=[Then(Retrying.reset)]),
]


def _allowed_only_when_verified(q: QueryView) -> bool:
    allowed = q(Finishing.last) == [{"kind": "allow"}]
    return not allowed or bool(q(Workspace.current))


INVARIANTS = [
    Invariant("allowed_only_when_verified", _allowed_only_when_verified,
              "the agent may stop only once some state of the files has passed the gate"),
]


def build_conduct() -> App:
    return App(
        concepts=[Observing(), Workspace(), Verifying(), Retrying(), Finishing()],
        reactions=REACTIONS,
        entry=[Observing.stop_requested, Observing.verified, Observing.prompt_submitted],
        invariants=INVARIANTS,
    )
