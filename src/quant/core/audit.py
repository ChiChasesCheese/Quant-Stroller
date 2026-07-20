"""Shared audit vocabulary for data quality and experiment gates.

``Severity`` and ``GateResult`` used to live on opposite sides of the
data↔experiment cycle (Severity in ``data.quality``, GateResult in
``experiment.gates``). Fundamentals quality needed both, so it imported
experiment and closed the ring. Both types belong on the foundation tier;
``data`` and ``experiment`` re-export for callers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Severity(StrEnum):
    OK = "ok"
    WARN = "warn"
    FAIL = "fail"


@dataclass
class GateResult:
    name: str
    severity: Severity
    message: str
    detail: dict[str, Any] = field(default_factory=dict)
