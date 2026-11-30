"""Every rule must be triggered by at least one test.

Each Diagnostic created while the full suite runs is recorded; if any code in RULES
was never produced, the run fails. A rule nobody can trigger is a rule nobody
checked, and a check that never fires in tests may not work at all.
"""

from typing import Any

import pytest

from csfw import diagnostics

_emitted: set[str] = set()
_original_init = diagnostics.Diagnostic.__init__


def _recording_init(self: diagnostics.Diagnostic, code: str, *args: Any, **kwargs: Any) -> None:
    _emitted.add(code)
    _original_init(self, code, *args, **kwargs)


diagnostics.Diagnostic.__init__ = _recording_init  # type: ignore[method-assign]


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    config = session.config
    full_run = (not config.option.keyword and not config.option.markexpr
                and config.args == list(config.getini("testpaths")))
    if not full_run or exitstatus != 0:
        return
    missing = sorted(set(diagnostics.RULES) - _emitted)
    if missing:
        print(f"\nrules never triggered by any test: {missing}")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
