"""Command line interface. Every command exits non-zero when it finds a problem.

    csfw check     definitions, reaction graph, concept source (CS1xx-CS3xx)
    csfw explore   bounded exhaustive exploration of the implementation (CS4xx)
    csfw mutate    reaction-level mutation testing against the test command (CS501)
    csfw verify    check + explore + tests: the full gate
    csfw spec      compact rendering of the whole application
    csfw explain   rationale and fix for a rule code
    csfw hook      Claude Code hook entry points (pre-edit, post-edit, stop)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import config as config_mod
from .diagnostics import RULES, Diagnostic, SpecError, apply_allow
from .explore import explore
from .lint import concept_files, lint_files
from .mutate import BaselineError, mutate, run_tests
from .spec import render_json, render_text


def _check(cfg: config_mod.Config) -> list[Diagnostic]:
    try:
        factory = cfg.factory()
        app = factory()
        diags = list(app.diagnostics)
        concepts = app.concepts
    except SpecError as exc:
        diags = list(exc.diagnostics)
        concepts = exc.concepts
    except Exception as exc:
        return [Diagnostic("CS903", cfg.app, f"{type(exc).__name__}: {exc}")]
    diags += lint_files(concept_files(type(c) for c in concepts), cfg.root)
    return diags


def _scoped(
    cfg: config_mod.Config, diags: list[Diagnostic], prefixes: Sequence[str]
) -> list[Diagnostic]:
    allow = {k: v for k, v in cfg.allow.items() if k.split(" ")[0][:3] in prefixes}
    remaining, meta = apply_allow(diags, allow)
    return remaining + meta


def _count(diags: list[Diagnostic]) -> str:
    return "ok" if not diags else f"{len(diags)} problem(s)"


def _emit(diags: list[Diagnostic], as_json: bool, summary: str, stream: Any = None) -> None:
    out = stream or sys.stdout
    if as_json:
        json.dump({"ok": not diags, "summary": summary,
                   "diagnostics": [d.to_json() for d in diags]}, out, indent=2)
        out.write("\n")
        return
    for d in diags:
        out.write(d.render() + "\n\n")
    out.write(summary + "\n")


def cmd_check(cfg: config_mod.Config, as_json: bool) -> int:
    diags = _scoped(cfg, _check(cfg), ("CS1", "CS2", "CS3", "CS9"))
    _emit(diags, as_json, f"csfw check: {_count(diags)}")
    return 1 if diags else 0


def _explore(cfg: config_mod.Config, depth: int | None) -> tuple[list[Diagnostic], str]:
    if depth is not None:
        cfg.explore.depth = depth
    result = explore(cfg.factory(), cfg.explore)
    diags = _scoped(cfg, result.diagnostics, ("CS4",))
    return diags, f"csfw explore: {result.summary()}; {_count(diags)}"


def cmd_explore(cfg: config_mod.Config, as_json: bool, depth: int | None) -> int:
    diags, summary = _explore(cfg, depth)
    _emit(diags, as_json, summary)
    return 1 if diags else 0


def cmd_mutate(cfg: config_mod.Config, as_json: bool, jobs: int) -> int:
    try:
        result = mutate(cfg.factory(), cfg.test, cfg.root, jobs=jobs)
    except BaselineError as exc:
        print(f"csfw mutate: {exc}", file=sys.stderr)
        return 1
    diags = _scoped(cfg, result.diagnostics, ("CS5",))
    _emit(diags, as_json, f"csfw mutate: {result.summary()}; {_count(diags)}")
    return 1 if diags else 0


def cmd_verify(cfg: config_mod.Config, as_json: bool, stream: Any = None) -> int:
    diags = _scoped(cfg, _check(cfg), ("CS1", "CS2", "CS3", "CS9"))
    parts = [f"check {'ok' if not diags else 'FAILED'}"]
    if not any(d.code == "CS903" or d.severity == "error" for d in diags):
        found, summary = _explore(cfg, None)
        diags += found
        parts.append(summary.removeprefix("csfw "))
    tests_ok = run_tests(cfg.test, cfg.root, None, timeout=600)
    parts.append(f"tests {'ok' if tests_ok else 'FAILED: ' + ' '.join(cfg.test)}")
    _emit(diags, as_json, "csfw verify: " + "; ".join(parts), stream)
    return 1 if diags or not tests_ok else 0


def cmd_spec(cfg: config_mod.Config, as_json: bool) -> int:
    app = cfg.factory()()
    if as_json:
        print(json.dumps(render_json(app), indent=2))
    else:
        print(render_text(app))
    return 0


def cmd_explain(code: str) -> int:
    rule = RULES.get(code.upper())
    if rule is None:
        print(f"unknown rule {code}. Known: {', '.join(RULES)}")
        return 1
    print(f"{rule.code} ({rule.severity}) {rule.title}\nwhy: {rule.why}\nfix: {rule.fix}")
    return 0


# -- Claude Code hooks -----------------------------------------------------

def _hook_input() -> dict[str, Any]:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _edited_path(data: dict[str, Any]) -> Path | None:
    tool_input = data.get("tool_input") or {}
    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
    return Path(raw) if raw else None


def hook_pre(cfg: config_mod.Config) -> int:
    """PreToolUse on Edit/Write: block edits outside [tool.csfw.agent] editable."""
    path = _edited_path(_hook_input())
    if path is None or not cfg.editable:
        return 0
    try:
        rel = path.resolve().relative_to(cfg.root.resolve()).as_posix()
    except ValueError:
        rel = path.as_posix()
    if any(rel == e.rstrip("/") or rel.startswith(e.rstrip("/") + "/") for e in cfg.editable):
        return 0
    sys.stderr.write(
        f"csfw: '{rel}' is outside the editable area {cfg.editable}. Configuration, the "
        f"allow list and the framework are fixed; express the change as concepts, "
        f"reactions or tests instead.\n"
    )
    return 2


def hook_post(cfg: config_mod.Config) -> int:
    """PostToolUse on Edit/Write: feed check failures straight back to the agent."""
    path = _edited_path(_hook_input())
    if path is None or path.suffix not in (".py", ".toml"):
        return 0
    diags = _scoped(cfg, _check(cfg), ("CS1", "CS2", "CS3", "CS9"))
    if not diags:
        return 0
    sys.stderr.write(f"csfw check failed after editing {path.name}:\n\n")
    _emit(diags, False, f"{len(diags)} problem(s); fix them before continuing.", sys.stderr)
    return 2


def hook_stop(cfg: config_mod.Config) -> int:
    """Stop: refuse to finish while the full gate fails (once per stop attempt)."""
    if _hook_input().get("stop_hook_active"):
        return 0
    if cmd_verify(cfg, False, sys.stderr) == 0:
        return 0
    sys.stderr.write("\ncsfw verify failed; the work is not done.\n")
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="csfw", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--project", type=Path, default=None, help="project directory")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    p_explore = sub.add_parser("explore")
    p_explore.add_argument("--depth", type=int, default=None)
    p_mutate = sub.add_parser("mutate")
    p_mutate.add_argument("--jobs", type=int, default=4)
    sub.add_parser("verify")
    sub.add_parser("spec")
    p_explain = sub.add_parser("explain")
    p_explain.add_argument("code")
    p_hook = sub.add_parser("hook")
    p_hook.add_argument("event", choices=["pre-edit", "post-edit", "stop"])
    args = parser.parse_args(argv)

    if args.command == "explain":
        return cmd_explain(args.code)
    try:
        cfg = config_mod.load(args.project)
    except config_mod.ConfigError as exc:
        if args.command == "hook":
            return 0  # not a csfw project: hooks stay out of the way
        print(f"csfw: {exc}", file=sys.stderr)
        return 1

    if args.command == "check":
        return cmd_check(cfg, args.json)
    if args.command == "explore":
        return cmd_explore(cfg, args.json, args.depth)
    if args.command == "mutate":
        return cmd_mutate(cfg, args.json, args.jobs)
    if args.command == "verify":
        return cmd_verify(cfg, args.json)
    if args.command == "spec":
        return cmd_spec(cfg, args.json)
    return {"pre-edit": hook_pre, "post-edit": hook_post, "stop": hook_stop}[args.event](cfg)


if __name__ == "__main__":
    raise SystemExit(main())
