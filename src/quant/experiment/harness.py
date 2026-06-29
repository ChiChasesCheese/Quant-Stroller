"""run_experiment — the mandatory chokepoint every backtest goes through."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from quant.backtest.engine import BacktestEngine, SignalFn, VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.backtest.trades import trade_stats, trades_from_weights
from quant.config import market_config
from quant.core.clock import daily_periods_per_year
from quant.core.market_structure import MarketStructure, TradeMode
from quant.data.quality import Severity
from quant.experiment import ledger
from quant.experiment.gates import (
    GateResult,
    crowding_warn,
    data_quality_gate,
    deflated_sharpe_gate,
    trade_mode_gate,
    truncation_invariance_gate,
)

# A stateless default engine instance, shared across calls (the vectorized
# purged/embargo simulation that used to live inline as ``_oos_returns``).
_DEFAULT_ENGINE: BacktestEngine = VectorEngine()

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


def run_experiment(
    signal_fn: SignalFn,
    bundle: dict[str, pd.DataFrame],
    *,
    family: str,
    lookback: int,
    holding: int,
    n_trials: int,
    ledger_root: Path,
    periods_per_year: int | None = None,
    fee_bps: float | pd.DataFrame = 5.0,
    n_folds: int = 5,
    exp_id: str | None = None,
    construct: ConstructFn | None = None,
    engine: BacktestEngine = _DEFAULT_ENGINE,
    market: str | None = None,
    declared_mode: TradeMode | None = None,
    hedge_cols: Sequence[str] = (),
) -> ExperimentResult:
    exp_id = exp_id or uuid.uuid4().hex[:12]
    # annualization: an explicit periods_per_year wins; else derive it from the named market's
    # trading calendar (crypto 365 / FX 252 / A-share ≈243 / US ≈252); else fall back to 252.
    if periods_per_year is None:
        periods_per_year = 252
        if market is not None:
            try:
                periods_per_year = daily_periods_per_year(
                    str(market_config(market).get("calendar", ""))
                )
            except Exception:
                periods_per_year = 252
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
    # capability awareness: if a market is named, sense up front whether the (post-construct)
    # signal's direction is achievable there — shorting a no-short market FAILs instead of
    # silently collapsing to long-only and leaving an un-tradeable L/S headline.
    if market is not None:
        gates.append(
            trade_mode_gate(
                effective_signal(bundle),
                MarketStructure.from_market(market),
                declared=declared_mode,
                hedge_cols=hedge_cols,
            )
        )

    oos, oos_weights, oos_asset_rets = engine.oos_returns(
        effective_signal, bundle, n_folds=n_folds, embargo=embargo, fee=fee
    )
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
        {
            # legacy keys (backward-compat — existing tests / e2e read these directly)
            "max_dd": metrics.max_drawdown,
            "trades": trade_summary,
            # the full already-computed metric set + the family tag, previously thrown away
            "family": family,
            "metrics": metrics.summary(),
            # the concatenated OOS portfolio return series — lets regime/benchmark analysis
            # run on the experiment's actual gated returns (quant.backtest.regime/benchmark)
            "oos_returns": oos,
        },
    )
