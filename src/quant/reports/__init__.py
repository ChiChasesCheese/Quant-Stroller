"""UI-agnostic reporting module — pure functions, testable without a browser.

The CLI and the web backend (``quant.web``) are THIN rendering shells; every number/series
they show is produced here so the logic is unit-tested (``tests/reports/test_reports_views.py``)
and reusable from notebooks. (The legacy Streamlit dashboard that used to share this layer was
retired in qs-6yyk.6 — ``quant.web`` is the only console now.) Two labs:

* :func:`factor_lab` — the F1/F3/F4/F5 story on one panel: risk model -> factor-neutralized
  momentum book -> PnL attribution (factor vs specific) -> deployability -> transient factor.
* :func:`ensemble_lab` — F2 + the constrained optimizer: raw signals -> causal min-variance
  blend -> equity curves -> a factor/dollar-neutral target book for the latest date.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.capacity import decay_gate, deployability_metrics
from quant.model.ensemble import blend_weights, ensemble_signals, signal_returns
from quant.risk import (
    FactorModel,
    attribute_pnl,
    factor_neutralize,
    optimize_portfolio,
    propose_transient_factor,
    style_exposures,
)

_MOM_SKIP = 21  # the "1" in 12-1 momentum: skip the reversal month


def momentum_ls_book(
    close: pd.DataFrame, *, lookback: int = 252, frac: float = 0.2
) -> pd.DataFrame:
    """Dollar-neutral 12-1 momentum: long top / short bottom ``frac``, gross-normalized."""
    skip = min(_MOM_SKIP, max(int(lookback) - 1, 1))
    mom = close.shift(skip) / close.shift(int(lookback)) - 1.0
    k = (mom.notna().sum(axis=1) * frac).round().clip(lower=1)
    hi = mom.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    lo = mom.rank(axis=1, ascending=True).le(k, axis=0).astype(float)
    book = (hi - lo) / 2.0
    return book.div(book.abs().sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def reversal_ls_book(close: pd.DataFrame, *, window: int = 21, frac: float = 0.2) -> pd.DataFrame:
    """Dollar-neutral 1-month reversal: long losers / short winners."""
    rev = -(close / close.shift(window) - 1.0)
    k = (rev.notna().sum(axis=1) * frac).round().clip(lower=1)
    hi = rev.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    lo = rev.rank(axis=1, ascending=True).le(k, axis=0).astype(float)
    book = (hi - lo) / 2.0
    return book.div(book.abs().sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def factor_lab(
    close: pd.DataFrame,
    *,
    volume: pd.DataFrame | None = None,
    fit: str = "ols",
    lookback: int = 252,
    exposures: pd.DataFrame | None = None,
) -> dict[str, object]:
    """The F1/F3/F4/F5 story on one close panel, packaged for rendering.

    Returns ``factor_names``, ``factor_cov`` (for a heatmap) + ``factor_corr`` (the same
    matrix normalized to a correlation, diagonal == 1 — the more readable heatmap default),
    ``attribution_cum`` (cumulative total/factor/specific PnL series, neutralized book) +
    ``attribution_cum_raw`` (same decomposition on the raw, non-neutralized book — a
    "neutralization off" teaching toggle), ``summary`` (incl. ``factor_share``), ``by_factor``
    + ``by_factor_raw`` (cumulative per-factor PnL, neutral vs. raw), ``deployability`` +
    ``decay_gate``, and ``transient``.
    """
    returns = close.pct_change(fill_method=None)
    # qs-zadr: `exposures` is injectable; the default is still the style-only yardstick. The
    # parameter exists so the CLI can delegate here **without downgrading**: it builds
    # `market_exposures("us.stock", ...)`, which carries real market cap and sector (the #202
    # capability) and is richer than style-only. The review said the CLI "re-implemented the
    # same risk model" -- not accurate: it re-implemented a **richer** model, so making it call
    # the style-only factor_lab would be a regression.
    if exposures is None:
        exposures = style_exposures(close, volume=volume)
    fm = FactorModel.fit(returns, exposures, method=fit)

    book = momentum_ls_book(close, lookback=lookback)
    neutral = factor_neutralize(exposures)(book, {"close": close})

    attr = attribute_pnl(neutral, returns, fm)
    attribution_cum = pd.DataFrame(
        {
            "total": attr.total.cumsum(),
            "factor": attr.factor.cumsum(),
            "specific": attr.specific.cumsum(),
        }
    )

    # raw (non-neutralized) attribution: same F3 decomposition on the un-neutralized momentum
    # book, so a "neutralization off" toggle can show the factor line actually move (teaching
    # aid for research/backlog/risk.md's P2 dashboard ticket).
    attr_raw = attribute_pnl(book, returns, fm)
    attribution_cum_raw = pd.DataFrame(
        {
            "total": attr_raw.total.cumsum(),
            "factor": attr_raw.factor.cumsum(),
            "specific": attr_raw.specific.cumsum(),
        }
    )

    # correlation matrix derived from the factor covariance, for a more readable heatmap
    # default (diagonal == 1 vs. raw variances sitting on the diagonal).
    std = np.sqrt(np.diag(fm.factor_cov.to_numpy()))
    with np.errstate(divide="ignore", invalid="ignore"):
        corr = fm.factor_cov.to_numpy() / np.outer(std, std)
    factor_corr = pd.DataFrame(corr, index=fm.factor_cov.index, columns=fm.factor_cov.columns)

    bundle: dict[str, pd.DataFrame] = {"close": close}
    if volume is not None:
        bundle["volume"] = volume
    dep = deployability_metrics(neutral, bundle)
    book_ret = signal_returns({"b": neutral}, returns)["b"]

    tf = propose_transient_factor(returns, fm, name="regime")
    transient = (
        None
        if tf is None
        else {"name": tf.name, "oos_explained": tf.oos_explained, "baseline": tf.baseline}
    )

    return {
        "factor_names": fm.factor_names,
        "factor_cov": fm.factor_cov,
        "factor_corr": factor_corr,
        "attribution_cum": attribution_cum,
        "attribution_cum_raw": attribution_cum_raw,
        "by_factor": attr.by_factor.cumsum(),
        "by_factor_raw": attr_raw.by_factor.cumsum(),
        "summary": attr.summary(),
        "deployability": dep,
        "decay_gate": decay_gate(book_ret).severity.value,
        "transient": transient,
        "neutral_book": neutral,
        "n_names": close.shape[1],
        "start": close.index[0],
        "end": close.index[-1],
    }


def ensemble_lab(
    close: pd.DataFrame,
    *,
    volume: pd.DataFrame | None = None,
    lookback: int = 252,
    window: int = 252,
    max_position: float = 0.05,
) -> dict[str, object]:
    """F2 + optimizer: blend raw signals into one book, then a neutral target for "today".

    Returns ``equity`` (cumulative-return curves per signal + combo), ``blend_weights`` (the
    causal cross-signal weights), ``book`` (the blended weight panel), and ``target_weights``
    (the optimizer's factor/dollar-neutral book for the latest date, capped per name).
    """
    returns = close.pct_change(fill_method=None)
    signals = {
        "mom_12_1": momentum_ls_book(close, lookback=lookback),
        "reversal_1m": reversal_ls_book(close),
    }
    min_periods = max(20, window // 4)
    book = ensemble_signals(
        signals, returns, method="min_variance", window=window, min_periods=min_periods
    )
    cw = blend_weights(
        signals, returns, method="min_variance", window=window, min_periods=min_periods
    )

    sr = signal_returns({**signals, "combo": book}, returns)
    equity = (1.0 + sr.fillna(0.0)).cumprod()

    fm = FactorModel.fit(returns, style_exposures(close, volume=volume))
    skip = min(_MOM_SKIP, max(int(lookback) - 1, 1))
    alpha = (close.shift(skip) / close.shift(int(lookback)) - 1.0).iloc[-1]
    target = optimize_portfolio(alpha, fm, gross=1.0, max_position=max_position, iters=200)

    return {
        "equity": equity,
        "blend_weights": cw,
        "book": book,
        "target_weights": target,
        "max_position": max_position,
    }


def sma_backtest(
    bars: pd.DataFrame, *, fast: int = 20, slow: int = 50, periods_per_year: int = 252
) -> dict[str, object]:
    """Vectorized long/flat SMA-crossover backtest — the market tab's cloud fallback.

    Research-grade approximation only: next-bar close-to-close fills, no
    commissions/slippage/partial fills — the execution-realistic verdict stays with
    ``NautilusEngine`` (``[nautilus]`` extra), which cloud hosts don't install. Causal:
    the position earning bar ``t``'s return is decided at ``t-1`` (``pos.shift(1)``).

    Returns ``equity`` (cumprod, starts at 1), ``position`` (0/1 per bar),
    ``strategy_returns`` and a metrics ``summary`` (sharpe / max_drawdown / ...).
    """
    from quant.backtest.metrics import compute_metrics

    close = bars.set_index("ts")["close"].astype(float)
    pos = (close.rolling(int(fast)).mean() > close.rolling(int(slow)).mean()).astype(float)
    strat = (pos.shift(1) * close.pct_change(fill_method=None)).fillna(0.0)
    equity = (1.0 + strat).cumprod()
    metrics = compute_metrics(equity, periods_per_year=periods_per_year)
    return {
        "equity": equity,
        "position": pos,
        "strategy_returns": strat,
        "summary": metrics.summary(),
    }


def vault_factor_table(root: Path) -> pd.DataFrame:
    """Mined-factor overview for the vault section: one row per factor with the
    headline IC metrics flattened out of ``meta.metrics``. Empty frame when the
    vault root doesn't exist (cloud host without the committed showcase)."""
    from quant.vault import list_factors

    df = list_factors(root=root)
    if df.empty:
        return pd.DataFrame(
            columns=["factor_id", "recipe", "universe", "rank_ic", "rank_icir", "n_days"]
        )
    metrics = pd.json_normalize(df["metrics"])
    out = pd.concat([df[["factor_id", "recipe", "universe"]], metrics], axis=1)
    cols = [
        c for c in ("factor_id", "recipe", "universe", "rank_ic", "rank_icir", "n_days") if c in out
    ]
    return out[cols].sort_values("rank_ic", ascending=False, key=abs).reset_index(drop=True)


def vault_strategy_table(root: Path) -> pd.DataFrame:
    """Gated-book overview: sharpe + funnel verdict per strategy artifact."""
    from quant.vault import list_strategies

    df = list_strategies(root=root)
    if df.empty:
        return pd.DataFrame(columns=["strategy_id", "factor_ids", "sharpe", "verdict", "exp_id"])
    out = df[["strategy_id", "factor_ids", "exp_id"]].copy()
    out["sharpe"] = [m.get("sharpe", float("nan")) for m in df["metrics"]]
    out["verdict"] = [e.get("verdict", "") for e in df["extra"]]
    return (
        out[["strategy_id", "factor_ids", "sharpe", "verdict", "exp_id"]]
        .sort_values("sharpe", ascending=False)
        .reset_index(drop=True)
    )


def vault_equity_curves(root: Path) -> pd.DataFrame:
    """All strategy equity curves as one (dates x strategy_id) frame for charting."""
    from quant.vault import list_strategies, load_strategy

    df = list_strategies(root=root)
    curves = {sid: load_strategy(sid, root=root)[0] for sid in df.get("strategy_id", pd.Series([]))}
    return pd.DataFrame(curves)


def data_health_table(
    root: str | Path | None = None, symbols: list[str] | None = None, timeframe: str = "1d"
) -> pd.DataFrame:
    """Store-wide data-health table for a future dashboard tab (pure, offline).

    One row per symbol in the committed CsvBarStore baseline: verdict (ok/warn/fail),
    bar count, span and the first failing check — ``health_report(...).to_frame()``
    behind the same tested pure layer as the other views. No network.
    """
    from quant.data.health import health_report
    from quant.data.storage.csv_store import CsvBarStore

    return health_report(CsvBarStore(root=root), symbols=symbols, timeframe=timeframe).to_frame()
