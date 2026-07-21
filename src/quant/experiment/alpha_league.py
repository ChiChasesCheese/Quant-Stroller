"""Alpha League — internal vault signal sharing + low-corr combination entry (G2.5).

Citadel Alpha League / WorldQuant weak-signal philosophy for propshop capital:

1. **signal catalog** — browse vault *meta* (factors + strategies) without loading
   parquet payloads.
2. **correlation matrix** — pairwise corr of strategy return streams (equity → pct
   change), the make-or-break check before stacking sleeves.
3. **one-click feed** — selected low-corr survivors drop into
   :func:`quant.model.ensemble.ensemble_signals` (factor panels → weight book) or
   :func:`quant.experiment.book.gate_book` (strategy returns → pod book).

Does not invent a parallel vault API — reads ``list_factors`` / ``list_strategies`` /
``load_*`` only. Jungle-mined factors already land in vault via
:func:`quant.alpha.jungle.persist.save_zoo`; this module is the combination entry
downstream of that seam.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from quant import vault
from quant.experiment.book import BookResult, gate_book
from quant.experiment.vault_gate import panel_signal
from quant.model.ensemble import ensemble_signals, signal_returns
from quant.portfolio.allocation import PodRiskLimits
from quant.portfolio.sleeves import correlation_matrix as _corr_matrix

_CATALOG_COLS = [
    "signal_id",
    "kind",
    "family",
    "name",
    "source",
    "universe",
    "recipe",
    "metrics",
    "extra",
]


def signal_catalog(
    *,
    root: Path | None = None,
    kinds: Sequence[str] = ("factor", "strategy"),
) -> pd.DataFrame:
    """Internal signal directory from vault meta (browse without payload I/O).

    One row per factor/strategy artifact. Empty vault → empty frame with stable
    columns (never raises).
    """
    rows: list[dict[str, Any]] = []
    kind_set = set(kinds)
    if "factor" in kind_set:
        factors = vault.list_factors(root=root)
        for _, m in factors.iterrows():
            rows.append(
                {
                    "signal_id": str(m["factor_id"]),
                    "kind": "factor",
                    "family": str(m.get("family") or ""),
                    "name": str(m.get("name") or m["factor_id"]),
                    "source": str(m.get("source") or ""),
                    "universe": str(m.get("universe") or ""),
                    "recipe": str(m.get("recipe") or ""),
                    "metrics": m.get("metrics") if isinstance(m.get("metrics"), dict) else {},
                    "extra": m.get("extra") if isinstance(m.get("extra"), dict) else {},
                }
            )
    if "strategy" in kind_set:
        strategies = vault.list_strategies(root=root)
        for _, m in strategies.iterrows():
            rows.append(
                {
                    "signal_id": str(m["strategy_id"]),
                    "kind": "strategy",
                    "family": "",
                    "name": str(m.get("name") or m["strategy_id"]),
                    "source": "vault.strategy",
                    "universe": str(m.get("market") or ""),
                    "recipe": "",
                    "metrics": m.get("metrics") if isinstance(m.get("metrics"), dict) else {},
                    "extra": m.get("extra") if isinstance(m.get("extra"), dict) else {},
                }
            )
    if not rows:
        return pd.DataFrame(columns=_CATALOG_COLS)
    return (
        pd.DataFrame(rows, columns=_CATALOG_COLS)
        .sort_values(["kind", "signal_id"])
        .reset_index(drop=True)
    )


def load_strategy_returns(
    strategy_ids: Sequence[str] | None = None,
    *,
    root: Path | None = None,
) -> dict[str, pd.Series]:
    """Equity curves → daily returns for the named strategies (or all in vault)."""
    catalog = vault.list_strategies(root=root)
    if catalog.empty:
        return {}
    ids = list(strategy_ids) if strategy_ids is not None else list(catalog["strategy_id"])
    out: dict[str, pd.Series] = {}
    for sid in ids:
        equity, _ = vault.load_strategy(sid, root=root)
        rets = equity.pct_change().fillna(0.0)
        rets.name = sid
        out[sid] = rets
    return out


def strategy_corr_matrix(
    strategy_ids: Sequence[str] | None = None,
    *,
    root: Path | None = None,
) -> pd.DataFrame:
    """Pairwise correlation of vault strategy return streams."""
    returns = load_strategy_returns(strategy_ids, root=root)
    if not returns:
        return pd.DataFrame()
    return _corr_matrix(returns)


def select_low_corr(
    corr: pd.DataFrame,
    *,
    max_corr: float = 0.4,
    prefer: Sequence[str] | None = None,
) -> list[str]:
    """Greedy keep-set: drop a signal whose |corr| to any kept peer exceeds ``max_corr``.

    Walks columns in ``prefer`` order (then remaining alphabetical). First survivor
    of a redundant cluster wins — the twin of an already-kept signal is dropped.
    """
    if corr.empty:
        return []
    names = list(corr.columns)
    order: list[str] = []
    if prefer is not None:
        order.extend(n for n in prefer if n in names)
    order.extend(sorted(n for n in names if n not in order))
    kept: list[str] = []
    for name in order:
        if all(abs(float(corr.loc[name, k])) <= max_corr for k in kept):
            kept.append(name)
    return kept


def factor_weight_panels(
    factor_ids: Sequence[str],
    *,
    root: Path | None = None,
    frac: float = 0.2,
    long_short: bool = True,
    ascending: bool = False,
) -> dict[str, pd.DataFrame]:
    """Materialize vault factors as quantile weight panels (same contract as vault_gate).

    Uses a synthetic close = 1 where the factor is observed so :func:`panel_signal`
    can membership-mask without a research bundle — values themselves are the lab's
    causality contract.
    """
    panels: dict[str, pd.DataFrame] = {}
    for fid in factor_ids:
        factor = vault.load_factor_panel(fid, root=root)
        close = pd.DataFrame(1.0, index=factor.index, columns=factor.columns).where(factor.notna())
        # Align tz like vault_gate: panel_signal reindexes to close.
        sig_fn = panel_signal(factor, frac=frac, long_short=long_short, ascending=ascending)
        panels[fid] = sig_fn({"close": close})
    return panels


def feed_gate_book(
    strategy_ids: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    max_corr: float = 0.4,
    n_trials: int = 1,
    window: int = 252,
    limits: PodRiskLimits | None = None,
    family: str = "alpha_league",
    ledger_root: Path | None = None,
    **gate_kwargs: Any,
) -> BookResult:
    """One-click: vault strategies → low-corr filter → :func:`gate_book`.

    When ``strategy_ids`` is omitted, all vault strategies are candidates; the
    correlation filter (``max_corr``) drops redundant twins before allocate/DSR.
    """
    returns = load_strategy_returns(strategy_ids, root=root)
    if not returns:
        raise ValueError("no vault strategies to feed into gate_book")
    if strategy_ids is None:
        corr = _corr_matrix(returns)
        kept = select_low_corr(corr, max_corr=max_corr)
        returns = {k: returns[k] for k in kept}
    if len(returns) < 1:
        raise ValueError("low-corr filter removed every strategy")
    return gate_book(
        returns,
        n_trials=n_trials,
        window=window,
        limits=limits if limits is not None else PodRiskLimits(),
        family=family,
        ledger_root=ledger_root,
        **gate_kwargs,
    )


def feed_ensemble(
    returns: pd.DataFrame,
    factor_ids: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    max_corr: float = 0.4,
    frac: float = 0.2,
    long_short: bool = True,
    ascending: bool = False,
    method: str = "min_variance",
    shrinkage: bool = True,
    window: int | None = 252,
    min_periods: int = 60,
) -> pd.DataFrame:
    """One-click: vault factors → quantile weights → low-corr filter → ensemble book.

    ``returns`` is the asset return panel used both to score signal streams and as
    the column universe for the blended book. When ``factor_ids`` is given the
    corr filter is skipped (caller owns the selection); otherwise all vault
    factors are candidates and pairwise signal-return |corr| > ``max_corr`` drops
    redundant twins.
    """
    catalog = vault.list_factors(root=root)
    if catalog.empty and not factor_ids:
        raise ValueError("no vault factors to feed into ensemble")
    ids = list(factor_ids) if factor_ids is not None else list(catalog["factor_id"])
    signals = factor_weight_panels(
        ids, root=root, frac=frac, long_short=long_short, ascending=ascending
    )
    if factor_ids is None and len(signals) > 1:
        sr = signal_returns(signals, returns)
        corr = sr.corr()
        kept = select_low_corr(corr, max_corr=max_corr)
        signals = {k: signals[k] for k in kept}
    if not signals:
        raise ValueError("low-corr filter removed every factor")
    return ensemble_signals(
        signals,
        returns,
        method=method,
        shrinkage=shrinkage,
        window=window,
        min_periods=min_periods,
    )


def factor_corr_matrix(
    factor_ids: Sequence[str] | None = None,
    returns: pd.DataFrame | None = None,
    *,
    root: Path | None = None,
    frac: float = 0.2,
    long_short: bool = True,
    ascending: bool = False,
) -> pd.DataFrame:
    """Correlation of factor *signal return streams* (needs asset ``returns``).

    Distinct from :func:`strategy_corr_matrix` (equity pods). Used by callers that
    want the matrix before deciding what to pass to :func:`feed_ensemble`.
    """
    if returns is None:
        raise ValueError("factor_corr_matrix requires asset returns")
    catalog = vault.list_factors(root=root)
    ids = list(factor_ids) if factor_ids is not None else list(catalog["factor_id"])
    if not ids:
        return pd.DataFrame()
    signals = factor_weight_panels(
        ids, root=root, frac=frac, long_short=long_short, ascending=ascending
    )
    return signal_returns(signals, returns).corr()


__all__ = [
    "factor_corr_matrix",
    "factor_weight_panels",
    "feed_ensemble",
    "feed_gate_book",
    "load_strategy_returns",
    "select_low_corr",
    "signal_catalog",
    "strategy_corr_matrix",
]
