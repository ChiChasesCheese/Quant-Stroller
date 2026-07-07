"""run_experiment — the mandatory chokepoint every backtest goes through."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from quant.backtest.engine import BacktestEngine, SignalFn, VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.backtest.trades import trade_stats, trades_from_weights
from quant.config import market_config
from quant.core.clock import daily_periods_per_year
from quant.core.cost_model import resolve_fee_bps
from quant.core.market_structure import ConstructFn, MarketStructure, TradeMode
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

# ``ConstructFn`` (the post-signal portfolio-shaping hook: vol-target / turnover-reduction,
# taking the raw weights AND the bundle so it can read prices for risk scaling) is defined once
# in ``quant.core.market_structure`` — the same module that produces one via ``as_construct`` —
# and imported here, so the seam contract has a single home.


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
    fee_bps: float | pd.DataFrame | None = None,
    cost_scenario: str | None = None,
    n_folds: int = 5,
    exp_id: str | None = None,
    construct: ConstructFn | None = None,
    engine: BacktestEngine = _DEFAULT_ENGINE,
    market: str | None = None,
    declared_mode: TradeMode | None = None,
    hedge_cols: Sequence[str] = (),
    use_ledger_trials: bool = True,
    stack: str | None = None,
) -> ExperimentResult:
    exp_id = exp_id or uuid.uuid4().hex[:12]
    # 策略栈层(alpha/overlay/book):实验声明自己主张的是什么——选股/择时 edge、风险覆盖、
    # 还是组合拼装。不传则按 family 名回填(legacy 兼容)。scoreboard 按层分组呈现,
    # overlay 的 beta+风控 Sharpe 从此不和横截面 alpha 同榜。取值见 ledger.STACKS / ADR-0001。
    if stack is not None and stack not in ledger.STACKS:
        raise ValueError(f"stack must be one of {ledger.STACKS}, got {stack!r}")
    stack = stack or ledger.infer_stack(family)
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
    # Cost basis: an explicit fee_bps wins; else a named cost_scenario resolves to that market's
    # MEASURED cost (market_data/reference/cost_profiles.csv); else the academic 5.0 default —
    # so existing experiments (no fee_bps, no cost_scenario) are byte-for-byte unchanged.
    fee_bps = resolve_fee_bps(fee_bps, market=market, scenario=cost_scenario)
    fee = fee_bps / 10_000.0  # float -> fraction, or (date x asset) bps panel -> fraction panel
    close = bundle["close"]

    # The constructor (vol-target / turnover-reduction) is composed with the raw signal into the
    # `intended_signal`: the book you MEANT to trade, before market physics constrain it. A leaky
    # constructor fails the truncation gate just as a leaky signal does. construct=None is the
    # identity, so behavior is byte-for-byte unchanged from before the hook existed.
    intended_signal: SignalFn = signal_fn
    if construct is not None:

        def intended_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
            return construct(signal_fn(b), b)

    # `market=` is the single source of market structure. When named (and no custom construct
    # already owns enforcement), the no-short / price-limit rules are auto-applied to the traded
    # book as the LAST step — so a caller names the market once for annualization, the trade_mode
    # gate, AND enforcement, instead of also re-passing MarketStructure.from_market(market) as a
    # construct (the two could silently disagree). Permissive markets (US / crypto / FX:
    # allow_short, no price limit) make enforce a no-op, so only A-shares are affected. Declared
    # hedge legs (a futures short in a shortable venue) are exempt from the single-name no-short.
    effective_signal: SignalFn = intended_signal
    if market is not None and construct is None:
        _ms = MarketStructure.from_market(market)
        _hedges = tuple(hedge_cols)

        def effective_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
            w = intended_signal(b).copy()
            free = [c for c in w.columns if c not in _hedges]
            w[free] = _ms.enforce(w[free], b["close"][free])
            return w

    gates: list[GateResult] = [
        data_quality_gate(close),
        truncation_invariance_gate(effective_signal, bundle),
    ]
    # capability awareness runs on the INTENDED (pre-enforce) book: shorting a no-short market
    # FAILs here even though `effective_signal` would trade it long-only — so an un-achievable
    # L/S headline surfaces instead of being silently enforced away.
    if market is not None:
        gates.append(
            trade_mode_gate(
                intended_signal(bundle),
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
    # Cumulative DSR (BACKLOG 框架高优先): charge the gate with EVERY trial this direction
    # ever spent, not just this call's sweep — prior runs live in the append-only ledger.
    # The realized Sharpe dispersion of those runs replaces the analytic null when deep
    # enough (≥3 runs). Fresh ledgers (every test's tmp_path) have zero history, so the
    # default is byte-identical there; use_ledger_trials=False restores the local count.
    effective_trials = int(n_trials)
    realized_sr_std: float | None = None
    if use_ledger_trials:
        prior_trials, realized_sr_std = ledger.family_history(
            ledger_root, family, exclude_exp_id=exp_id
        )
        effective_trials = int(n_trials) + prior_trials
    dsr = deflated_sharpe_gate(
        oos, effective_trials, periods_per_year=periods_per_year, trials_sr_std=realized_sr_std
    )
    gates.append(dsr)
    gates.append(crowding_warn(family, root=ledger_root))

    blocked = any(g.severity is Severity.FAIL for g in gates)
    verdict = "REJECT" if blocked else "PASS"

    ledger.record(
        {
            "exp_id": exp_id,
            "family": family,
            "stack": stack,
            "market": str(market) if market else "",
            "verdict": verdict,
            "sharpe": float(sharpe),
            "lookback": int(lookback),
            "holding": int(holding),
            # local count on purpose: family_history SUMS this column across runs, so the
            # stored value must be this run's own budget (the effective figure is derived).
            "n_trials": int(n_trials),
            "n_trials_effective": effective_trials,
            "dsr_prob": float(dsr.detail.get("prob", float("nan"))),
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
