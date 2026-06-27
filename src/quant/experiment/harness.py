"""run_experiment — the mandatory chokepoint every backtest goes through."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.data.quality import Severity
from quant.experiment import ledger
from quant.experiment.gates import (
    GateResult,
    crowding_warn,
    data_quality_gate,
    deflated_sharpe_gate,
    truncation_invariance_gate,
)
from quant.experiment.splits import purged_embargo_split

SignalFn = Callable[[dict[str, pd.DataFrame]], pd.DataFrame]


@dataclass
class ExperimentResult:
    exp_id: str
    verdict: str
    sharpe: float
    gates: list[GateResult] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)


def _oos_returns(
    signal_fn: SignalFn,
    bundle: dict[str, pd.DataFrame],
    embargo: int,
    n_folds: int,
    fee: float | pd.DataFrame,
) -> pd.Series:
    close = bundle["close"]
    pieces: list[pd.Series] = []
    rets = close.pct_change(fill_method=None)
    for _train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
        win = {k: v.loc[: test.max()] for k, v in bundle.items()}
        w = signal_fn(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
        w_test = w.loc[test]
        dw = w_test.diff().abs().fillna(0.0)
        if isinstance(fee, pd.DataFrame):
            # per-(date, asset) cost fraction — realistic, name-specific
            cost = (dw * fee.reindex(index=dw.index, columns=dw.columns).fillna(0.0)).sum(axis=1)
        else:
            cost = dw.sum(axis=1) * fee
        port = (w_test * rets.loc[test]).sum(axis=1) - cost
        pieces.append(port)
    return pd.concat(pieces) if pieces else pd.Series(dtype=float)


def run_experiment(
    signal_fn: SignalFn,
    bundle: dict[str, pd.DataFrame],
    *,
    family: str,
    lookback: int,
    holding: int,
    n_trials: int,
    ledger_root: Path,
    periods_per_year: int = 252,
    fee_bps: float | pd.DataFrame = 5.0,
    n_folds: int = 5,
    exp_id: str | None = None,
) -> ExperimentResult:
    exp_id = exp_id or uuid.uuid4().hex[:12]
    embargo = max(int(lookback), int(holding))
    fee = fee_bps / 10_000.0  # float -> fraction, or (date x asset) bps panel -> fraction panel
    close = bundle["close"]
    gates: list[GateResult] = [
        data_quality_gate(close),
        truncation_invariance_gate(signal_fn, bundle),
    ]

    oos = _oos_returns(signal_fn, bundle, embargo, n_folds, fee)
    metrics = compute_metrics((1 + oos).cumprod(), periods_per_year=periods_per_year)
    sharpe = metrics.sharpe
    gates.append(deflated_sharpe_gate(oos, n_trials, periods_per_year=periods_per_year))
    gates.append(crowding_warn(family, root=ledger_root))

    blocked = any(g.severity is Severity.FAIL for g in gates)
    verdict = "REJECT" if blocked else "PASS"

    ledger.record(
        {
            "exp_id": exp_id,
            "family": family,
            "verdict": verdict,
            "sharpe": float(sharpe),
            "lookback": int(lookback),
            "holding": int(holding),
            "n_trials": int(n_trials),
            **{f"gate_{g.name}": g.severity.value for g in gates},
        },
        root=ledger_root,
    )
    return ExperimentResult(exp_id, verdict, float(sharpe), gates, {"max_dd": metrics.max_drawdown})
