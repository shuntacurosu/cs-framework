"""Mutation-test the code of conduct (csfw.conduct) against tests/test_conduct.py.

The rules that decide when an agent may stop are reactions, so they get the same
treatment as any app: weaken each one and require a test to notice.
"""

from __future__ import annotations

import sys
from pathlib import Path

from csfw.conduct import build_conduct
from csfw.mutate import mutate

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
               "tests/test_conduct.py"]
    result = mutate(build_conduct, command, ROOT, jobs=4)
    for d in result.diagnostics:
        print(d.render(), end="\n\n")
    print("conduct mutate: " + result.summary())
    return 1 if result.diagnostics else 0


if __name__ == "__main__":
    raise SystemExit(main())
