"""Parameter sweep with the multiple-testing haircut baked in.

freqtrade's ``hyperopt`` searches a parameter grid to maximize a metric — the canonical
overfitting machine (see ``docs/deep/parameters-and-hyperopt.md``). This sweep runs the
*same* grid search, but with one non-negotiable difference: **every single run is charged
the full size of the search as ``n_trials``** in ``run_experiment``'s deflated-Sharpe gate.

So the significance bar rises mechanically with how hard you looked: a 6-point grid means
every combo must clear the ``n_trials=6`` deflation, a 600-point grid means ``n_trials=600``.
You cannot quietly try 50 combinations and report the best one as if you had tried once —
the haircut is wired into the call, not left on the honour system. ``best()`` then refuses
to crown a "winner" unless the top-ranked combo actually survived that bar.

The charge also accumulates ACROSS rounds: the harness adds the family's cumulative prior
trials from the ledger on top of the grid size (``ledger.cumulative_trials``), while a shared
``sweep_id`` keeps this sweep's own freshly-recorded rows from double-charging its later
combos. Sweeping the same direction twice is twice the searching — the bar remembers.
"""

from __future__ import annotations

import itertools
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd

from quant.backtest.engine import SignalFn
from quant.data.quality import Severity
from quant.experiment.harness import run_experiment
from quant.experiment.overfitting import probability_of_backtest_overfitting


def sweep(
    signal_factory: Callable[..., SignalFn],
    bundle: dict[str, pd.DataFrame],
    *,
    grid: dict[str, list[Any]],
    family: str,
    lookback: int,
    holding: int,
    ledger_root: Path,
    **run_kwargs: Any,
) -> pd.DataFrame:
    """Run ``run_experiment`` over the Cartesian product of ``grid``, charging every run
    ``n_trials == grid size`` (plus the family's cumulative ledger history — see the module
    docstring) so multiple testing is accounted for mechanically.

    For each combo: build the signal via ``signal_factory(**params)``, run it through the
    mandatory gated chokepoint, and emit one row (the params + verdict + sharpe + the failing
    gate names + the ``n_trials`` it was charged). The frame is sorted by Sharpe descending.

    ``run_kwargs`` is forwarded to ``run_experiment`` (e.g. ``fee_bps``, ``n_folds``,
    ``periods_per_year``, ``construct``); ``n_trials``, ``exp_id`` and ``sweep_id`` are set by
    the sweep and must not be supplied.
    """
    frame, _ = _run_grid(
        signal_factory,
        bundle,
        grid=grid,
        family=family,
        lookback=lookback,
        holding=holding,
        ledger_root=ledger_root,
        **run_kwargs,
    )
    return frame


def _run_grid(
    signal_factory: Callable[..., SignalFn],
    bundle: dict[str, pd.DataFrame],
    *,
    grid: dict[str, list[Any]],
    family: str,
    lookback: int,
    holding: int,
    ledger_root: Path,
    **run_kwargs: Any,
) -> tuple[pd.DataFrame, dict[str, pd.Series]]:
    """Run the grid once; return the ranked frame AND each config's OOS return stream
    (keyed by exp_id) so callers can compute sweep-level diagnostics like PBO."""
    keys = list(grid)
    combos = [
        dict(zip(keys, values, strict=True))
        for values in itertools.product(*(grid[k] for k in keys))
    ]
    grid_size = len(combos)
    # One shared sweep_id: the harness adds the family's ledger history to the charge but
    # excludes rows tagged with this id, so the grid — already charged in full to every
    # combo — is not double-charged as the sweep records its own rows one by one.
    sweep_id = uuid.uuid4().hex[:12]

    rows: list[dict[str, Any]] = []
    returns: dict[str, pd.Series] = {}
    for i, params in enumerate(combos):
        signal_fn = signal_factory(**params)
        result = run_experiment(
            signal_fn,
            bundle,
            family=family,
            lookback=lookback,
            holding=holding,
            n_trials=grid_size,  # the honest haircut: N == the size of the search
            ledger_root=ledger_root,
            exp_id=f"{family}_{i}",
            sweep_id=sweep_id,
            **run_kwargs,
        )
        failing = [g.name for g in result.gates if g.severity is Severity.FAIL]
        returns[result.exp_id] = result.detail["oos_returns"]
        rows.append(
            {
                **params,
                "exp_id": result.exp_id,
                "verdict": result.verdict,
                "sharpe": result.sharpe,
                "n_trials": result.detail["n_trials"],  # grid size + the family's prior N
                "failing_gate": ",".join(failing),
            }
        )

    frame = pd.DataFrame(rows).sort_values("sharpe", ascending=False).reset_index(drop=True)
    return frame, returns


def sweep_and_pbo(
    signal_factory: Callable[..., SignalFn],
    bundle: dict[str, pd.DataFrame],
    *,
    grid: dict[str, list[Any]],
    family: str,
    lookback: int,
    holding: int,
    ledger_root: Path,
    n_splits: int = 16,
    **run_kwargs: Any,
) -> tuple[pd.DataFrame, dict[str, object]]:
    """Like :func:`sweep`, but also returns the sweep's **Probability of Backtest Overfitting**.

    DSR (charged per run inside the sweep) discounts the single best Sharpe by the grid size;
    PBO asks the complementary question of the whole grid — how often the in-sample-best combo
    lands below the median out-of-sample. Returns ``(ranked_frame, pbo_report)``."""
    frame, returns = _run_grid(
        signal_factory,
        bundle,
        grid=grid,
        family=family,
        lookback=lookback,
        holding=holding,
        ledger_root=ledger_root,
        **run_kwargs,
    )
    matrix = pd.DataFrame(returns).dropna(how="any")
    if matrix.shape[1] < 2:
        return frame, {"pbo": float("nan"), "n_splits": 0, "n_configs": int(matrix.shape[1])}
    return frame, probability_of_backtest_overfitting(matrix, n_splits=n_splits)


def best(results: pd.DataFrame) -> pd.Series | None:
    """The top-ranked combo IF it actually PASSED, else ``None``.

    ``results`` is the (Sharpe-descending) frame from :func:`sweep`. We return the highest-Sharpe
    row only when its verdict is ``"PASS"``; otherwise ``None`` — "nothing survived the haircut".
    Note the discipline: you don't get to reach past a rejected headline for a passing combo
    further down (that would be winner's-curse cherry-picking).
    """
    if results.empty:
        return None
    top = results.iloc[0]
    return top if top["verdict"] == "PASS" else None
