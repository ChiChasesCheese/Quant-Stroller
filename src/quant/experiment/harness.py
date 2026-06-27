"""run_experiment — the mandatory chokepoint every backtest goes through."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.backtest.trades import trade_stats, trades_from_weights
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
# A portfolio-construction hook: post-process a signal's raw weight panel into the
# weights actually traded (vol-target / turnover-reduction). It takes the raw weights
# AND the bundle, so it can read prices/returns for risk scaling.
ConstructFn = Callable[[pd.DataFrame, dict[str, pd.DataFrame]], pd.DataFrame]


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
) -> tuple[pd.Series, pd.DataFrame, pd.DataFrame]:
    """Out-of-sample portfolio returns plus the realized OOS weight/return panels.

    The weight panel is each fold's held positions (``w_test``) and the return
    panel the same-day asset returns aligned to those weights; concatenated over
    folds they feed ``trades_from_weights`` for trade-quality stats. No lookahead.
    """
    close = bundle["close"]
    pieces: list[pd.Series] = []
    weight_pieces: list[pd.DataFrame] = []
    return_pieces: list[pd.DataFrame] = []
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
        rets_test = rets.loc[test]
        port = (w_test * rets_test).sum(axis=1) - cost
        pieces.append(port)
        weight_pieces.append(w_test)
        return_pieces.append(rets_test)
    if not pieces:
        empty = pd.DataFrame()
        return pd.Series(dtype=float), empty, empty
    weights = pd.concat(weight_pieces).sort_index().fillna(0.0)
    returns = pd.concat(return_pieces).reindex_like(weights).fillna(0.0)
    return pd.concat(pieces), weights, returns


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
    construct: ConstructFn | None = None,
) -> ExperimentResult:
    exp_id = exp_id or uuid.uuid4().hex[:12]
    embargo = max(int(lookback), int(holding))
    fee = fee_bps / 10_000.0  # float -> fraction, or (date x asset) bps panel -> fraction panel
    close = bundle["close"]

    # The constructor (vol-target / turnover-reduction) is composed with the raw signal
    # into a single effective_signal used EVERYWHERE the raw signal would be — both the
    # truncation gate and the OOS engine — so the whole signal+construct pipeline is
    # gated for causality: a leaky constructor (e.g. one that peeks ahead) fails the
    # truncation gate just as a leaky signal does. construct=None is the identity, so
    # behavior is byte-for-byte unchanged from before the hook existed.
    effective_signal: SignalFn = signal_fn
    if construct is not None:

        def effective_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
            return construct(signal_fn(b), b)

    gates: list[GateResult] = [
        data_quality_gate(close),
        truncation_invariance_gate(effective_signal, bundle),
    ]

    oos, oos_weights, oos_asset_rets = _oos_returns(effective_signal, bundle, embargo, n_folds, fee)
    metrics = compute_metrics((1 + oos).cumprod(), periods_per_year=periods_per_year)
    sharpe = metrics.sharpe
    trades = trades_from_weights(oos_weights, oos_asset_rets)
    trade_summary = trade_stats(trades)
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
    return ExperimentResult(
        exp_id,
        verdict,
        float(sharpe),
        gates,
        {"max_dd": metrics.max_drawdown, "trades": trade_summary},
    )
