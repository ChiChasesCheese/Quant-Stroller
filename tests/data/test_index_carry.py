"""Where the carry inputs of each INDX leg come from (qs-kuuy.9) -- the data side.

The arithmetic is in `tests/experiment/test_carry_convention.py`; this file pins **the credit
series itself**:

* the per-bar credit given by a TR sibling pair (``SP500TR`` vs ``GSPC``, ``SPGSCITR`` vs
  ``SPGSCI``), collected back over delta-t, must reproduce the TR return **exactly**;
* ETF dividend rate is the rolling one-year sum of "adjusted - unadjusted"; a split day must not
  be taken for a dividend;
* the FX-leg rate differential is weighted by basket weights, and gives NaN when coverage is
  insufficient rather than a number dominated by a single currency;
* the ``splice`` of ``short_rate_series``: before the UST3M start use IRX, not the 4% default.

All offline: raw uses parquet in a tmp directory, macro uses a tmp ``MacroStore``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.core.financing import year_fractions
from quant.data.index_carry import (
    INDX_CARRY_SPECS,
    etf_distribution_yield,
    fx_rate_differential,
    indx_carry_convention,
    irx_short_rate,
    tr_pair_credit,
)
from quant.data.macro.rates import short_rate_series
from quant.data.macro.store import MacroStore

_IDX = pd.date_range("2000-01-03", periods=900, freq="B", tz="UTC")


def _write(root: Path, exchange: str, code: str, close: pd.Series, adj: pd.Series | None = None):  # type: ignore[no-untyped-def]
    d = root / "raw" / "eodhd" / "eod" / exchange
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "date": close.index.tz_localize(None),
            "open": close.values,
            "high": close.values,
            "low": close.values,
            "close": close.values,
            "adjusted_close": (adj if adj is not None else close).values,
            "volume": 1.0,
        }
    ).to_parquet(d / f"{code}.parquet")


def _price(seed: int = 0) -> pd.Series:
    rng = np.random.default_rng(seed)
    return pd.Series(100 * np.cumprod(1 + rng.normal(0.0003, 0.01, len(_IDX))), index=_IDX)


def test_a_tr_pair_credit_charged_back_reproduces_the_total_return_exactly(tmp_path: Path) -> None:
    px = _price()
    tr = px * np.cumprod(np.full(len(_IDX), 1 + 0.03 / 252))  # 3%/yr income
    _write(tmp_path, "INDX", "PX", px)
    _write(tmp_path, "INDX", "PXTR", tr)
    credit = tr_pair_credit("PX", "PXTR", _IDX, root=tmp_path)
    rebuilt = px.pct_change() + credit * year_fractions(_IDX)
    pd.testing.assert_series_equal(
        rebuilt.iloc[1:], tr.pct_change().iloc[1:], check_names=False, rtol=1e-9
    )
    dt = year_fractions(_IDX)
    accrued = float((credit * dt).iloc[1:].sum() / dt.sum())
    # gap = c·(1 + r_px): the income compounds on the day's price move, hence rel=1e-3
    assert accrued == pytest.approx(0.03 / 252 * (len(_IDX) - 1) / float(dt.sum()), rel=1e-3)


def test_a_tr_pair_misprint_is_dropped_not_credited(tmp_path: Path) -> None:
    px = _price()
    tr = px.copy()
    tr.iloc[400] *= 1.5  # one-bar vendor misprint, reverts next bar
    _write(tmp_path, "INDX", "PX", px)
    _write(tmp_path, "INDX", "PXTR", tr)
    credit = tr_pair_credit("PX", "PXTR", _IDX, root=tmp_path)
    assert np.isnan(credit.iloc[400]) and np.isnan(credit.iloc[401])


def test_a_missing_sibling_is_nan_not_zero(tmp_path: Path) -> None:
    _write(tmp_path, "INDX", "PX", _price())
    assert tr_pair_credit("PX", "NOPE", _IDX, root=tmp_path).isna().all()


def test_etf_distribution_yield_ignores_a_split(tmp_path: Path) -> None:
    raw = _price(1)
    raw.iloc[600:] /= 2.0  # 2:1 split: the raw close halves, the adjusted one does not
    # 0.5% paid every 63 bars = ~2%/yr distributions
    paid = pd.Series(0.0, index=_IDX)
    paid.iloc[::63] = 0.005
    adj = _price(1) * np.cumprod(1 + paid.values)
    _write(tmp_path, "US", "ETF", raw, adj=adj)
    y = etf_distribution_yield("ETF", _IDX, root=tmp_path)
    assert y.iloc[:251].isna().all()
    assert float(y.iloc[-1]) == pytest.approx(0.02, abs=0.003)
    assert float(y.max()) < 0.05, "the split must not show up as a 50% distribution"


def _store(tmp_path: Path, series: dict[str, float], start: str = "1995-01-01") -> MacroStore:
    store = MacroStore(root=tmp_path / "macro")
    dates = pd.date_range(start, "2004-01-01", freq="MS", tz="UTC")
    store.write(
        pd.concat(
            pd.DataFrame({"series_id": k, "date": dates, "value": v}) for k, v in series.items()
        )
    )
    return store


def test_fx_differential_is_base_minus_the_weighted_basket(tmp_path: Path) -> None:
    store = _store(tmp_path, {"SR_USD": 5.0, "SR_EUR": 3.0, "SR_JPY": 1.0})
    d = fx_rate_differential(_IDX, {"EUR": 0.75, "JPY": 0.25}, store=store)
    assert float(d.iloc[-1]) == pytest.approx(0.05 - (0.75 * 0.03 + 0.25 * 0.01))


def test_fx_differential_is_nan_when_the_basket_is_mostly_unmeasured(tmp_path: Path) -> None:
    store = _store(tmp_path, {"SR_USD": 5.0, "SR_JPY": 1.0})
    d = fx_rate_differential(_IDX, {"EUR": 0.75, "JPY": 0.25}, store=store)
    assert d.isna().all()


def test_short_rate_splice_fills_the_stretch_before_the_series_starts(tmp_path: Path) -> None:
    """Before the UST3M start use IRX (the real bill rate of those years), not 4% -- the label must
    say so."""
    idx = pd.date_range("1993-01-01", "1996-12-31", freq="B", tz="UTC")
    store = _store(tmp_path, {"UST3M": 5.0}, start="1995-01-01")
    irx = pd.Series(0.08, index=idx)
    rate, label = short_rate_series(idx, store=store, splice=(irx, "irx"))
    assert float(rate.loc[:"1994-12-30"].mean()) == pytest.approx(0.08)
    assert float(rate.loc["1995-02-01":].mean()) == pytest.approx(0.05)
    assert label.startswith("ust3m+irx(") and "default" not in label
    plain, plain_label = short_rate_series(idx, store=store)
    assert float(plain.loc[:"1994-12-30"].mean()) == pytest.approx(0.04)
    assert "default" in plain_label


def test_irx_is_read_from_the_raw_index_archive(tmp_path: Path) -> None:
    _write(tmp_path, "INDX", "IRX", pd.Series(7.5, index=_IDX))
    assert float(irx_short_rate(_IDX, root=tmp_path).mean()) == pytest.approx(0.075)


def test_the_registry_classifies_what_the_archive_says_each_leg_is(tmp_path: Path) -> None:
    """DAX is a total-return index; GSCI is spot, not excess return; the dollar index is FX spot."""
    assert INDX_CARRY_SPECS["GDAXI"].carry_class == "total_return"
    assert INDX_CARRY_SPECS["SPGSCI"].carry_class == "commodity_spot"
    assert INDX_CARRY_SPECS["NYICDX"].carry_class == "fx_spot"
    conv = indx_carry_convention(["GSPC", "GDAXI", "XYZ"], _IDX, root=tmp_path)
    assert conv.class_of("GDAXI") == "total_return"
    assert conv.class_of("XYZ") == "price"  # unregistered: legacy convention
    assert conv.credit is not None and conv.credit["GSPC"].isna().all()  # no SP500TR archived
    assert conv.sources["GSPC"].startswith("unmeasured")  # and the record says so
