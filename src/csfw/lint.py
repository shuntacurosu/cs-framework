"""Static analysis of concept source files (CS3xx).

Concept independence is the property everything else rests on, so it is checked
from the source, not trusted from instructions.
"""

from __future__ import annotations

import ast
import contextlib
import inspect
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .concept import Concept
from .diagnostics import Diagnostic

AUTHORING_API = frozenset({"Concept", "action", "query", "invariant"})
_DECORATORS = frozenset({"action", "query", "invariant"})


@dataclass
class _ConceptSite:
    name: str
    path: Path
    node: ast.ClassDef


def concept_files(concepts: Iterable[type[Concept]]) -> list[Path]:
    files: list[Path] = []
    for cls in concepts:
        src = inspect.getsourcefile(cls)
        if src and Path(src) not in files:
            files.append(Path(src))
    return files


def lint_files(paths: Iterable[Path], root: Path | None = None) -> list[Diagnostic]:
    trees: dict[Path, ast.Module] = {}
    for p in paths:
        trees[p] = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
    sites: list[_ConceptSite] = []
    for path, tree in trees.items():
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and _is_concept(node):
                sites.append(_ConceptSite(node.name, path, node))
    by_name = {s.name: s for s in sites}
    diags: list[Diagnostic] = []
    for path, tree in trees.items():
        own = {s.name for s in sites if s.path == path}
        if not own:
            continue
        diags += _check_imports(path, tree, own, by_name, root)
        for site in (s for s in sites if s.path == path):
            diags += _check_class(site, by_name, root)
    return diags


def _is_concept(node: ast.ClassDef) -> bool:
    for base in node.bases:
        if isinstance(base, ast.Name) and base.id == "Concept":
            return True
        if isinstance(base, ast.Attribute) and base.attr == "Concept":
            return True
    return False


def _loc(path: Path, node: ast.AST, root: Path | None) -> str:
    shown = path
    if root is not None:
        with contextlib.suppress(ValueError):
            shown = path.resolve().relative_to(root.resolve())
    return f"{shown.as_posix()}:{getattr(node, 'lineno', 0)}"


def _check_imports(
    path: Path, tree: ast.Module, own: set[str], by_name: dict[str, _ConceptSite],
    root: Path | None,
) -> list[Diagnostic]:
    diags: list[Diagnostic] = []
    other_modules = {
        s.path.stem: s.name for s in by_name.values() if s.path != path
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            top = module.split(".")[0]
            if top == "csfw":
                bad = [a.name for a in node.names if a.name not in AUTHORING_API]
                if module != "csfw" or bad:
                    diags.append(Diagnostic(
                        "CS303", f"{path.stem}:{module}",
                        f"concept module imports {bad or module} from {module}; only "
                        f"{sorted(AUTHORING_API)} from csfw are allowed",
                        _loc(path, node, root)))
                continue
            for alias in node.names:
                target = by_name.get(alias.name)
                if target and target.path != path:
                    diags.append(Diagnostic(
                        "CS301", f"{sorted(own)[0]}->{alias.name}",
                        f"imports concept {alias.name} from {module or '.'}",
                        _loc(path, node, root)))
            last = module.split(".")[-1] if module else ""
            if last in other_modules:
                diags.append(Diagnostic(
                    "CS301", f"{sorted(own)[0]}->{other_modules[last]}",
                    f"imports from module '{module}', which defines concept "
                    f"{other_modules[last]}", _loc(path, node, root)))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "csfw":
                    diags.append(Diagnostic(
                        "CS303", f"{path.stem}:{alias.name}",
                        f"'import {alias.name}' exposes framework internals; use "
                        f"'from csfw import ...' with {sorted(AUTHORING_API)}",
                        _loc(path, node, root)))
                elif parts[-1] in other_modules:
                    diags.append(Diagnostic(
                        "CS301", f"{sorted(own)[0]}->{other_modules[parts[-1]]}",
                        f"imports module '{alias.name}', which defines concept "
                        f"{other_modules[parts[-1]]}", _loc(path, node, root)))
    return diags


def _decorator_names(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    names: set[str] = set()
    for d in fn.decorator_list:
        target = d.func if isinstance(d, ast.Call) else d
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, ast.Attribute):
            names.add(target.attr)
    return names


def _check_class(
    site: _ConceptSite, by_name: dict[str, _ConceptSite], root: Path | None
) -> list[Diagnostic]:
    diags: list[Diagnostic] = []
    node = site.node
    if not ast.get_docstring(node):
        diags.append(Diagnostic("CS306", site.name, f"{site.name} has no purpose docstring",
                                _loc(site.path, node, root)))
    actions: set[str] = set()
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and \
                "action" in _decorator_names(item):
            actions.add(item.name)
    for item in node.body:
        if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        decorators = _decorator_names(item)
        public = not item.name.startswith("_")
        if public and not decorators & _DECORATORS:
            diags.append(Diagnostic(
                "CS304", f"{site.name}.{item.name}",
                f"{site.name}.{item.name} is public but not an action, query or invariant",
                _loc(site.path, item, root)))
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in by_name and sub.id != site.name:
            diags.append(Diagnostic(
                "CS302", f"{site.name}->{sub.id}",
                f"{site.name} refers to concept {sub.id}", _loc(site.path, sub, root)))
        elif isinstance(sub, (ast.Global, ast.Nonlocal)):
            diags.append(Diagnostic(
                "CS307", f"{site.name}:{','.join(sub.names)}",
                f"{site.name} declares global/nonlocal {sub.names}",
                _loc(site.path, sub, root)))
        elif (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute)
              and isinstance(sub.func.value, ast.Name) and sub.func.value.id == "self"
              and sub.func.attr in actions):
            diags.append(Diagnostic(
                "CS305", f"{site.name}.{sub.func.attr}",
                f"{site.name} calls its own action self.{sub.func.attr}(...)",
                _loc(site.path, sub, root)))
    return _dedupe(diags)


def _dedupe(diags: list[Diagnostic]) -> list[Diagnostic]:
    seen: set[tuple[str, str]] = set()
    out: list[Diagnostic] = []
    for d in diags:
        if (d.code, d.subject) not in seen:
            seen.add((d.code, d.subject))
            out.append(d)
    return out
