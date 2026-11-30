# cs-framework (csfw) v2

A Concept-Synchronization framework for Python where the rules are enforced by code,
not by prose. Built for software that AI agents write and nobody reviews line by line.

[日本語](README.ja.md) · [Design](docs/design.md)

- **Concepts** are independent units of state with typed actions and read-only queries.
- **Reactions** (`when` / `where` / `then`) are the only way concepts interact.
- **Every layer is checked**: definitions when the app is built, concept independence
  from source, contracts and invariants at runtime, the real implementation by bounded
  exhaustive exploration, and the tests by reaction-level mutation.

Zero runtime dependencies. Python 3.11+.

## Example

```python
# concepts/registering.py: a concept knows nothing about other concepts
class Registered(TypedDict):
    user: str

class Taken(TypedDict):
    error: str

class Registering(Concept):
    """Give each person a user identity under a unique name."""

    def __init__(self) -> None:
        self.names: dict[str, str] = {}

    @action
    def register(self, *, name: str) -> Registered | Taken:
        if name in self.names.values():
            return {"error": f"name '{name}' is taken"}
        user = f"user-{len(self.names) + 1}"
        self.names[user] = name
        return {"user": user}

    @invariant
    def names_are_unique(self) -> bool:
        return len(set(self.names.values())) == len(self.names)
```

```python
# reactions.py: all coupling lives here, as data
REACTIONS = [
    Reaction("Register",
             when=[When(Requesting.request, path="/register", name=v.name)],
             then=[Then(Registering.register, name=v.name)]),
    Reaction("RegisterTaken",
             when=[When(Requesting.request).out(request=v.req),
                   When(Registering.register).out(error=v.error)],
             then=[Then(Requesting.respond, request=v.req, status="error", detail=v.error)]),
]

def build_app() -> App:
    return App(concepts=[Requesting(), Registering()], reactions=REACTIONS,
               entry=[Requesting.request],
               invariants=[Invariant("every_request_answered", every_request_answered)])
```

The complete example, with tests, is in [`examples/todo`](examples/todo).

## Project setup

```toml
# pyproject.toml
[tool.csfw]
app = "myapp.app:build_app"        # factory returning an App
test = ["python", "-m", "pytest", "-q", "-x"]

[tool.csfw.requirements]           # owned by the user, never by the implementing agent
module = "myapp_requirements"      # exposes INVARIANTS and SCENARIOS
paths = ["src/myapp_requirements"]
base = "HEAD"                      # what `csfw guard` compares against locally

[tool.csfw.agent]
editable = ["src/myapp/concepts", "src/myapp/reactions.py", "tests"]
# protected defaults to the requirements paths plus
# ["pyproject.toml", ".claude/settings.json", ".github"]

[tool.csfw.explore]
depth = 3

[tool.csfw.allow]                  # every suppression needs a reason; stale ones fail
"CS202 Requesting/respond:Responded" = "a successful response is terminal"
```

Keep concepts in their own modules (one or more concepts per file, nothing else), and
reactions and the app factory elsewhere.

### Requirements: what the user owns

The user states intent; the agent implements it. Intent is two things:

- **Invariants** (`INVARIANTS`): properties every settled state must satisfy. The app
  must install every one of them (`CS601` otherwise), so the agent cannot drop one.
- **Scenarios** (`SCENARIOS`): concrete sequences that must commit, or must be
  rejected, with exact expected query results (`csfw scenarios`, `CS603`). They also
  kill mutants in `csfw mutate`, before the agent's own tests run.

Counterexamples found by `csfw explore` are proposed as regression scenarios in
`.csfw/proposals.py` (outcome `settles`: it must not break). The proposal outlives the
agent's fix; `csfw proposals` lists the ones the user has not adopted yet. Once copied
into `SCENARIOS`, the bug cannot come back without failing a requirement.

