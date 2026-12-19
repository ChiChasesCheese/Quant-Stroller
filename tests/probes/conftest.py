"""Outcome guard for probes: a probe must never report itself as ``skipped`` (ADR-0012 /
qs-e1nu.22).

The AST criterion in ``quant.probes.probe_shape`` only sees skip shapes that the probe file
**writes itself**. The trap measured in qs-e1nu.19 is different: ``Skipped`` is raised by the
production code being called, passes through ``pytest.raises`` (which only catches ``Exception``)
and escapes the probe body. That is statically invisible, and the outcome is that the claim is
recorded as skipped and stays green forever.

A ``strict=True`` xfail rules on two outcomes, red and green (XPASS); **skipped is the one
outcome it does not cover**. So this file supplies the other half at the outcome level: a probe's
outcome may only be passed / failed / xfailed.

**There is deliberately no switch.** An "this probe may skip" exemption marker would immediately
become the hiding place of the next mute probe. If the environment really cannot supply what the
probe needs, then the claim is not yet executable evidence and should be rewritten with
injection/mocks, not swapped for a quiet green on CI.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from quant.probes import silent_skip_verdict

if TYPE_CHECKING:  # pragma: no cover - for type checking only
    from collections.abc import Generator


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, Any, Any]:
    report = yield
    # ``wasxfail`` = this skipped is really how pytest books an xfail (it uses the same outcome),
    # which is a probe **working normally** and must not be blocked.
    if report.skipped and not hasattr(report, "wasxfail"):
        report.outcome = "failed"
        report.longrepr = silent_skip_verdict(report.nodeid, str(report.longrepr))
    return report
