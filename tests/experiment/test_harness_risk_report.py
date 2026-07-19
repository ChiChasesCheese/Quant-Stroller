"""run_experiment(risk_report=True) — the opt-in F1-fit + F3-attribution pipeline hook."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.harness import run_experiment

_N, _COLS = 900, 30


def _drift_dgp(seed: int = 7) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Persistent heterogeneous drifts + iid noise: past winners keep winning, so the
    trend premium is fully spanned by the price-derived style factors, while the iid
    noise is pure specific. Returns (close, eps) so a test can synthesize idio skill."""
    idx = pd.date_range("2016-01-01", periods=_N, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    mu = np.linspace(-0.0015, 0.0015, _COLS)
    eps = pd.DataFrame(
        rng.normal(0.0, 0.008, (_N, _COLS)), index=idx, columns=[f"S{i}" for i in range(_COLS)]
    )
    close = 100 * (1 + mu + eps).cumprod()
    return close, eps


def momentum_ls(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Deliberately exposure-loaded: L/S the 12-1 past-return rank tails, dollar-neutral
    (same 252/21 window the us.stock risk config fits)."""
    r = bundle["close"].shift(21) / bundle["close"].shift(252) - 1.0
    hi = (r.rank(axis=1, ascending=False) <= 6).astype(float)
    lo = (r.rank(axis=1, ascending=True) <= 6).astype(float)
    w = (hi - lo) / 2.0
    return w.div(w.abs().sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def _run(signal_fn, tmp_path: Path, close: pd.DataFrame, **kw):  # type: ignore[no-untyped-def]
    kw.setdefault("lookback", 252)
    kw.setdefault("market", "us.stock")
    kw.setdefault("risk_report", True)
    return run_experiment(
        signal_fn,
        {"close": close},
        family="riskrep",
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        fee_bps=0.0,
        **kw,
    )


def test_momentum_loaded_signal_shows_high_factor_share(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close, _ = _drift_dgp()
    res = _run(momentum_ls, tmp_path, close, exp_id="riskmom")
    risk = res.detail["risk"]
    assert "skipped" not in risk
    assert risk["factor_share"] > 0.7  # the book's PnL is overwhelmingly the ridden exposures
    # constant-drift DGP: momentum and short_reversal exposures are one collinear trend
    # family, so the regression may book the trend premium on either label — the invariant
    # is that the top factor is in that family, not which twin gets the credit.
    assert risk["top_factor"] in {"momentum", "short_reversal"}
    assert risk["n_names"] == _COLS
    assert set(risk["factors"]) == {"momentum", "short_reversal", "volatility", "beta", "market"}
    assert risk["exante_vol"] > 0.0
    # ... and the compact summary lands in the ledger row (schema-tolerant new columns)
    row = pd.read_parquet(tmp_path / "riskmom.parquet").iloc[0]
    assert row["risk_top_factor"] == risk["top_factor"]
    assert abs(float(row["risk_factor_share"]) - risk["factor_share"]) < 1e-12


def test_idiosyncratic_skill_signal_shows_low_factor_share(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Synthetic stock-picking skill: weights proportional to the NEXT day's idiosyncratic
    # noise (deliberate lookahead — the only way to fabricate true specific alpha in a
    # synthetic DGP; the truncation gate duly rejects it, but attribution still runs and
    # must book the PnL as specific, not factor).
    close, eps = _drift_dgp()

    def skill(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = bundle["close"]
        w = eps.shift(-1).reindex(c.index)
        w = w.sub(w.mean(axis=1), axis=0)
        return w.div(w.abs().sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)

    res = _run(skill, tmp_path, close, lookback=5)
    risk = res.detail["risk"]
    assert risk["factor_share"] < 0.3
    assert risk["specific_share"] > 0.7


def test_narrow_cross_section_skips_gracefully(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close, _ = _drift_dgp()
    res = _run(momentum_ls, tmp_path, close[["S0", "S1", "S2"]], exp_id="risknarrow")
    risk = res.detail["risk"]
    assert "min_names" in risk["skipped"] and "3" in risk["skipped"]
    assert "factor_share" not in risk
    # skipped -> no risk columns in the ledger row either
    row = pd.read_parquet(tmp_path / "risknarrow.parquet")
    assert "risk_factor_share" not in row.columns


def test_risk_report_without_market_skips_with_reason(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close, _ = _drift_dgp()
    res = _run(momentum_ls, tmp_path, close, market=None)
    assert "market" in res.detail["risk"]["skipped"]


def test_default_off_is_byte_identical(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # risk_report defaults to False: no "risk" detail key, no new ledger columns
    close, _ = _drift_dgp()
    res = _run(momentum_ls, tmp_path, close, risk_report=False, exp_id="riskoff")
    assert "risk" not in res.detail
    row = pd.read_parquet(tmp_path / "riskoff.parquet")
    assert "risk_factor_share" not in row.columns
    assert "risk_top_factor" not in row.columns