If the agent could edit these it could make any implementation pass (in Cunha's
experiments the model once "satisfied" an invariant by forbidding the feature). They
are protected in layers, from weakest to strongest:

| Layer | Mechanism | Limit |
|---|---|---|
| Hook | `pre-edit` rejects file-tool edits of protected paths | file tools only |
| Permission rules | `Edit(/path/**)` deny rules, enforced by Claude Code in every mode | shell writes are covered only for redirects and a few commands |
| Shell guard | `pre-shell` snapshots protected files, `post-shell` restores whatever the command changed (`CS602`) | a command could tamper with the snapshot too |
| Sandbox | `sandbox.filesystem.denyWrite` | not available on native Windows |
| **CI + identity** | The agent works as a bot with neither admin rights nor the `workflow` scope. `requirements-guard` runs the base branch's own csfw (`csfw guard --base origin/<base> --head <sha>`) and passes protected-file changes only with the owner's approval of the exact head commit. CODEOWNERS, read by GitHub from the base branch, requires code-owner review | the real guarantee |

### Claude Code settings

`csfw agent-settings` prints the recommended `.claude/settings.json` for the project:
permission deny rules for every protected path, and these hooks.

- `pre-edit` blocks protected paths and anything outside `editable`.
- `post-edit` runs `csfw check` and returns failures to the agent immediately.
- `pre-shell` / `post-shell` (Bash and PowerShell) restore protected files a command
  changed.
- `stop` refuses to let the agent finish while `csfw verify` fails, within a retry
  budget (`[tool.csfw.agent] max_stop_retries`, default 3). Two identical failures in
  a row mean no progress: the work is handed to the user at once, with a summary
  shown in the session and written to `.csfw/handoff.md`.
- `prompt` (UserPromptSubmit) restarts the budget when the user gives a new instruction.

### The code of conduct is a csfw app

`stop` and `prompt` are not hand-written policy. They feed hook events into
`csfw.conduct`, an ordinary csfw application, and turn its decision into an exit code:

```
reaction AllowWhenAlreadyVerified
  when Observing/stop_requested(workspace: ?w)
  where Workspace/compare(workspace: ?w) => (verified: True)
  then Finishing/allow()

reaction CountFailure
  when Observing/verified(limit: ?limit)
  when Verifying/record() => (failure: ?f)
  then Retrying/count(failure: ?f, limit: ?limit)
```

- Entries are hook events only; the agent has no action it can call.
- Results come from the hook running the gate itself, never from the agent's account.
- "Has anything changed?" is a fingerprint of the files, so shell edits count too.
  An unchanged workspace that already passed may stop without rerunning the gate.
- Every decision is logged with provenance in `.csfw/conduct/<session>.jsonl`.
- The rules are checked like any app: definitions, exploration, and mutation testing
  (`scripts/check_conduct.py`, part of this repository's gate).

## Commands

| Command | Checks | Codes |
|---|---|---|
| `csfw check` | definitions, reaction graph, concept source, installed requirement invariants | CS1xx–CS3xx, CS601 |
| `csfw scenarios` | requirement scenarios | CS603 |
| `csfw explore [--depth N]` | bounded exhaustive exploration of the implementation | CS4xx |
| `csfw mutate [--jobs N]` | scenarios and tests fail for every weakened reaction | CS501 |
| `csfw verify` | check + scenarios + explore + tests | |
| `csfw guard [--base REF]` | protected files unchanged against a revision | CS602 |
| `csfw proposals` | counterexamples proposed as scenarios, not yet adopted | |
| `csfw spec` | compact rendering of the whole app | |
| `csfw agent-settings` | recommended `.claude/settings.json` | |
| `csfw explain CODE` | why the rule exists and how to fix it | |

All commands accept `--json` and exit non-zero on any unsuppressed finding.

## Developing csfw

```bash
uv sync
uv run pytest          # also fails if any rule is never triggered by a test
uv run csfw verify     # dogfoods every gate on examples/todo
uv run csfw mutate
```
