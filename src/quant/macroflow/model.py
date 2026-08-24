"""Back-compat shim — the learner seam now lives in :mod:`quant.model.learners`.

Moved 2026-08-23 so the cross-section work (qs-5acp) shares one implementation instead of a
macroflow-private copy. Import from ``quant.model.learners`` in new code.
"""

from __future__ import annotations

from quant.model.learners import KINDS, FitResult, ModelSpec, fit_predict

__all__ = ["KINDS", "FitResult", "ModelSpec", "fit_predict"]
