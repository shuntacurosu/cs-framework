"""Command line interface. Every command exits non-zero when it finds a problem.

    csfw check     definitions, reaction graph, concept source (CS1xx-CS3xx)
    csfw explore   bounded exhaustive exploration of the implementation (CS4xx)
    csfw mutate    reaction-level mutation testing against the test command (CS501)
    csfw scenarios requirement scenarios (CS603)
    csfw verify    check + scenarios + explore + tests: the full gate
    csfw guard     protected files unchanged against a base revision (CS602)
    csfw proposals counterexamples proposed as regression scenarios, not yet adopted
    csfw spec      compact rendering of the whole application
    csfw explain   rationale and fix for a rule code
    csfw hook      Claude Code hook entry points
    csfw agent-settings  recommended .claude/settings.json for this project
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import config as config_mod
from . import persist
from . import proposals as proposals_mod
from .conduct import build_conduct
from .conduct.concepts import Finishing, Observing, Verifying
from .diagnostics import RULES, Diagnostic, SpecError, apply_allow
from .explore import explore
from .guard import (
    STATE_DIR,
    GitError,
    changed_vs,
    compare_and_restore,
    snapshot,
    workspace_fingerprint,
)
from .lint import concept_files, lint_files
from .mutate import BaselineError, mutate, run_tests
from .scenario import run_scenarios
from .spec import render_json, render_text

CHECK_SCOPE = ("CS1", "CS2", "CS3", "CS6", "CS9")


def _check(cfg: config_mod.Config) -> list[Diagnostic]:
    app = None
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
    if app is not None:
        diags += _requirement_invariants(cfg, app)
    return diags


def _requirement_invariants(cfg: config_mod.Config, app: Any) -> list[Diagnostic]:
    try:
        invariants, _ = cfg.load_requirements()
    except config_mod.ConfigError as exc:
        return [Diagnostic("CS903", str(cfg.requirements), str(exc))]
    installed = {id(i) for i in app.invariants}
    return [Diagnostic("CS601", inv.name,
                       f"requirement invariant '{inv.name}' is not passed to the App")
            for inv in invariants if id(inv) not in installed]


def _scenarios(cfg: config_mod.Config) -> tuple[list[Diagnostic], int]:
    try:
        _, scenarios = cfg.load_requirements()
    except config_mod.ConfigError as exc:
        return [Diagnostic("CS903", str(cfg.requirements), str(exc))], 0
    found = run_scenarios(cfg.factory(), scenarios)
    return _scoped(cfg, found, ("CS6",)), len(scenarios)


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
    diags = _scoped(cfg, _check(cfg), CHECK_SCOPE)
    _emit(diags, as_json, f"csfw check: {_count(diags)}")
    return 1 if diags else 0


def cmd_scenarios(cfg: config_mod.Config, as_json: bool) -> int:
    diags, count = _scenarios(cfg)
    _emit(diags, as_json, f"csfw scenarios: {count} scenario(s); {_count(diags)}")
    return 1 if diags else 0


def cmd_proposals(cfg: config_mod.Config, as_json: bool) -> int:
    """List proposed regression scenarios not yet adopted. Informational: exit 0."""
    try:
        _, scenarios = cfg.load_requirements()
    except config_mod.ConfigError as exc:
        print(f"csfw proposals: {exc}", file=sys.stderr)
        return 1
    waiting = proposals_mod.pending(cfg.root / cfg.proposals, scenarios)
    if as_json:
        print(json.dumps({"file": cfg.proposals, "pending": [
            {"key": p.key, "code": p.code, "subject": p.subject, "detail": p.detail,
             "steps": [{"action": s.action_id, "inputs": s.inputs} for s in p.steps]}
            for p in waiting]}, indent=2, default=repr))
        return 0
    for p in waiting:
        print(f"{p.key} {p.code} {p.subject}: {p.detail}")
        for i, s in enumerate(p.steps, 1):
            args = ", ".join(f"{k}={v!r}" for k, v in s.inputs.items())
            print(f"  {i}. {s.action_id}({args})")
    print(f"csfw proposals: {len(waiting)} pending in {cfg.proposals}")
    return 0


def cmd_guard(
    cfg: config_mod.Config, as_json: bool, base: str | None, head: str | None = None
) -> int:
    ref = base or cfg.base
    try:
        changed = changed_vs(cfg.root, cfg.protected, ref, head)
    except GitError as exc:
        print(f"csfw guard: {exc}", file=sys.stderr)
        return 1
    target = f"{head} vs {ref}" if head else f"working tree vs {ref}"
    diags = [Diagnostic("CS602", rel, f"{rel} differs ({target})") for rel in changed]
    _emit(diags, as_json, f"csfw guard: {len(cfg.protected)} protected path(s), {target}; "
                          f"{_count(diags)}")
    return 1 if diags else 0


def _explore(cfg: config_mod.Config, depth: int | None) -> tuple[list[Diagnostic], str]:
    if depth is not None:
        cfg.explore.depth = depth
    result = explore(cfg.factory(), cfg.explore)
    diags = _scoped(cfg, result.diagnostics, ("CS4",))
    summary = f"csfw explore: {result.summary()}; {_count(diags)}"
    new = proposals_mod.record(cfg.root / cfg.proposals, result.counterexamples)
    if new:
        summary += (f"; {len(new)} counterexample(s) proposed as regression scenarios in "
                    f"{cfg.proposals} for the user to adopt")
    return diags, summary


def cmd_explore(cfg: config_mod.Config, as_json: bool, depth: int | None) -> int:
    diags, summary = _explore(cfg, depth)
    _emit(diags, as_json, summary)
    return 1 if diags else 0


def cmd_mutate(cfg: config_mod.Config, as_json: bool, jobs: int) -> int:
    try:
        _, scenarios = cfg.load_requirements()
        result = mutate(cfg.factory(), cfg.test, cfg.root, jobs=jobs, scenarios=scenarios)
    except (BaselineError, config_mod.ConfigError) as exc:
        print(f"csfw mutate: {exc}", file=sys.stderr)
        return 1
    diags = _scoped(cfg, result.diagnostics, ("CS5",))
    _emit(diags, as_json, f"csfw mutate: {result.summary()}; {_count(diags)}")
    return 1 if diags else 0


def cmd_verify(cfg: config_mod.Config, as_json: bool, stream: Any = None) -> int:
    diags, tests_ok, summary = _verify(cfg)
    _emit(diags, as_json, summary, stream)
    return 1 if diags or not tests_ok else 0


def _verify(cfg: config_mod.Config) -> tuple[list[Diagnostic], bool, str]:
    diags = _scoped(cfg, _check(cfg), CHECK_SCOPE)
    parts = [f"check {'ok' if not diags else 'FAILED'}"]
    if not any(d.code == "CS903" or d.severity == "error" for d in diags):
        found, count = _scenarios(cfg)
        diags += found
        parts.append(f"scenarios {count} {'ok' if not found else 'FAILED'}")
        found, summary = _explore(cfg, None)
        diags += found
        parts.append(summary.removeprefix("csfw "))
    tests_ok = run_tests(cfg.test, cfg.root, None, timeout=600)
    parts.append(f"tests {'ok' if tests_ok else 'FAILED: ' + ' '.join(cfg.test)}")
    return diags, tests_ok, "csfw verify: " + "; ".join(parts)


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


def _relative(cfg: config_mod.Config, path: Path) -> str:
    try:
        return path.resolve().relative_to(cfg.root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _within(rel: str, entries: Sequence[str]) -> bool:
    return any(rel == e.rstrip("/") or rel.startswith(e.rstrip("/") + "/") for e in entries)


def hook_pre(cfg: config_mod.Config) -> int:
    """PreToolUse on file tools: block protected paths and anything outside editable."""
    path = _edited_path(_hook_input())
    if path is None:
        return 0
    rel = _relative(cfg, path)
    if _within(rel, cfg.protected):
        sys.stderr.write(
            f"csfw: '{rel}' is protected (requirements, configuration and gates belong to "
            f"the user). Satisfy the requirement through concepts and reactions; if the "
            f"requirement itself is wrong, ask the user.\n"
        )
        return 2
    if cfg.editable and not _within(rel, cfg.editable):
        sys.stderr.write(
            f"csfw: '{rel}' is outside the editable area {cfg.editable}. Express the change "
            f"as concepts, reactions or tests instead.\n"
        )
        return 2
    return 0


def hook_pre_shell(cfg: config_mod.Config) -> int:
    """PreToolUse on Bash/PowerShell: remember the protected files before the command."""
    _hook_input()
    snapshot(cfg.root, cfg.protected)
    return 0


def hook_post_shell(cfg: config_mod.Config) -> int:
    """PostToolUse on Bash/PowerShell: undo whatever the command did to protected files."""
    _hook_input()
    changed = compare_and_restore(cfg.root, cfg.protected)
    if not changed:
        return 0
    diags = [Diagnostic("CS602", rel, f"the last command changed {rel}; it was restored")
             for rel in changed]
    _emit(diags, False, "protected files were restored; do not change them.", sys.stderr)
    return 2


def hook_post(cfg: config_mod.Config) -> int:
    """PostToolUse on file tools: feed check failures straight back to the agent."""
    path = _edited_path(_hook_input())
    if path is None or path.suffix not in (".py", ".toml"):
        return 0
    diags = _scoped(cfg, _check(cfg), CHECK_SCOPE)
    if not diags:
        return 0
    sys.stderr.write(f"csfw check failed after editing {path.name}:\n\n")
    _emit(diags, False, f"{len(diags)} problem(s); fix them before continuing.", sys.stderr)
    return 2


def _conduct_paths(cfg: config_mod.Config, data: dict[str, Any]) -> tuple[Path, Path]:
    session = str(data.get("session_id") or "default")
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in session)
    base = cfg.root / STATE_DIR / "conduct" / safe
    return base.with_suffix(".state"), base.with_suffix(".jsonl")


def hook_stop(cfg: config_mod.Config) -> int:
    """Stop: the code of conduct (csfw.conduct) decides whether the agent may finish.

    The hook only observes and executes: it reports the stop request with a
    fingerprint of the files, runs the gate when the conduct demands it, reports the
    real result, and turns the decision into an exit code. The rules themselves are
    reactions, checked by the same gates as any csfw app.
    """
    data = _hook_input()
    state, log = _conduct_paths(cfg, data)
    app = persist.load(build_conduct, state)
    workspace = workspace_fingerprint(cfg.root)
    flow = app.invoke(Observing.stop_requested, workspace=workspace)
    persist.append_log(flow, log)
    report = io.StringIO()
    if flow.called(Verifying.demand):
        diags, tests_ok, summary = _verify(cfg)
        _emit(diags, False, summary, report)
        failure = sorted(d.key for d in diags) + ([] if tests_ok else ["tests"])
        flow = app.invoke(Observing.verified, workspace=workspace, passed=not failure,
                          failure=failure, summary=summary, limit=cfg.max_stop_retries)
        persist.append_log(flow, log)
    persist.save(app, state)

    if flow.called(Finishing.allow):
        return 0
    if flow.called(Finishing.deny):
        denied = flow.output(Finishing.deny)
        sys.stderr.write(report.getvalue())
        sys.stderr.write(f"\ncsfw verify failed (attempt {denied['attempt']}/"
                         f"{denied['limit']}); the work is not done.\n")
        return 2
    reason = flow.output(Finishing.hand_off)["handoff"]
    handoff = cfg.root / STATE_DIR / "handoff.md"
    handoff.write_text(f"# Handed off: {reason}\n\n```\n{report.getvalue()}```\n"
                       f"Decision trace: {log.relative_to(cfg.root).as_posix()}\n",
                       encoding="utf-8")
    print(json.dumps({"systemMessage": (
        f"csfw: stopped retrying because {reason}. "
        f"Details: {handoff.relative_to(cfg.root).as_posix()}")}))
    return 0


def hook_prompt(cfg: config_mod.Config) -> int:
    """UserPromptSubmit: a new instruction from the user restarts the retry budget."""
    data = _hook_input()
    state, log = _conduct_paths(cfg, data)
    app = persist.load(build_conduct, state)
    persist.append_log(app.invoke(Observing.prompt_submitted), log)
    persist.save(app, state)
    return 0


HOOKS = {
    "pre-edit": hook_pre,
    "post-edit": hook_post,
    "pre-shell": hook_pre_shell,
    "post-shell": hook_post_shell,
    "stop": hook_stop,
    "prompt": hook_prompt,
}


def agent_settings(cfg: config_mod.Config) -> dict[str, Any]:
    """Recommended .claude/settings.json for a csfw project.

    Deny rules are enforced by Claude Code itself in every permission mode; the hooks
    add what rules cannot express. Neither reaches outside the harness, so CI must run
    `csfw guard` too.
    """
    def cmd(event: str) -> dict[str, Any]:
        return {"type": "command", "command": f"csfw hook {event}"}

    files = "Edit|Write|MultiEdit|NotebookEdit"
    shells = "Bash|PowerShell"
    deny = []
    for entry in cfg.protected:
        target = cfg.root / entry
        anchored = "/" + entry.strip("/")
        deny.append(f"Edit({anchored}/**)" if target.is_dir() else f"Edit({anchored})")
    return {
        "permissions": {"deny": deny},
        "hooks": {
            "PreToolUse": [{"matcher": files, "hooks": [cmd("pre-edit")]},
                           {"matcher": shells, "hooks": [cmd("pre-shell")]}],
            "PostToolUse": [{"matcher": files, "hooks": [cmd("post-edit")]},
                            {"matcher": shells, "hooks": [cmd("post-shell")]}],
            "Stop": [{"hooks": [cmd("stop")]}],
            "UserPromptSubmit": [{"hooks": [cmd("prompt")]}],
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="csfw", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--project", type=Path, default=None, help="project directory")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    sub.add_parser("scenarios")
    p_explore = sub.add_parser("explore")
    p_explore.add_argument("--depth", type=int, default=None)
    p_mutate = sub.add_parser("mutate")
    p_mutate.add_argument("--jobs", type=int, default=4)
    sub.add_parser("verify")
    p_guard = sub.add_parser("guard")
    p_guard.add_argument("--base", default=None)
    p_guard.add_argument("--head", default=None,
                         help="compare two revisions instead of the working tree")
    sub.add_parser("proposals")
    sub.add_parser("spec")
    sub.add_parser("agent-settings")
    p_explain = sub.add_parser("explain")
    p_explain.add_argument("code")
    p_hook = sub.add_parser("hook")
    p_hook.add_argument("event", choices=sorted(HOOKS))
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
    if args.command == "scenarios":
        return cmd_scenarios(cfg, args.json)
    if args.command == "explore":
        return cmd_explore(cfg, args.json, args.depth)
    if args.command == "mutate":
        return cmd_mutate(cfg, args.json, args.jobs)
    if args.command == "verify":
        return cmd_verify(cfg, args.json)
    if args.command == "proposals":
        return cmd_proposals(cfg, args.json)
    if args.command == "guard":
        return cmd_guard(cfg, args.json, args.base, args.head)
    if args.command == "spec":
        return cmd_spec(cfg, args.json)
    if args.command == "agent-settings":
        print(json.dumps(agent_settings(cfg), indent=2))
        return 0
    return HOOKS[args.event](cfg)


if __name__ == "__main__":
    raise SystemExit(main())
