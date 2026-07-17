"""Data-misuse invariants at strategy level: properties every causal pipeline must hold.

Golden tests (test_strategy_golden_e2e.py) pin *what* the numbers are; these pin *why
they can be trusted*. Each test perturbs the data in a way that must not matter — if a
result moves, some layer is misusing the data:

* truncation invariance — remove future bars: signals on the shared past must be
  byte-identical. The strategy-level lookahead detector (the ``transform("max")``
  month-mask bug class escapes unit tests but not this).
* price-scale invariance — rescale prices by a constant (a different split/adjustment
  basis): returns-based logic must not move. A factor that fails is reading price
  *levels* where it thinks it reads returns (the MO spinoff class of wrongness).
* storage normalization — shuffled/duplicated raw rows must normalize to the same
  bars, so an out-of-order vendor page can never change a backtest.

These run on the same frozen fixture as the goldens, so a failure here with green
goldens means the *perturbation handling* regressed, not the baseline pipeline.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.alpha.cross_section import low_vol_long
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.data.storage.duckdb_store import DuckDBStore
from quant.strategy.adapter import position_from_signal
from quant.strategy.sma_crossover import SmaCrossover

FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "golden_store"
CODES = ["AAPL", "MSFT", "SPY"]


def _bars(code: str) -> pd.DataFrame:
    return CsvBarStore(root=FIXTURE_ROOT).read_bars(Symbol.parse(f"us.stock.{code}"), "1d")


def _close_panel() -> pd.DataFrame:
    return pd.DataFrame({c: _bars(c).set_index("ts")["close"] for c in CODES})


def test_factor_truncation_invariance() -> None:
    """Cutting off the future must not change the past — the lookahead detector."""
    close = _close_panel()
    cutoff = close.index[len(close) * 2 // 3]
    full = low_vol_long(close).loc[:cutoff]
    truncated = low_vol_long(close.loc[:cutoff])
    pd.testing.assert_frame_equal(full, truncated)


def test_strategy_truncation_invariance() -> None:
    bars = _bars("SPY")
    cutoff = bars["ts"].iloc[len(bars) * 2 // 3]
    strat = SmaCrossover(20, 50)
    full = position_from_signal(strat.signals(bars))[: len(bars[bars["ts"] <= cutoff])]
    truncated = position_from_signal(strat.signals(bars[bars["ts"] <= cutoff]))
    pd.testing.assert_series_equal(full, truncated)


def test_factor_price_scale_invariance() -> None:
    """A constant rescale (different adjustment basis) must be invisible to
    returns-based factors; sensitivity means price levels are leaking in."""
    close = _close_panel()
    scaled = close * 7.0
    pd.testing.assert_frame_equal(low_vol_long(close), low_vol_long(scaled))


def test_strategy_price_scale_invariance() -> None:
    bars = _bars("SPY")
    scaled = bars.assign(**{c: bars[c] * 7.0 for c in ("open", "high", "low", "close")})
    strat = SmaCrossover(20, 50)
    pd.testing.assert_series_equal(
        position_from_signal(strat.signals(bars)),
        position_from_signal(strat.signals(scaled)),
    )


def test_factor_timezone_representation_invariance() -> None:
    """The same instants labeled in another tz (a representation change, not a data
    change) must produce the same weights — sensitivity means somewhere compares
    naive/aware or wall-clock instead of instants."""
    close = _close_panel()
    relabeled = close.tz_convert("America/New_York")
    w_utc = low_vol_long(close)
    w_ny = low_vol_long(relabeled)
    w_ny.index = w_ny.index.tz_convert("UTC")
    pd.testing.assert_frame_equal(w_utc, w_ny)


def test_factor_column_order_invariance() -> None:
    """Shuffling panel column order must not change any name's weight — sensitivity
    means positional (iloc-style) indexing is leaking into label-keyed logic."""
    close = _close_panel()
    shuffled = close[["SPY", "AAPL", "MSFT"]]
    pd.testing.assert_frame_equal(low_vol_long(close), low_vol_long(shuffled)[close.columns])


def test_future_nan_must_not_rewrite_the_past() -> None:
    """Marking future cells NaN (a symbol halts / stops updating) must leave weights
    before the cutoff untouched — the missing-data variant of truncation invariance
    (catches centered fills and full-sample normalizations)."""
    close = _close_panel()
    cutoff = close.index[len(close) * 2 // 3]
    damaged = close.copy()
    damaged.loc[damaged.index > cutoff, "AAPL"] = float("nan")
    pd.testing.assert_frame_equal(
        low_vol_long(close).loc[:cutoff], low_vol_long(damaged).loc[:cutoff]
    )


def test_fee_increase_cannot_raise_the_report() -> None:
    """Costs must only ever subtract: the same weights at a higher fee cannot yield
    a higher total return. A violation is a sign error / double-negation in the
    cost line of the engine. Uses the SMA path because it actually turns over —
    the low-vol fixture book holds one name throughout (zero in-fold turnover, so
    fees are a no-op there; the turnover precondition below keeps this test from
    silently going vacuous)."""
    from quant.backtest.engine import VectorEngine
    from quant.strategy.adapter import strategy_signal_fn
    from quant.strategy.sma_crossover import SmaCrossover

    bars = _bars("SPY")
    close = pd.DataFrame({"SPY": bars.set_index("ts")["close"]})
    fn = strategy_signal_fn(SmaCrossover(20, 50), bars, code="SPY")
    totals = []
    for fee in (0.0, 0.002):
        port, weights, _r = VectorEngine().oos_returns(
            fn, {"close": close}, n_folds=5, embargo=5, fee=fee
        )
        assert float(weights.diff().abs().sum().sum()) > 0, "vacuous: no turnover"
        totals.append(float((1.0 + port).prod() - 1.0))
    assert totals[1] < totals[0], f"higher fee raised the report: {totals}"


def test_store_normalizes_disordered_and_duplicated_rows(tmp_path: Path) -> None:
    """A vendor page that arrives shuffled and with an overlapping (duplicate) tail
    must normalize to the same stored bars — order/dedup is the store's contract,
    so no ingest quirk can ever reach a backtest."""
    sym = Symbol.parse("us.stock.SPY")
    bars = _bars("SPY")
    messy = pd.concat([bars.sample(frac=1.0, random_state=7), bars.tail(30)])
    clean_store = DuckDBStore(path=tmp_path / "clean.duckdb")
    messy_store = DuckDBStore(path=tmp_path / "messy.duckdb")
    clean_store.write_bars(sym, "1d", bars)
    messy_store.write_bars(sym, "1d", messy)
    pd.testing.assert_frame_equal(
        clean_store.read_bars(sym, "1d").reset_index(drop=True),
        messy_store.read_bars(sym, "1d").reset_index(drop=True),
    )
