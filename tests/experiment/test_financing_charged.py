"""Net exposure must pay financing, and before any gate scores it (qs-be5w).

`financing_gate` has said the right thing in words since qs-mrf2 ("Sharpe +0.61 is NOT an
excess Sharpe"), but it was only a **WARN** and never changed a verdict. Measured cost:

* `risk_parity` sat in the ledger at **PASS / Sharpe 0.944** while running **+1.00 net
  exposure** -- 4%/yr on 9.21% vol is **0.437 of Sharpe**, larger than most alphas this repo
  looks for. After deducting it, 0.507, against a threshold of 0.678 for its own 10.2-year
  sample => **should have been REJECT**. Its `ts_beta` is 0.939 and its IR is **-0.407**:
  it is the market, with negative alpha, dressed up as a strategy.
* The tradeable trend book measured 0.590 with net exposure +0.40; after charging, 0.39-0.46
  against a 0.660 threshold -- from "short by 0.07" to "short by 0.20-0.27".

Key design: **the charge is proportional to net exposure**, so a dollar-neutral book pays
nearly zero by construction and needs no exemption, while a leveraged long pays in proportion
to what it borrows. `financing_rate=0.0` can still be passed explicitly (controlled comparisons
need it); the difference is that **zero is no longer the default but a choice that is written
out and recorded in the ledger**.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.core.financing import DEFAULT_ANNUAL_RATE, financing_charge, sharpe_cost_of
from quant.experiment.harness import run_experiment


def _panel(n: int = 800, cols: int = 4, seed: int = 1) -> pd.DataFrame:
    idx = pd.date_range("2016-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0005, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _long_only(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    return pd.DataFrame(1.0 / c.shape[1], index=c.index, columns=c.columns)


def _dollar_neutral(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    half = c.shape[1] // 2
    w = pd.DataFrame(0.0, index=c.index, columns=c.columns)
    for i, col in enumerate(c.columns):
        w[col] = (1.0 if i < half else -1.0) / half
    return w


def _run(fn, tmp_path, exp_id, **kw):  # type: ignore[no-untyped-def]
    return run_experiment(
        fn,
        {"close": _panel()},
        family=f"fin_{exp_id}",
        lookback=20,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        exp_id=exp_id,
        use_ledger_trials=False,
        **kw,
    )


def test_a_dollar_neutral_book_pays_nothing_without_any_exemption(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """This is the "no exemption needed" half: a neutral book is automatically free, because the
    charge is proportional to net exposure."""
    res = _run(_dollar_neutral, tmp_path, "neutral")
    fin = res.detail["financing"]
    assert abs(fin["net_exposure"]) < 0.05
    assert fin["drag_ann"] == 0.0
    assert fin["source"] == "self-financing"


def test_a_net_long_book_is_charged_and_it_shows_in_the_sharpe(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The other half: a net long pays, and the payment shows up directly in the Sharpe the gate
    reads."""
    charged = _run(_long_only, tmp_path / "on", "charged")
    free = _run(_long_only, tmp_path / "off", "free", financing_rate=0.0)
    assert charged.detail["financing"]["net_exposure"] > 0.9
    assert charged.detail["financing"]["drag_ann"] > 0.0
    assert charged.sharpe < free.sharpe, "charging must lower Sharpe, else it never entered returns"


def test_an_explicit_zero_is_recorded_not_silent(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The escape hatch exists, but it must leave a trace -- the old zero was default and invisible,
    and that is the whole difference."""
    _run(_long_only, tmp_path, "explicit_zero", financing_rate=0.0)
    row = pd.read_parquet(tmp_path / "explicit_zero.parquet").iloc[0]
    assert row["financing_source"] == "explicit"
    assert float(row["financing_rate"]) == 0.0
    assert float(row["financing_drag_ann"]) == 0.0


def test_the_rate_never_silently_falls_back_to_zero() -> None:
    """Without rate data, fall back to DEFAULT_ANNUAL_RATE and label the source -- never silently
    back to zero."""
    idx = pd.date_range("1970-01-01", periods=300, freq="B", tz="UTC")  # before UST3M starts
    w = pd.DataFrame(1.0, index=idx, columns=["A"])
    ch = financing_charge(w, idx, periods_per_year=252)
    assert ch.mean_rate > 0.0
    assert ch.source in {"default", "ust3m", "explicit"} and ch.source != "self-financing"
    assert ch.drag_ann == pytest.approx(ch.mean_net_exposure * ch.mean_rate)


def test_sharpe_cost_puts_the_drag_in_the_units_the_gate_reads() -> None:
    """0.44 -- this number is the reason it went from a WARN to a charge."""
    assert sharpe_cost_of(DEFAULT_ANNUAL_RATE * 1.0, 0.0921) == pytest.approx(0.434, abs=0.01)
    assert np.isnan(sharpe_cost_of(0.04, 0.0))
