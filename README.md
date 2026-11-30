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

[tool.csfw.agent]
editable = ["src/myapp/concepts", "src/myapp/reactions.py", "tests"]

[tool.csfw.explore]
depth = 3

[tool.csfw.allow]                  # every suppression needs a reason; stale ones fail
"CS202 Requesting/respond:Responded" = "a successful response is terminal"
```

Keep concepts in their own modules (one or more concepts per file, nothing else), and
reactions and the app factory elsewhere.

### Claude Code hooks

```json
{
  "hooks": {
    "PreToolUse":  [{"matcher": "Edit|Write|MultiEdit",
                     "hooks": [{"type": "command", "command": "csfw hook pre-edit"}]}],
    "PostToolUse": [{"matcher": "Edit|Write|MultiEdit",
                     "hooks": [{"type": "command", "command": "csfw hook post-edit"}]}],
    "Stop":        [{"hooks": [{"type": "command", "command": "csfw hook stop"}]}]
  }
}
```

- `pre-edit` blocks edits outside `[tool.csfw.agent] editable`, so the engine,
  configuration and allow list stay fixed.
- `post-edit` runs `csfw check` and returns failures to the agent immediately.
- `stop` refuses to let the agent finish while `csfw verify` fails.

Hooks guard the file tools only. Shell commands can still write files, so CI runs
the same gate.

## Commands

| Command | Checks | Codes |
|---|---|---|
| `csfw check` | definitions, reaction graph, concept source | CS1xx–CS3xx |
| `csfw explore [--depth N]` | bounded exhaustive exploration of the implementation | CS4xx |
| `csfw mutate [--jobs N]` | tests fail for every weakened reaction | CS501 |
| `csfw verify` | check + explore + tests | |
| `csfw spec` | compact rendering of the whole app | |
| `csfw explain CODE` | why the rule exists and how to fix it | |

All commands accept `--json` and exit non-zero on any unsuppressed finding.

## Developing csfw

```bash
uv sync
uv run pytest          # also fails if any rule is never triggered by a test
uv run csfw verify     # dogfoods every gate on examples/todo
uv run csfw mutate
```
