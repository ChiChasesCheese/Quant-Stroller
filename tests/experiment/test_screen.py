"""screen (qs-kuuy.3) — the research-gate factor-screening funnel, tested hermetically.

No network, no NautilusTrader: a small synthetic cross-sectional panel + synthetic recipes
run through the real research gate (gate_vault_factor → run_experiment) against a tmp vault
and ledger. Tests-as-spec for the funnel's contract: honest pool DSR, no silent drops,
IC prescreen, ledger idempotency.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment.battery import charge_batch
from quant.experiment.screen import FactorRecipe, ScreenReport, screen_pool


def _panels(n_names: int = 6, n_days: int = 400) -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2020-01-01", periods=n_days, freq="D", tz="UTC")
    cols = [f"S{i}" for i in range(n_names)]
    rng = np.random.default_rng(0)
    # gently trending, name-specific drift so a momentum factor has real cross-sectional signal
    drift = np.linspace(0.0002, 0.0012, n_names)
    steps = rng.normal(0.0, 0.01, size=(n_days, n_names)) + drift
    close = pd.DataFrame(100.0 * np.exp(np.cumsum(steps, axis=0)), index=idx, columns=cols)
    return {"close": close, "open": close, "high": close * 1.001, "low": close * 0.999}


def _momentum(panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = panels["close"]
    return c.pct_change(60, fill_method=None)


def _noise(panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = panels["close"]
    rng = np.random.default_rng(7)
    return pd.DataFrame(rng.normal(size=c.shape), index=c.index, columns=c.columns)


def _explodes(_panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    raise ValueError("boom in compute")


def _recipe(rid: str, compute, **kw) -> FactorRecipe:  # type: ignore[no-untyped-def]
    return FactorRecipe(id=rid, name=rid, family="test", compute=compute, **kw)


def test_screen_pool_charges_honest_pool_dsr(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # the whole pool pays one DSR charge derived from len(recipes) — x2 when direction searched.
    report = screen_pool(
        [_recipe("mom", _momentum), _recipe("mom2", _momentum)],
        _panels(),
        market="us.stock",
        ledger_root=tmp_path / "led",
        exp_id_prefix="scrtest",
        vault_root=tmp_path / "vault",
        search_direction=True,
    )
    assert isinstance(report, ScreenReport)
    assert report.honest_trials == 4 == charge_batch(2, direction_search=True)  # 2 x 2 dirs
    assert all(r.honest_trials == 4 for r in report.scored)


def test_compute_error_is_recorded_not_silently_dropped(tmp_path) -> None:  # type: ignore[no-untyped-def]
    report = screen_pool(
        [_recipe("good", _momentum), _recipe("bad", _explodes)],
        _panels(),
        market="us.stock",
        ledger_root=tmp_path / "led",
        exp_id_prefix="scrtest",
        vault_root=tmp_path / "vault",
    )
    assert [n for n, _ in report.skipped] == ["bad"]
    assert "boom in compute" in dict(report.skipped)["bad"]
    assert [r.name for r in report.scored] == ["good"]  # the good one still gated


def test_ic_prescreen_drops_below_threshold(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # pure noise fails an IC prescreen (skipped before paying the gate); momentum clears it.
    report = screen_pool(
        [_recipe("mom", _momentum), _recipe("noise", _noise)],
        _panels(),
        market="us.stock",
        ledger_root=tmp_path / "led",
        exp_id_prefix="scrtest",
        vault_root=tmp_path / "vault",
        ic_threshold=0.03,
    )
    names_scored = {r.name for r in report.scored}
    assert "mom" in names_scored
    assert "noise" not in names_scored
    assert any(n == "noise" for n, _ in report.skipped)


def test_idempotent_rerun_skips_ledgered(tmp_path) -> None:  # type: ignore[no-untyped-def]
    led, vlt = tmp_path / "led", tmp_path / "vault"
    kw = dict(market="us.stock", ledger_root=led, exp_id_prefix="scrtest", vault_root=vlt)
    first = screen_pool([_recipe("mom", _momentum)], _panels(), **kw)  # type: ignore[arg-type]
    assert len(first.scored) == 1
    second = screen_pool([_recipe("mom", _momentum)], _panels(), **kw)  # type: ignore[arg-type]
    assert second.scored == ()  # already ledgered → skipped, no double-count
