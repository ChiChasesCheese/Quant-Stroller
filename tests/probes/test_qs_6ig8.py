"""qs-6ig8 — ``book_e2e_check`` annualises a sub-window book over the BARS' span, not the book's.

``book_e2e_check`` reindexes the weight panel onto the full bar history (``fillna(0)``) and both
paths annualise with ``compute_metrics`` over ``len(equity)``. A weight panel that covers only a
sub-window of the bars (an OOS slice handed full-history bars) therefore gets every leading bar
counted as a flat year-fraction: the vector CAGR, the e2e CAGR and the gap are all diluted by
``len(bars) / len(window)``. #736 (qs-2ytu.4) did exactly this: OOS gap -107 bps reported, -224.7
bps/yr once the bars are trimmed to the window (> the pre-registered E2 200 bps) — a gate verdict
flipped by the measurement, not by execution (podW #739 reproduced both numbers).

The claim (was xfail strict; fixed in the same PR -- ``book_e2e_check`` now measures the book
over the weight panel's own index span -- now the regression guard): the same book gets the same annualised numbers whether the caller hands the gate
full-history bars or bars trimmed to the weight panel's span. Positive control: the dilution
mechanism is real — ``vector_book_cagr`` (a pure helper that annualises over the ``close`` it is
given, by contract) reports ~half the CAGR when the same sub-window book is evaluated over twice
the bars, so a comparison of the two gate calls can see it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

N = 400  # bars; the weight panel covers only the second half
CODES = ("AAA", "BBB")


def _bars(seed: int, drift: float) -> pd.DataFrame:
    idx = pd.date_range("2020-01-02", periods=N, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    px = 100.0 * np.exp(np.cumsum(drift + rng.normal(0.0, 0.006, N)))
    eps = px * 0.002
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px + eps, "low": px - eps, "close": px, "volume": 1e9}
    )


def _book() -> tuple[pd.DataFrame, dict[str, pd.DataFrame], dict[str, pd.DataFrame]]:
    full = {"AAA": _bars(1, 0.0012), "BBB": _bars(2, 0.0008)}
    idx = pd.DatetimeIndex(full["AAA"]["ts"]).tz_localize(None)
    w_all = pd.DataFrame({"AAA": 0.6, "BBB": 0.3}, index=idx)
    w = w_all.iloc[N // 2 :]  # an OOS slice of a full-history panel
    lo = pd.Timestamp(w.index[0], tz="UTC")
    trimmed = {c: b[b["ts"] >= lo].reset_index(drop=True) for c, b in full.items()}
    return w, full, trimmed


def _check(w: pd.DataFrame, bars: dict[str, pd.DataFrame]):  # type: ignore[no-untyped-def]
    from quant.experiment.book_e2e import book_e2e_check

    return book_e2e_check(
        w, bars, market="us.stock", fee_bps=1.0, starting_balance=50_000_000.0, periods_per_year=252
    )


def test_sub_window_book_is_annualised_over_its_own_span() -> None:
    w, full, trimmed = _book()
    on_full, on_trim = _check(w, full), _check(w, trimmed)
    assert on_trim.vector_cagr > 0.05  # the window really earns something to dilute
    assert on_full.vector_cagr == pytest.approx(on_trim.vector_cagr, rel=1e-9)
    assert on_full.e2e_cagr == pytest.approx(on_trim.e2e_cagr, rel=1e-9)
    assert on_full.gap_bps == pytest.approx(on_trim.gap_bps, abs=0.01)


def test_vector_cagr_over_twice_the_bars_is_diluted_positive_control() -> None:
    from quant.experiment.book_e2e import vector_book_cagr

    w, full, _ = _book()
    close = pd.DataFrame({c: b.set_index("ts")["close"] for c, b in full.items()})
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    over_full = vector_book_cagr(w, close, fee_bps=1.0, periods_per_year=252)
    over_win = vector_book_cagr(w, close.loc[w.index], fee_bps=1.0, periods_per_year=252)
    assert over_win > 0.05
    # same terminal wealth, twice the years: (1+g)^2 = 1+G -> the detector sees ~half
    assert (1.0 + over_full) ** 2 == pytest.approx(1.0 + over_win, rel=1e-3)
    assert over_full < 0.6 * over_win
