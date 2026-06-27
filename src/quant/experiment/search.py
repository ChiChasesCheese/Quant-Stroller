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
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd

from quant.backtest.engine import SignalFn
from quant.data.quality import Severity
from quant.experiment.harness import run_experiment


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
    ``n_trials == grid size`` so multiple testing is accounted for mechanically.

    For each combo: build the signal via ``signal_factory(**params)``, run it through the
    mandatory gated chokepoint, and emit one row (the params + verdict + sharpe + the failing
    gate names + the ``n_trials`` it was charged). The frame is sorted by Sharpe descending.

    ``run_kwargs`` is forwarded to ``run_experiment`` (e.g. ``fee_bps``, ``n_folds``,
    ``periods_per_year``, ``construct``); ``n_trials`` and ``exp_id`` are set by the sweep and
    must not be supplied.
    """
    keys = list(grid)
    combos = [
        dict(zip(keys, values, strict=True)) for values in itertools.product(*(grid[k] for k in keys))
    ]
    grid_size = len(combos)

    rows: list[dict[str, Any]] = []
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
            **run_kwargs,
        )
        failing = [g.name for g in result.gates if g.severity is Severity.FAIL]
        rows.append(
            {
                **params,
                "exp_id": result.exp_id,
                "verdict": result.verdict,
                "sharpe": result.sharpe,
                "n_trials": grid_size,
                "failing_gate": ",".join(failing),
            }
        )

    frame = pd.DataFrame(rows)
    return frame.sort_values("sharpe", ascending=False).reset_index(drop=True)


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
