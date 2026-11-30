"""Claude Code hooks for developing csfw itself (see .claude/settings.json).

post-edit  after every Edit/Write of a .py file: ruff + pyright on that file, then the
           csfw post-edit hook on the example app. Failures go back to the agent.
stop       before the agent may finish: the whole gate. Lint, types, the full test
           suite (including rule coverage), exploration and mutation of the example.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable


def run(cmd: list[str], stdin: str | None = None) -> tuple[bool, str]:
    proc = subprocess.run(cmd, cwd=ROOT, input=stdin, capture_output=True, text=True,
                          check=False)
    return proc.returncode == 0, (proc.stdout + proc.stderr).strip()[-3000:]


def post_edit(data: dict[str, object], raw: str) -> list[str]:
    tool_input = data.get("tool_input") or {}
    path = tool_input.get("file_path") if isinstance(tool_input, dict) else None
    if not isinstance(path, str) or not path.endswith(".py"):
        return []
    failures = []
    for name, cmd in [
        ("ruff", [PY, "-m", "ruff", "check", path]),
        ("pyright", [PY, "-m", "pyright", path]),
        ("csfw check", [PY, "-m", "csfw", "hook", "post-edit"]),
    ]:
        ok, out = run(cmd, stdin=raw if name == "csfw check" else None)
        if not ok:
            failures.append(f"== {name} ==\n{out}")
    return failures


def stop(data: dict[str, object]) -> list[str]:
    if data.get("stop_hook_active"):
        return []
    failures = []
    for name, cmd in [
        ("ruff", [PY, "-m", "ruff", "check", "."]),
        ("pyright", [PY, "-m", "pyright"]),
        ("pytest (includes rule coverage)", [PY, "-m", "pytest", "-q"]),
        ("csfw check", [PY, "-m", "csfw", "check"]),
        ("csfw scenarios", [PY, "-m", "csfw", "scenarios"]),
        ("csfw explore", [PY, "-m", "csfw", "explore"]),
        ("csfw mutate", [PY, "-m", "csfw", "mutate", "--jobs", "4"]),
        ("conduct mutate", [PY, "scripts/check_conduct.py"]),
    ]:
        ok, out = run(cmd)
        if not ok:
            failures.append(f"== {name} ==\n{out}")
    return failures


def main() -> int:
    event = sys.argv[1] if len(sys.argv) > 1 else ""
    raw = sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        data = {}
    failures = post_edit(data, raw) if event == "post-edit" else stop(data)
    if not failures:
        return 0
    sys.stderr.write("\n\n".join(failures) + "\n\nFix these before continuing.\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
