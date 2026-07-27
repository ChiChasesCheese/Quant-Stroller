"""run_experiment — the mandatory chokepoint every backtest goes through."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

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
from quant.experiment.capacity import decay_gate, sharpe_decay
from quant.experiment.gates import (
    GateResult,
    crowding_warn,
    data_quality_gate,
    deflated_sharpe_gate,
    overlay_net_gain_gate,
    realized_beta_gate,
    scoring_coverage_gate,
    trade_mode_gate,
    truncation_invariance_gate,
)
from quant.experiment.tearsheet import financing_gate, report_gate, strategy_tearsheet
from quant.experiment.tracking import emit_tracking
from quant.experiment.walk_forward import (
    ReestimateMode,
    grid_combinations,
    reestimate_oos_returns,
)
from quant.notify import NotificationManager, emit_notify, experiment_verdict
from quant.portfolio.allocation import net_exposure

ReestimateArg = Literal["none", "once", "rolling"]

if TYPE_CHECKING:
    from quant.backtest.costs import CostModel

# A stateless default engine instance, shared across calls (the vectorized
# purged/embargo simulation that used to live inline as ``_oos_returns``).
_DEFAULT_ENGINE: BacktestEngine = VectorEngine()

# ``ConstructFn`` (the post-signal portfolio-shaping hook: vol-target / turnover-reduction,
# taking the raw weights AND the bundle so it can read prices for risk scaling) is defined once
# in ``quant.core.market_structure`` — the same module that produces one via ``as_construct`` —
# and imported here, so the seam contract has a single home.


def _risk_report_detail(
    market: str | None,
    bundle: dict[str, pd.DataFrame],
    oos_weights: pd.DataFrame,
    periods_per_year: int,
) -> dict[str, Any]:
    """F1 fit + F3 attribution on the realized OOS book — the ``risk_report=True`` payload.

    Builds the named market's configured exposures (:func:`quant.risk.market.market_exposures`),
    fits the cross-sectional :class:`~quant.risk.FactorModel` on the bundle's close returns,
    attributes the strategy's realized OOS PnL into factor vs specific, and prices the
    final-date book's ex-ante vol (annualized by ``periods_per_year``). Returns
    ``{"skipped": <reason>}`` instead of fitting when it can't do so honestly (no ``market``,
    cross-section narrower than the market's ``min_names``), and catches everything else —
    the risk report is a passenger, it must never crash the experiment.
    """
    if market is None:
        return {"skipped": "risk_report needs market= (per-market exposure windows)"}
    close = bundle.get("close")
    if close is None or close.empty:
        return {"skipped": "bundle has no close panel"}
    try:
        # lazy imports: keep harness standalone-importable (the oos_returns lesson) and the
        # risk layer a strictly optional passenger.
        from quant.risk import FactorModel, attribute_pnl
        from quant.risk.market import DEFAULT_MIN_NAMES, market_exposures, risk_config

        min_names = int(risk_config(market).get("min_names", DEFAULT_MIN_NAMES))
        n_names = int(close.notna().any().sum())
        if n_names < min_names:
            return {"skipped": f"cross-section too narrow: {n_names} names < min_names={min_names}"}
        if oos_weights.empty:
            return {"skipped": "no realized OOS weights"}

        exposures = market_exposures(market, close, volume=bundle.get("volume"))
        returns = close.pct_change(fill_method=None)
        model = FactorModel.fit(returns, exposures)
        # The engine's oos_weights are already the HELD book (signal shifted one bar);
        # attribute_pnl shifts internally (weight formed on t-1 earns the return on t), so
        # un-shift once — its held book then equals the engine's realized book exactly.
        rets_oos = returns.reindex(index=oos_weights.index, columns=oos_weights.columns)
        attr = attribute_pnl(oos_weights.shift(-1), rets_oos, model)
        summary = attr.summary()
        by_factor = summary["by_factor"]
        assert isinstance(by_factor, pd.Series)
        top = str(by_factor.abs().idxmax())
        total = float(summary["total"])  # type: ignore[arg-type]
        exante = model.risk(oos_weights.iloc[-1].fillna(0.0)) * float(periods_per_year) ** 0.5
        return {
            "factor_share": float(summary["factor_share"]),  # type: ignore[arg-type]
            "specific_share": float(summary["specific"]) / total if total else float("nan"),  # type: ignore[arg-type]
            "top_factor": top,
            "top_factor_share": float(by_factor[top]) / total if total else float("nan"),
            "exante_vol": float(exante),
            "n_names": n_names,
            "factors": list(model.factor_names),
        }
    except Exception as exc:  # pragma: no cover - defensive: passenger must not crash the ride
        return {"skipped": f"risk step failed: {exc!r}"}


@dataclass
class ExperimentResult:
    exp_id: str
    verdict: str
    sharpe: float
    gates: list[GateResult] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)


def run_experiment(
    signal_fn: SignalFn | None,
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
    cost_model: CostModel | None = None,
    n_folds: int = 5,
    exp_id: str | None = None,
    construct: ConstructFn | None = None,
    engine: BacktestEngine = _DEFAULT_ENGINE,
    market: str | None = None,
    declared_mode: TradeMode | None = None,
    hedge_cols: Sequence[str] = (),
    beta_window: int = 126,
    beta_threshold: float = 0.15,
    use_ledger_trials: bool = True,
    stack: str | None = None,
    risk_report: bool = False,
    benchmark: SignalFn | pd.Series | None = None,
    min_delta_sharpe: float = 0.0,
    reestimate: ReestimateArg = "none",
    signal_factory: Callable[..., SignalFn] | None = None,
    param_grid: Mapping[str, Sequence[Any]] | None = None,
    notify: NotificationManager | None = None,
    target_events: Mapping[str, tuple[str, str]] | Sequence[str] | None = None,
) -> ExperimentResult:
    exp_id = exp_id or uuid.uuid4().hex[:12]
    # 策略栈层(alpha/overlay/book):实验声明自己主张的是什么——选股/择时 edge、风险覆盖、
    # 还是组合拼装。不传则按 family 名回填(legacy 兼容)。scoreboard 按层分组呈现,
    # overlay 的 beta+风控 Sharpe 从此不和横截面 alpha 同榜。取值见 ledger.STACKS / ADR-0001。
    if stack is not None and stack not in ledger.STACKS:
        raise ValueError(f"stack must be one of {ledger.STACKS}, got {stack!r}")
    stack = stack or ledger.infer_stack(family)
    if reestimate not in ("none", "once", "rolling"):
        raise ValueError(f"reestimate must be 'none'|'once'|'rolling', got {reestimate!r}")
    if reestimate != "none":
        if signal_factory is None or param_grid is None:
            raise ValueError("reestimate requires signal_factory and param_grid")
    elif signal_fn is None:
        raise ValueError("signal_fn is required when reestimate='none'")
    # qs-ctdi: this floor used to fire ONLY on the reestimate!='none' walk-forward path — a
    # FROZEN signal_fn chosen from a grid explored outside the harness (e.g. by hand, or by a
    # caller that doesn't route through quant.experiment.search.sweep) could declare any
    # n_trials it liked, including 1, with nothing checking it against the grid it was actually
    # picked from. Whenever a caller discloses that grid (``param_grid``, with or without
    # ``reestimate``), the same honest-accounting floor applies: n_trials can never undercut the
    # declared search size. Callers that never declare a grid are unaffected (unchanged from
    # before) — this closes the checkable half of the bypass, not the unknowable half (a grid
    # search the caller never tells the harness about at all has no structural fix).
    if param_grid is not None:
        _n_grid = len(grid_combinations(param_grid))
        if n_trials < _n_grid:
            raise ValueError(
                f"n_trials ({n_trials}) must be >= the declared parameter grid size "
                f"({_n_grid}) — the DSR gate is charged per grid candidate the signal was "
                "chosen from"
            )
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
    # Cost basis: an explicit ``cost_model`` wins for the non-reestimate ``VectorEngine`` path;
    # else ``fee_bps`` / ``cost_scenario`` / academic 5.0 default via resolve → as_cost_model.
    # Existing experiments (no fee_bps, no cost_scenario, no cost_model) stay byte-for-byte
    # unchanged (FlatCost(5.0)). ``fee_bps`` is always resolved too (byte-stable) because the
    # walk-forward re-estimation path (``reestimate!="none"``) calls ``reestimate_oos_returns``,
    # which does not yet accept ``cost_model`` (qs-1yp.19 scope is the primary VectorEngine path
    # only) — an explicit ``cost_model`` combined with ``reestimate!="none"`` is silently unused
    # by the walk-forward sub-calls; pass ``fee_bps=``/``cost_scenario=`` there instead.
    from quant.backtest.costs import as_cost_model

    fee_bps = resolve_fee_bps(fee_bps, market=market, scenario=cost_scenario)
    fee = fee_bps / 10_000.0  # float -> fraction, or (date x asset) bps panel -> fraction panel
    if cost_model is None:
        cost_model = as_cost_model(fee_bps)
    close = bundle["close"]

    # Optional walk-forward re-estimation (qs-rp0): wrap the caller's factory so construct +
    # market enforce apply to every fold's selected params the same way the frozen-signal path
    # composes them once. Every grid candidate feeds the leak/trade_mode gates.
    param_drift: pd.DataFrame | None = None
    active_factory: Callable[..., SignalFn] | None = None
    probe_intended_signal: SignalFn | None = None
    grid_intended_signals: list[SignalFn] = []
    grid_effective_signals: list[SignalFn] = []
    if reestimate != "none":
        assert signal_factory is not None and param_grid is not None
        _raw_factory = signal_factory
        _ms_re: MarketStructure | None = (
            MarketStructure.from_market(market)
            if market is not None and construct is None
            else None
        )
        _hedges_re = tuple(hedge_cols)

        def intended_factory(**params: Any) -> SignalFn:
            raw = _raw_factory(**params)

            def intended(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
                return construct(raw(b), b) if construct is not None else raw(b)

            return intended

        def active_factory(**params: Any) -> SignalFn:
            intended = intended_factory(**params)
            if _ms_re is None:
                return intended

            def enforced(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
                w = intended(b).copy()
                free = [c for c in w.columns if c not in _hedges_re]
                w[free] = _ms_re.enforce(w[free], b["close"][free])
                return w

            return enforced

        combinations = grid_combinations(param_grid)
        grid_intended_signals = [intended_factory(**params) for params in combinations]
        grid_effective_signals = [active_factory(**params) for params in combinations]
        probe_intended_signal = grid_intended_signals[0]
        signal_fn = grid_effective_signals[0]

    # The constructor (vol-target / turnover-reduction) is composed with the raw signal into the
    # `intended_signal`: the book you MEANT to trade, before market physics constrain it. A leaky
    # constructor fails the truncation gate just as a leaky signal does. construct=None is the
    # identity, so behavior is byte-for-byte unchanged from before the hook existed.
    assert signal_fn is not None  # narrowed: required, or built from factory probe above
    intended_signal: SignalFn = probe_intended_signal or signal_fn
    if reestimate == "none" and construct is not None:

        def intended_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
            return construct(signal_fn(b), b)

    # `market=` is the single source of market structure. When named (and no custom construct
    # already owns enforcement), the no-short / price-limit rules are auto-applied to the traded
    # book as the LAST step — so a caller names the market once for annualization, the trade_mode
    # gate, AND enforcement, instead of also re-passing MarketStructure.from_market(market) as a
    # construct (the two could silently disagree). Permissive markets (US / crypto / FX:
    # allow_short, no price limit) make enforce a no-op, so only A-shares are affected. Declared
    # hedge legs (a futures short in a shortable venue) are exempt from the single-name no-short.
    effective_signal: SignalFn = signal_fn if reestimate != "none" else intended_signal
    if reestimate == "none" and market is not None and construct is None:
        _ms = MarketStructure.from_market(market)
        _hedges = tuple(hedge_cols)

        def effective_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
            w = intended_signal(b).copy()
            free = [c for c in w.columns if c not in _hedges]
            w[free] = _ms.enforce(w[free], b["close"][free])
            return w

    gated_effective_signals = grid_effective_signals or [effective_signal]
    gates: list[GateResult] = [data_quality_gate(close)]
    gates.extend(
        # qs-owbg: `holding` doubles as the caller's declared rebalance/holding cadence —
        # the gate sweeps a full holding-bar cycle of truncation boundaries so a
        # period-rebalanced, ffilled book can't hide a lookahead behind calendar-phase luck.
        truncation_invariance_gate(candidate_signal, bundle, holding=holding)
        for candidate_signal in gated_effective_signals
    )
    # capability awareness runs on the INTENDED (pre-enforce) book: shorting a no-short market
    # FAILs here even though `effective_signal` would trade it long-only — so an un-achievable
    # L/S headline surfaces instead of being silently enforced away.
    if market is not None:
        gated_intended_signals = grid_intended_signals or [intended_signal]
        gates.extend(
            trade_mode_gate(
                candidate_signal(bundle),
                MarketStructure.from_market(market),
                declared=declared_mode,
                hedge_cols=hedge_cols,
            )
            for candidate_signal in gated_intended_signals
        )

    if reestimate != "none":
        assert active_factory is not None and param_grid is not None
        mode: ReestimateMode = "once" if reestimate == "once" else "rolling"
        oos, oos_weights, oos_asset_rets, param_drift = reestimate_oos_returns(
            active_factory,
            bundle,
            grid=param_grid,
            n_folds=n_folds,
            embargo=embargo,
            fee=fee,
            mode=mode,
            periods_per_year=periods_per_year,
        )
    else:
        oos, oos_weights, oos_asset_rets = engine.oos_returns(
            effective_signal, bundle, n_folds=n_folds, embargo=embargo, cost_model=cost_model
        )
    metrics = compute_metrics((1 + oos).cumprod(), periods_per_year=periods_per_year)
    sharpe = metrics.sharpe
    trades = trades_from_weights(oos_weights, oos_asset_rets)
    trade_summary = trade_stats(trades)
    decay_detail = (
        sharpe_decay(oos, periods_per_year=periods_per_year) if param_drift is not None else None
    )
    if param_drift is not None:
        # Advisory: rolling/once paths surface OOS half-life decay next to DSR (scout AC).
        gates.append(decay_gate(oos, periods_per_year=periods_per_year, blocking=False))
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

    # Overlay + explicit naked benchmark → net-gain gate (ΔSharpe / recorded ΔMaxDD).
    # Otherwise keep the historical DSR-vs-zero path byte-identical (qs-oqi AC).
    use_overlay_bench = stack == "overlay" and benchmark is not None
    dsr: GateResult | None = None
    net_gain: GateResult | None = None
    if use_overlay_bench:
        assert benchmark is not None  # narrowed by use_overlay_bench
        if callable(benchmark):
            bench_oos, _, _ = engine.oos_returns(
                benchmark, bundle, n_folds=n_folds, embargo=embargo, cost_model=cost_model
            )
        else:
            bench_series: pd.Series = benchmark
            bench_oos = bench_series.reindex(oos.index)
        # qs-ctdi: overlay+benchmark used to skip multiple-testing accounting entirely (the
        # net-gain gate took no n_trials). Charge the SAME cumulative-DSR trials/dispersion the
        # alpha-stack path would have paid — computed above regardless of which branch runs.
        net_gain = overlay_net_gain_gate(
            oos,
            bench_oos,
            min_delta_sharpe=min_delta_sharpe,
            periods_per_year=periods_per_year,
            n_trials=effective_trials,
            trials_sr_std=realized_sr_std,
        )
        gates.append(net_gain)
    else:
        dsr = deflated_sharpe_gate(
            oos,
            effective_trials,
            periods_per_year=periods_per_year,
            trials_sr_std=realized_sr_std,
        )
        gates.append(dsr)
    gates.append(crowding_warn(family, root=ledger_root))

    # qs-qqk: the scoring window is NOT the panel window. `purged_embargo_split` tiles its test
    # folds over the back half by design, so a 2004→2026 panel is graded only from ~2015 and a
    # crisis-targeted study can run to completion without its target event ever being scored
    # (every stress row read `gfc_2008 = n/a`, indistinguishable from "not in the data"). The
    # gate is unconditional so `oos_start`/`oos_end` are always on the record; it only BLOCKS
    # when the caller declared what it is aiming at and the scorer never got there.
    coverage = scoring_coverage_gate(
        oos.index, target_events=target_events or (), data_index=close.index
    )
    gates.append(coverage)

    # qs-d847: automatic causal realized-beta report for cross-sectional long/short books
    # (v0.4 lesson — dollar-neutral != beta-neutral). The EW-market proxy is every name in
    # the traded universe (same convention as quant.experiment.market_neutral / the qs-jms
    # and qs-5cu diagnostics); realized_beta_gate itself scopes to LONG_SHORT multi-asset
    # books and only WARNs when the book declared market-neutral (declared_mode=LONG_SHORT
    # or a non-empty hedge_cols) and the beta exceeds beta_threshold. Never FAILs — pure
    # add-field + advisory, byte-identical verdicts for every existing caller.
    market_returns = close.pct_change(fill_method=None).mean(axis=1)
    beta_gate = realized_beta_gate(
        oos,
        market_returns,
        oos_weights,
        window=beta_window,
        threshold=beta_threshold,
        declared_mode=declared_mode,
        hedge_cols=hedge_cols,
    )
    gates.append(beta_gate)

    # qs-kuuy.6: MANDATORY standardized benchmark-relative Tearsheet for every gated strategy.
    # Reuses the SAME equal-weighted market proxy realized_beta_gate uses above (``market_returns``
    # = the mean per-bar return of the traded universe) as the benchmark — so alpha/beta separation
    # is always on record. For a single-asset timing book that mean is the asset's own buy-hold
    # return (the graceful fallback). The report is a passenger: any failure (e.g. <2 aligned
    # observations) skips the tearsheet without crashing the ride, mirroring the risk step.
    # ``report_gate`` is WARN-only (Severity.WARN/OK) so it can never flip a PASS/REJECT verdict —
    # only Severity.FAIL blocks (see ``blocked`` below).
    # qs-mrf2: the financing half of the report. ``net_exposure`` is MEASURED from the realized
    # OOS weights (the mean signed sum — quant.portfolio.allocation.net_exposure), never declared
    # by the caller, and travels with the Sharpe it qualifies. The harness charges no financing
    # rate (0.0, unchanged) — charging one here would re-base the very Sharpe the DSR gate is
    # computed on and silently move every verdict in the ledger. What changes is that the omission
    # is now stated: ``financing_disclosure`` WARNs when a book with material net exposure reports
    # ratios as if it were self-financing (the C7 FP-BAB trap: +4.88%/yr on +0.635 net long).
    tearsheet_summary: dict[str, Any] | None = None
    try:
        _net_exposure = float(net_exposure(oos_weights).mean())
        _ts = strategy_tearsheet(
            oos,
            benchmark=market_returns,
            family=family,
            n_trials=effective_trials,
            periods_per_year=periods_per_year,
            net_exposure=_net_exposure,
        )
        tearsheet_summary = _ts.summary()
        gates.append(report_gate(_ts))
        gates.append(financing_gate(_ts))
    except Exception:  # pragma: no cover - defensive: the report is a passenger, not the ride
        tearsheet_summary = None

    blocked = any(g.severity is Severity.FAIL for g in gates)
    verdict = "REJECT" if blocked else "PASS"

    # Opt-in F1 fit + F3 attribution on the realized OOS book (risk_report=True). A compact
    # summary rides in detail["risk"] and two schema-tolerant ledger columns; any reason it
    # can't run honestly (no market named, cross-section narrower than the market's
    # min_names, ...) degrades to {"skipped": <reason>} — never a crash, never a degenerate fit.
    risk_detail: dict[str, Any] | None = None
    risk_ledger: dict[str, Any] = {}
    if risk_report:
        risk_detail = _risk_report_detail(market, bundle, oos_weights, periods_per_year)
        if "factor_share" in risk_detail:
            risk_ledger = {
                "risk_factor_share": float(risk_detail["factor_share"]),
                "risk_top_factor": str(risk_detail["top_factor"]),
            }

    ledger_row: dict[str, Any] = {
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
        # scope 标记(qs-dgj 修复):family-union 行的 effective 在写入时已吞并整个
        # 别名并集历史,读侧可安全取 max;local(use_ledger_trials=False)只含本次
        # 预算,绝不能被当成全量计费读取。
        "n_trials_effective_scope": "family-union" if use_ledger_trials else "local",
        "dsr_prob": float(dsr.detail.get("prob", float("nan")))
        if dsr is not None
        else (
            float(net_gain.detail.get("prob", float("nan")))
            if net_gain is not None
            else float("nan")
        ),
        "realized_beta": float(beta_gate.detail.get("realized_beta", float("nan"))),
        "realized_beta_eligible": bool(beta_gate.detail.get("eligible", False)),
        # qs-qqk: the REALIZED scoring interval, queryable. Reading a ledger row's panel span
        # as its scoring span is how a 2004→2026 study got reported as covering 2008 GFC.
        "oos_start": coverage.detail["oos_start"],
        "oos_end": coverage.detail["oos_end"],
        "oos_n_bars": coverage.detail["oos_n_bars"],
        **(
            {
                "delta_sharpe": float(net_gain.detail.get("delta_sharpe", float("nan"))),
                "benchmark_sharpe": float(net_gain.detail.get("benchmark_sharpe", float("nan"))),
                "delta_max_dd": float(net_gain.detail.get("delta_max_dd", float("nan"))),
            }
            if net_gain is not None
            else {}
        ),
        **{f"gate_{g.name}": g.severity.value for g in gates},
        **risk_ledger,
        # freqtrade-comparison A7: trade_summary was already computed (line above) and
        # exposed via detail["trades"], but never reached cross-run memory — so the
        # ledger couldn't be filtered/sorted by win rate or profit factor. Schema-tolerant
        # (union_by_name in ledger.load_ledger), so pre-existing rows just read NULL here.
        **{f"trade_{k}": v for k, v in trade_summary.items()},
        # qs-kuuy: the standardized benchmark-relative report must be QUERYABLE, not just live
        # in res.detail — a report you cannot sort/compare across runs is not a standard. Flat
        # ts_* columns (beta / alpha_ann / information_ratio / alpha_sharpe / var_95 / cvar_95 /
        # beta_dominated ...) so the scoreboard can rank on ALPHA instead of an absolute Sharpe
        # that may be mostly market beta. Schema-tolerant (union_by_name), so old rows read NULL.
        **(
            {f"ts_{k}": v for k, v in tearsheet_summary.items() if not isinstance(v, str)}
            if tearsheet_summary is not None
            else {}
        ),
    }
    ledger.record(ledger_row, root=ledger_root)
    # ADR-0004 sidecar: fire the tracking projection once, AFTER the ledger SoT write.
    # Default backend is null (no-op); any sink failure is swallowed and logged.
    emit_tracking(ledger_row)
    # Optional outbound alert (default None = CI quiet). Distinct from decay/daily notify.
    emit_notify(
        notify,
        experiment_verdict(exp_id=exp_id, family=family, verdict=verdict, sharpe=float(sharpe)),
    )
    return ExperimentResult(
        exp_id,
        verdict,
        float(sharpe),
        gates,
        {
            **({"risk": risk_detail} if risk_detail is not None else {}),
            # qs-kuuy.6: the standardized benchmark-relative report (ts.summary()); absent only
            # when the benchmark could not be built for this book shape (degraded, never crashed).
            **({"tearsheet": tearsheet_summary} if tearsheet_summary is not None else {}),
            # qs-qqk: the scoring window (and, if declared, whether the target event landed in
            # it) next to the returns, so a report built off `detail` cannot fall back on the
            # panel's span.
            "oos_coverage": coverage.detail,
            # legacy keys (backward-compat — existing tests / e2e read these directly)
            "max_dd": metrics.max_drawdown,
            "trades": trade_summary,
            # the full already-computed metric set + the family tag, previously thrown away
            "family": family,
            "metrics": metrics.summary(),
            # the concatenated OOS portfolio return series — lets regime/benchmark analysis
            # run on the experiment's actual gated returns (quant.backtest.regime/benchmark)
            "oos_returns": oos,
            **(
                {
                    "param_drift": param_drift,
                    "sharpe_decay": decay_detail,
                    "reestimate": reestimate,
                }
                if param_drift is not None
                else {}
            ),
        },
    )
