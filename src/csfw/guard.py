"""Protection of files the implementing agent must not change (CS602).

Two independent mechanisms, because hooks only see tool calls, not their effects:

* Around every shell command: ``snapshot`` before, ``compare`` after. Whatever that
  command changed inside a protected path is restored from the snapshot, so only
  the agent's change is undone, never an edit the owner made meanwhile.
* Against version control (``changed_vs``): every protected file that differs from a
  base revision. CI runs this outside the agent's reach, which is the real guarantee.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from collections.abc import Iterable
from pathlib import Path

STATE_DIR = ".csfw"


def _expand(root: Path, entries: Iterable[str]) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for entry in entries:
        target = root / entry
        if target.is_dir():
            for p in sorted(target.rglob("*")):
                if p.is_file() and "__pycache__" not in p.parts:
                    files[p.relative_to(root).as_posix()] = p
        elif target.is_file():
            files[target.relative_to(root).as_posix()] = target
    return files


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(root: Path, protected: Iterable[str]) -> None:
    state = root / STATE_DIR / "guard"
    if state.exists():
        shutil.rmtree(state)
    blobs = state / "blobs"
    blobs.mkdir(parents=True)
    manifest: dict[str, str] = {}
    for rel, path in _expand(root, protected).items():
        digest = _digest(path)
        manifest[rel] = digest
        (blobs / digest).write_bytes(path.read_bytes())
    (state / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")


def compare_and_restore(root: Path, protected: Iterable[str]) -> list[str]:
    """Return the protected files the last command changed, after undoing the change.

    Without a snapshot (no pre-command hook ran) nothing is compared.
    """
    state = root / STATE_DIR / "guard"
    manifest_path = state / "manifest.json"
    if not manifest_path.is_file():
        return []
    manifest: dict[str, str] = json.loads(manifest_path.read_text(encoding="utf-8"))
    current = _expand(root, protected)
    changed: list[str] = []
    for rel, digest in manifest.items():
        path = root / rel
        if rel not in current or _digest(path) != digest:
            changed.append(rel)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((state / "blobs" / digest).read_bytes())
    for rel, path in current.items():
        if rel not in manifest:
            changed.append(rel)
            path.unlink()
    return sorted(changed)


def changed_vs(
    root: Path, protected: Iterable[str], base: str, head: str | None = None
) -> list[str]:
    """Protected files that differ from ``base``.

    Without ``head`` the working tree is compared, including uncommitted and untracked
    files. With ``head`` two revisions are compared, which lets CI run the base
    branch's own csfw and configuration against a pull request's head, so the pull
    request cannot weaken the check that judges it.
    """
    paths = list(protected)
    if not paths:
        return []
    if head is not None:
        return sorted(set(_git(root, ["diff", "--name-only", base, head, "--", *paths])))
    diff = _git(root, ["diff", "--name-only", base, "--", *paths])
    untracked = _git(root, ["ls-files", "--others", "--exclude-standard", "--", *paths])
    return sorted(set(diff + untracked))


class GitError(Exception):
    pass


def _git(root: Path, args: list[str]) -> list[str]:
    proc = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return [line for line in proc.stdout.splitlines() if line.strip()]


_SKIP = {".git", ".venv", "venv", "__pycache__", "node_modules", STATE_DIR, ".pytest_cache",
         ".ruff_cache", ".mypy_cache"}


def workspace_fingerprint(root: Path) -> str:
    """Hash of every file the project would track (git's view when available).

    Used to tell whether anything changed since the gate last passed, no matter how
    it changed: file tools, shell commands or a person.
    """
    try:
        names = _git(root, ["ls-files", "--cached", "--others", "--exclude-standard"])
        files = sorted({n for n in names if not (set(Path(n).parts) & _SKIP)})
    except (GitError, OSError):
        files = sorted(
            p.relative_to(root).as_posix() for p in root.rglob("*")
            if p.is_file() and not (set(p.relative_to(root).parts) & _SKIP)
        )
    digest = hashlib.sha256()
    for name in files:
        path = root / name
        if not path.is_file():
            continue  # deleted but still in the index
        digest.update(name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:16]
