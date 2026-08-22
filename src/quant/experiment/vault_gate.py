"""Vault -> gates: run a mined factor through the honest funnel.

The qlib lab persists candidate factors into ``quant.vault``; this module is the
re-entry point. ``panel_signal`` turns a precomputed wide factor panel into the
``SignalFn`` contract ``run_experiment`` expects (monthly-rebalanced quantile book,
long-short dollar-neutral or long-only, aligned and membership-masked to the bundle
close). ``gate_vault_factor`` then runs the standard gates — with ``n_trials`` taken
from the mining run's recorded candidate count, so the Deflated Sharpe pays for the
whole search, not just the survivor — records the ledger row, and writes the
strategy-level equity back into the vault (factor -> strategy provenance both ways).

Precomputed panels are truncation-invariant by construction (weights at *t* depend
only on the stored values at *t*), so the truncation gate guards alignment bugs here,
not recomputation leaks — causality of the values themselves is the lab's contract
(qlib expressions are causal; model predictions are scored OOS).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant import vault
from quant.alpha.cross_section import _month_start
from quant.backtest.engine import SignalFn
from quant.experiment.harness import ExperimentResult, run_experiment


def panel_signal(
    factor: pd.DataFrame,
    *,
    frac: float = 0.2,
    long_short: bool = True,
    ascending: bool = False,
) -> SignalFn:
    """A monthly-rebalanced quantile book from a precomputed factor panel.

    ``long_short=True``: +0.5 gross long the top ``frac``, -0.5 short the bottom
    (dollar-neutral, gross 1). ``long_short=False``: long-only top quantile
    (``ascending=True`` longs the LOWEST score instead, e.g. low vol).
    """

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        score = factor
        # qlib-mined factors carry tz-naive dates while research panels are tz-aware
        # UTC (and vice versa); same instants in a different representation must
        # align — a silent all-NaN reindex zeroes the whole book.
        if isinstance(score.index, pd.DatetimeIndex) and isinstance(close.index, pd.DatetimeIndex):
            if score.index.tz is None and close.index.tz is not None:
                score = score.tz_localize(close.index.tz)
            elif score.index.tz is not None and close.index.tz is None:
                score = score.tz_localize(None)
        score = score.reindex(index=close.index, columns=close.columns)
        score = score.where(close.notna())
        idx = close.index
        w = pd.DataFrame(np.nan, index=idx, columns=close.columns)
        assert isinstance(idx, pd.DatetimeIndex)
        for i in np.flatnonzero(_month_start(idx)):
            s = score.iloc[i].dropna()
            if len(s) < 3:
                continue
            k = max(1, int(len(s) * frac))
            row = pd.Series(0.0, index=close.columns)
            top = (s.nsmallest(k) if ascending else s.nlargest(k)).index
            if long_short:
                bot = (s.nlargest(k) if ascending else s.nsmallest(k)).index
                row[top] = 0.5 / k
                row[bot] = -0.5 / k
            else:
                row[top] = 1.0 / k
            w.iloc[i] = row
        return w.ffill().fillna(0.0)

    return signal


def gate_vault_factor(
    factor_id: str,
    bundle: dict[str, pd.DataFrame],
    *,
    ledger_root: Path,
    vault_root: Path | None = None,
    lookback: int,
    holding: int,
    frac: float = 0.2,
    long_short: bool = True,
    ascending: bool = False,
    n_trials: int | None = None,
    family: str | None = None,
    persist_strategy: bool = True,
    strategy_id: str | None = None,
    **experiment_kwargs: Any,
) -> ExperimentResult:
    """Load a vault factor, gate it via ``run_experiment``, persist the strategy level.

    ``n_trials`` defaults to the ``n_candidates`` the mining run recorded in the
    factor's meta (the honest multiple-testing count for the Deflated Sharpe);
    falls back to 1 only when no provenance exists. ``family`` defaults to
    ``vault_<meta.family>`` (catalog join convention); pass an explicit name
    (e.g. ``crossmodal_jungle``) when the research direction already has a
    canonical ledger family. Extra keyword arguments (``market=``, ``fee_bps=``,
    ``engine=`` ...) pass straight to ``run_experiment``.
    """
    panel = vault.load_factor_panel(factor_id, root=vault_root)
    _, meta = vault.load_factor(factor_id, root=vault_root)
    if n_trials is None:
        n_trials = int(meta.extra.get("n_candidates", 1))
    if family is None:
        family = f"vault_{meta.family or meta.name}"

    result = run_experiment(
        panel_signal(panel, frac=frac, long_short=long_short, ascending=ascending),
        bundle,
        family=family,
        lookback=lookback,
        holding=holding,
        n_trials=n_trials,
        ledger_root=ledger_root,
        # qs-h5vb: the ledger row names the factor it gated, the same id StrategyMeta below
        # has always carried — so catalog.join_ledger_status can find this run by it.
        factor_ids=[factor_id],
        **experiment_kwargs,
    )
    result.detail["n_trials"] = n_trials
    result.detail["factor_id"] = factor_id

    if persist_strategy:
        equity = result.detail.get("equity")
        if equity is None:
            oos: pd.Series = result.detail["oos_returns"]
            equity = (1 + oos).cumprod()
        vault.save_strategy(
            equity,
            vault.StrategyMeta(
                strategy_id=strategy_id or f"{factor_id}__gated",
                name=f"{meta.name} quantile book",
                factor_ids=[factor_id],
                exp_id=result.exp_id,
                market=str(experiment_kwargs.get("market") or ""),
                metrics={"sharpe": result.sharpe},
                extra={"verdict": result.verdict},
            ),
            root=vault_root,
            overwrite=True,
        )
    return result
