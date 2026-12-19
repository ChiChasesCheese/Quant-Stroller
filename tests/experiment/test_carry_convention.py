"""Each leg books carry under its own asset class (qs-kuuy.9).

Net exposure x a single rate treats every leg as "a price series financed at the short rate". In
a mixed universe that is bound to be wrong: an equity price index misses the dividends a futures
holder can collect; a commodity spot index misses roll yield; an FX index held via forwards pays
no financing and only earns the rate differential; futures / excess-return series already net
out the collateral yield. On `deep_macro_trend_mop2012`, the choice of constant convention swings
net Sharpe by 0.186 -- more than its entire margin over the deployment bar.

This file pins the arithmetic (`CarryConvention` / `financing_charge(carry=...)`) and how it
looks in the ledger; the data side (which leg is which class, where the credit comes from) is in
`tests/data/test_index_carry.py`.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from quant.core.financing import (
    NET_EXPOSURE_CONVENTION,
    PER_LEG_CONVENTION,
    CarryConvention,
    financing_charge,
    year_fractions,
)
from quant.experiment.harness import run_experiment

_IDX = pd.date_range("2016-01-01", periods=520, freq="B", tz="UTC")


def _w(**cols: float) -> pd.DataFrame:
    return pd.DataFrame({k: float(v) for k, v in cols.items()}, index=_IDX)


def _years() -> float:
    return float(year_fractions(_IDX).sum())


def test_all_price_legs_is_the_net_exposure_charge_accrued_on_calendar_time() -> None:
    """All booked as "price" is the old convention -- only accrued on calendar time (ACT/365.25)
    rather than 1/ppy per bar."""
    w = _w(A=0.7, B=0.3)
    ch = financing_charge(
        w, _IDX, periods_per_year=252, annual_rate=0.05, carry=CarryConvention({})
    )
    assert ch.convention == PER_LEG_CONVENTION
    want = (1.0 * 0.05 * year_fractions(_IDX)).sum()  # Δt of the first bar is 0
    assert float(ch.cost.sum()) == pytest.approx(want)
    assert float(ch.cost.sum()) == pytest.approx(0.05 * _years())
    assert ch.drag_ann == pytest.approx(0.05)  # an annual rate on a unit book is that rate
    assert ch.credit_ann == 0.0


def test_an_equity_price_leg_nets_its_dividend_against_financing() -> None:
    """Equity price index: pays financing, collects dividends. 4% financing, 3% dividends => net
    1%."""
    w = _w(EQ=1.0)
    credit = pd.DataFrame({"EQ": 0.03}, index=_IDX)
    ch = financing_charge(
        w,
        _IDX,
        periods_per_year=252,
        annual_rate=0.04,
        carry=CarryConvention({"EQ": "equity_price"}, credit=credit, sources={"EQ": "test"}),
    )
    assert ch.credit_ann == pytest.approx(0.03, rel=1e-3)
    assert ch.drag_ann == pytest.approx(0.01, rel=1e-3)
    assert ch.legs is not None and ch.legs["EQ"]["source"] == "test"


def test_excess_return_and_fx_legs_pay_no_financing() -> None:
    """Excess-return series no longer pay financing; an FX leg books only the differential (long
    USD, +2% differential => earns 2%)."""
    w = _w(FUT=0.5, FX=0.5)
    credit = pd.DataFrame({"FX": 0.02}, index=_IDX)
    ch = financing_charge(
        w,
        _IDX,
        periods_per_year=252,
        annual_rate=0.05,
        carry=CarryConvention({"FUT": "excess_return", "FX": "fx_spot"}, credit=credit),
    )
    assert ch.legs is not None
    assert ch.legs["FUT"]["financing_ann"] == 0.0 and ch.legs["FX"]["financing_ann"] == 0.0
    assert ch.drag_ann == pytest.approx(-0.5 * 0.02, rel=1e-3)  # a net CREDIT


def test_an_unmeasured_credit_is_charged_as_zero_and_reported_not_imputed() -> None:
    """Missing dividend data is not zero dividends -- but do not invent a number for it either: book
    zero and report the coverage in the record."""
    credit = pd.DataFrame({"EQ": 0.03}, index=_IDX)
    credit.iloc[: len(_IDX) // 2] = np.nan
    ch = financing_charge(
        _w(EQ=1.0),
        _IDX,
        periods_per_year=252,
        annual_rate=0.0,
        carry=CarryConvention({"EQ": "equity_price"}, credit=credit),
    )
    assert ch.legs is not None
    assert ch.legs["EQ"]["credit_coverage"] == pytest.approx(0.5, abs=0.01)
    assert ch.credit_ann == pytest.approx(0.015, rel=0.02)


def test_a_dollar_neutral_book_still_earns_its_credit_spread() -> None:
    """No "self-financing" shortcut: a neutral book long high-yield, short zero-yield has financing
    that nets off, but the dividend spread is real."""
    credit = pd.DataFrame({"HI": 0.04, "LO": 0.0}, index=_IDX)
    ch = financing_charge(
        _w(HI=0.5, LO=-0.5),
        _IDX,
        periods_per_year=252,
        annual_rate=0.05,
        carry=CarryConvention({"HI": "equity_price", "LO": "equity_price"}, credit=credit),
    )
    assert abs(ch.mean_net_exposure) < 1e-12
    assert ch.drag_ann == pytest.approx(-0.02, rel=1e-3)


def test_the_held_weight_of_a_bar_carries_that_bars_credit_with_no_extra_lag() -> None:
    """The engine's oos_weights are already **held positions** (w_test(t) earns r(t)), so the
    credit of the same bar is booked to the same weight.

    One extra shift would put the per-bar credit of a TR sibling pair one bar off -- when the
    ex-dividend day lands exactly on a rebalance day, the wrong holder gets it.
    """
    w = _w(EQ=0.0)
    t0 = 300
    w.iloc[t0:] = 1.0  # first bar HELD is t0
    credit = pd.DataFrame({"EQ": 0.0}, index=_IDX)
    credit.iloc[t0] = 1.0  # a one-bar income event on exactly that bar
    ch = financing_charge(
        w,
        _IDX,
        periods_per_year=252,
        annual_rate=0.0,
        carry=CarryConvention({"EQ": "equity_price"}, credit=credit),
    )
    dt = year_fractions(_IDX)
    assert float(ch.cost.iloc[t0]) == pytest.approx(-1.0 * float(dt.iloc[t0]))
    assert float(ch.cost.drop(_IDX[t0]).abs().sum()) == 0.0


def test_a_misdeclared_convention_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown carry class"):
        CarryConvention({"A": "dividend"})
    with pytest.raises(ValueError, match="earns no credit"):
        CarryConvention({"A": "total_return"}, credit=pd.DataFrame({"A": [0.01]}))


def test_without_a_convention_the_legacy_charge_is_unchanged() -> None:
    ch = financing_charge(_w(A=1.0), _IDX, periods_per_year=252, annual_rate=0.04)
    assert ch.convention == NET_EXPOSURE_CONVENTION
    assert ch.legs is None and ch.legs_json() is None
    assert float(ch.cost.sum()) == pytest.approx(0.04 / 252 * (len(_IDX) - 1))


# --- harness / ledger -------------------------------------------------------------------------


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


def _run(tmp_path, exp_id, **kw):  # type: ignore[no-untyped-def]
    return run_experiment(
        _long_only,
        {"close": _panel()},
        family=f"carry_{exp_id}",
        lookback=20,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        exp_id=exp_id,
        use_ledger_trials=False,
        **kw,
    )


def test_the_ledger_row_records_the_convention_so_the_net_number_is_re_derivable(
    tmp_path,  # type: ignore[no-untyped-def]
) -> None:
    """A reader must be able to re-derive the net figure from the row: convention name, credit side,
    and each leg's class / weight / coverage / source are all there."""
    credit = pd.DataFrame({"S0": 0.03, "S1": 0.03}, index=_panel().index)
    carry = CarryConvention(
        {"S0": "equity_price", "S1": "equity_price", "S2": "excess_return"},
        credit=credit,
        sources={"S0": "fixture", "S1": "fixture", "rate": "flat 4%"},
    )
    _run(tmp_path, "per_leg", financing_rate=0.04, carry=carry)
    row = pd.read_parquet(tmp_path / "per_leg.parquet").iloc[0]
    assert row["carry_convention"] == PER_LEG_CONVENTION
    legs = json.loads(row["carry_legs"])
    assert legs["S0"]["class"] == "equity_price" and legs["S0"]["source"] == "fixture"
    assert legs["S2"]["financed"] is False
    assert legs["S3"]["class"] == "price"  # undeclared leg: legacy convention, and it says so
    assert legs["_rate"]["source"] == "flat 4%"
    assert float(row["carry_credit_ann"]) == pytest.approx(0.25 * 0.03 * 2, rel=0.05)
    # financing (S0, S1, S3 at 4%) - credit, net, is what financing_drag_ann says was charged
    assert float(row["financing_drag_ann"]) == pytest.approx(0.75 * 0.04 - 0.015, rel=0.05)


def test_the_default_run_names_the_legacy_convention(tmp_path) -> None:  # type: ignore[no-untyped-def]
    _run(tmp_path, "legacy")
    row = pd.read_parquet(tmp_path / "legacy.parquet").iloc[0]
    assert row["carry_convention"] == NET_EXPOSURE_CONVENTION
    assert row["carry_legs"] is None or pd.isna(row["carry_legs"])


def test_an_all_excess_return_book_scores_like_an_explicit_zero_rate(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """All legs are excess-return => no financing to pay => same score as an explicit zero rate."""
    carry = CarryConvention({f"S{i}": "excess_return" for i in range(4)})
    er = _run(tmp_path / "er", "er", carry=carry)
    zero = _run(tmp_path / "zero", "zero", financing_rate=0.0)
    assert er.sharpe == pytest.approx(zero.sharpe)
