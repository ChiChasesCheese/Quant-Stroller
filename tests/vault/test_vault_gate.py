"""quant.experiment.vault_gate — mined vault factors re-enter the gated funnel.

Contract under test:
- panel_signal turns a wide factor panel into a causal SignalFn: monthly-rebalanced
  long-short (dollar-neutral) or long-only weights, aligned/masked to the bundle close.
- gate_vault_factor loads a factor from the vault, runs run_experiment with n_trials
  taken from the mining run's n_candidates provenance, writes the ledger row, and
  (optionally) persists the strategy-level equity back into the vault with the verdict.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant import vault
from quant.experiment.vault_gate import gate_vault_factor, panel_signal


def _close(n: int = 400, k: int = 6, seed: int = 3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2022-01-03", periods=n)
    cols = [f"S{i}" for i in range(k)]
    rets = rng.normal(0.0003, 0.012, (n, k))
    return pd.DataFrame(100 * np.exp(np.cumsum(rets, axis=0)), index=idx, columns=cols)


def _save_mom_factor(close: pd.DataFrame, root: Path, n_candidates: int = 7) -> str:
    panel = close.pct_change(20, fill_method=None)
    long = (
        panel.rename_axis(index="datetime", columns="instrument")
        .stack()
        .rename("value")
        .reset_index()
    )
    vault.save_factor(
        long,
        vault.FactorMeta(
            factor_id="t_mom20",
            name="mom20",
            source="qlib",
            metrics={"rank_ic": 0.03},
            extra={"n_candidates": n_candidates},
        ),
        root=root,
    )
    return "t_mom20"


def test_panel_signal_aligns_naive_factor_to_aware_close() -> None:
    """qlib-mined vault factors carry tz-naive dates; CN/US research panels are
    tz-aware UTC. The same instants in a different tz REPRESENTATION must still
    align — a silent all-NaN reindex here zeroed the whole P3 book (sharpe=+0.000
    for every factor, 2026-07-06 fornax run) before this was pinned."""
    close = _close()
    factor = close.pct_change(20, fill_method=None)  # naive index (qlib convention)
    aware_close = close.copy()
    aware_close.index = close.index.tz_localize("UTC")
    weights = panel_signal(factor, frac=0.34, long_short=True)({"close": aware_close})
    assert float(weights.abs().sum().sum()) > 0, "naive/aware mismatch zeroed the book"


def test_panel_signal_long_short_is_dollar_neutral() -> None:
    close = _close()
    factor = close.pct_change(20, fill_method=None)
    sig = panel_signal(factor, frac=0.34, long_short=True)
    w = sig({"close": close})
    assert w.shape == close.shape
    late = w.iloc[50:]  # after first rebalance
    assert (late.sum(axis=1).abs() < 1e-9).all()  # dollar-neutral
    assert (late.abs().sum(axis=1) - 1.0).abs().max() < 1e-9  # gross = 1


def test_panel_signal_long_only() -> None:
    close = _close()
    factor = close.pct_change(20, fill_method=None)
    w = panel_signal(factor, frac=0.34, long_short=False)({"close": close})
    late = w.iloc[50:]
    assert (late.min(axis=1) >= 0).all()
    assert (late.sum(axis=1) - 1.0).abs().max() < 1e-9


def test_panel_signal_masks_unavailable_names() -> None:
    close = _close()
    close.iloc[:, 0] = np.nan  # S0 never tradeable
    factor = close.pct_change(20, fill_method=None)
    w = panel_signal(factor, long_short=True)({"close": close})
    assert (w["S0"].fillna(0.0) == 0.0).all()


def test_gate_vault_factor_end_to_end(tmp_path: Path) -> None:
    close = _close()
    fid = _save_mom_factor(close, tmp_path / "vault", n_candidates=7)
    res = gate_vault_factor(
        fid,
        {"close": close},
        vault_root=tmp_path / "vault",
        ledger_root=tmp_path / "ledger",
        lookback=20,
        holding=21,
    )
    assert res.verdict in {"PASS", "REJECT"}
    assert res.detail["n_trials"] == 7  # provenance-driven multiple-testing count
    from quant.experiment.ledger import load_ledger

    led = load_ledger(tmp_path / "ledger")
    assert len(led) == 1
    assert led.iloc[0]["family"].startswith("vault_")

    # strategy-level performance persisted back into the vault, linked both ways
    strategies = vault.list_strategies(root=tmp_path / "vault")
    assert len(strategies) == 1
    equity, meta = vault.load_strategy(strategies.iloc[0]["strategy_id"], root=tmp_path / "vault")
    assert meta.factor_ids == [fid]
    assert meta.exp_id == res.exp_id
    assert meta.extra["verdict"] == res.verdict
    assert len(equity) > 0


def test_gate_vault_factor_no_persist(tmp_path: Path) -> None:
    close = _close()
    fid = _save_mom_factor(close, tmp_path / "vault")
    gate_vault_factor(
        fid,
        {"close": close},
        vault_root=tmp_path / "vault",
        ledger_root=tmp_path / "ledger",
        lookback=20,
        holding=21,
        persist_strategy=False,
    )
    assert vault.list_strategies(root=tmp_path / "vault").empty


def test_gate_vault_factor_explicit_family_override(tmp_path: Path) -> None:
    """Canonical research families (e.g. crossmodal_jungle) bypass the vault_ prefix."""
    close = _close()
    fid = _save_mom_factor(close, tmp_path / "vault", n_candidates=3)
    res = gate_vault_factor(
        fid,
        {"close": close},
        vault_root=tmp_path / "vault",
        ledger_root=tmp_path / "ledger",
        lookback=20,
        holding=21,
        family="crossmodal_jungle",
        persist_strategy=False,
    )
    assert res.verdict in {"PASS", "REJECT"}
    from quant.experiment.ledger import load_ledger

    led = load_ledger(tmp_path / "ledger")
    assert led.iloc[0]["family"] == "crossmodal_jungle"
