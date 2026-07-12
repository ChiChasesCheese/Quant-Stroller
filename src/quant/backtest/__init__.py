"""Backtest engines + the one obvious way to pick one.

Two canonical engines behind the `BacktestEngine` seam:

- **`VectorEngine`** — vectorized purged/embargo research engine; the home of the
  gates (DSR/PBO via `run_experiment`). `session_aware=True` for intraday. This is
  the *research / discovery* gate. Cheap, run thousands of times in a sweep.
- **`NautilusEngine`** (optional `[nautilus]` extra) — event-driven, execution-
  realistic; the *e2e / fidelity* gate and the path toward live. Run a few times
  on the strategies that already cleared the research gate.

`engine_for(mode)` is the single entry point: ``"research"`` → VectorEngine,
``"e2e"`` → NautilusEngine. A strategy is "confirmed" only when it clears both
gates (`true AND true`)."""

from quant.backtest.differential import DiffReport, differential_compare
from quant.backtest.engine import (
    BacktestEngine,
    SimEngine,
    VectorEngine,
    session_returns,
)
from quant.backtest.metrics import (
    BacktestResult,
    compute_metrics,
    martin_ratio,
    ulcer_index,
)


def engine_for(mode: str = "research", **kwargs: object) -> object:
    """Pick a canonical engine by role.

    ``"research"`` → `VectorEngine` (vectorized + gates; the default).
    ``"e2e"`` → `NautilusEngine` (execution-realistic; needs the `[nautilus]` extra).
    ``"shadow"`` → `VectorbtEngine` (vectorbt cross-check of VectorEngine; needs the
    `[vectorbt]` extra). Not a canonical gate — a differential engine for confidence."""
    if mode == "research":
        return VectorEngine(**kwargs)  # type: ignore[arg-type]
    if mode == "e2e":
        from quant.backtest.nautilus_engine import NautilusEngine

        return NautilusEngine(**kwargs)  # type: ignore[arg-type]
    if mode == "shadow":
        from quant.backtest.vectorbt_engine import VectorbtEngine

        return VectorbtEngine(**kwargs)  # type: ignore[arg-type]
    raise ValueError(f"unknown engine mode {mode!r}; use 'research', 'e2e', or 'shadow'")


__all__ = [
    "BacktestEngine",
    "BacktestResult",
    "DiffReport",
    "SimEngine",
    "VectorEngine",
    "compute_metrics",
    "differential_compare",
    "engine_for",
    "martin_ratio",
    "session_returns",
    "ulcer_index",
]
