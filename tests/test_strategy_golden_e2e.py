"""Strategy-level golden-master e2e: pin the whole data->strategy->backtest pipeline.

Why this exists (DATA_SOURCES_REPORT.html §4): a cleaning rule, a pipeline feature, or
a source/store swap can silently move every research number downstream. These tests run
real strategies over a FROZEN fixture and pin waypoint digests at each pipeline layer,
so any behavior change fails loudly — and fails *at the first layer that moved*, which
localizes the culprit (data vs cleaning vs factor vs engine).

The two failure signals are deliberately separated:

* ``test_fixture_frozen`` — the *input* moved (someone regenerated the fixture);
* the waypoint tests — the *logic* moved while the input provably did not.

Regolding ritual: a red waypoint after an intentional change (new cleaning rule, engine
fix) is a feature, not flake — update GOLDEN in the SAME PR and say why in the commit
message, so the number shift is visible in review. Never loosen a digest to "make CI
green"; every golden update is a claim that the new numbers are more right.

Determinism: goldens are exact strings of values rounded to 1e-8 before hashing — pure
pandas/numpy arithmetic on locked deps is bit-stable at that precision across platforms.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from quant.alpha.cross_section import low_vol_long
from quant.backtest.engine import VectorEngine
from quant.core.symbols import Symbol
from quant.data.artifacts import clean_panel
from quant.data.storage.csv_store import CsvBarStore
from quant.data.storage.duckdb_store import DuckDBStore
from quant.strategy.adapter import strategy_signal_fn
from quant.strategy.sma_crossover import SmaCrossover

FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "golden_store"
CODES = ["AAPL", "MSFT", "SPY"]

REGOLD = (
    "\nIntentional pipeline change? Update GOLDEN in this same PR and explain the "
    "shift in the commit message. Never loosen a digest just to pass CI."
)


def _digest(df: pd.DataFrame | pd.Series) -> str:
    frame = df.to_frame() if isinstance(df, pd.Series) else df
    hashed = pd.util.hash_pandas_object(frame.round(8).fillna(0.0), index=True)
    return hashlib.sha256(hashed.to_numpy().tobytes()).hexdigest()[:16]


def _bars(code: str) -> pd.DataFrame:
    return CsvBarStore(root=FIXTURE_ROOT).read_bars(Symbol.parse(f"us.stock.{code}"), "1d")


def _close_panel() -> pd.DataFrame:
    frames = {c: _bars(c).set_index("ts")["close"] for c in CODES}
    return pd.DataFrame(frames)


GOLDEN = {
    # input layer — the frozen fixture itself (regolded 2026-07-06: store read
    # contract now normalizes volume to float64; downstream layers unmoved)
    "bars/AAPL": "f6fa0d1613c7656a",
    "bars/MSFT": "be64991f1cfa1f0f",
    "bars/SPY": "05431035056acce9",
    # cleaning layer
    "clean/panel": "4bb58f1c13000002",
    "clean/n_removed": 0,
    "clean/dropped": [],
    # factor layer
    "factor/low_vol_weights": "77209d67e67ffcbb",
    "factor/nonzero_cells": 1950,
    # engine layer (cross-sectional)
    "engine/xs_oos_returns": "0efcad914eaa98e2",
    "engine/xs_total_return": 0.42999138,
    "engine/xs_daily_mean_bps": 4.197445,
    # engine layer (single-asset strategy path)
    "engine/sma_weights": "05f0a608af8dfaf8",
    "engine/sma_total_return": 0.00285275,
}


def test_fixture_frozen() -> None:
    """The fixture is immutable by contract — regenerating it invalidates every
    golden below, which must be done deliberately in one reviewed PR."""
    got = {f"bars/{c}": _digest(_bars(c)) for c in CODES}
    want = {k: v for k, v in GOLDEN.items() if k.startswith("bars/")}
    assert got == want, f"fixture bars changed: {got}{REGOLD}"


def test_cleaning_layer_golden() -> None:
    cleaned, n_removed, dropped = clean_panel(_close_panel())
    got = {
        "clean/panel": _digest(cleaned),
        "clean/n_removed": n_removed,
        "clean/dropped": dropped,
    }
    want = {k: GOLDEN[k] for k in got}
    assert got == want, f"clean_panel behavior changed: {got}{REGOLD}"


def test_factor_layer_golden() -> None:
    weights = low_vol_long(clean_panel(_close_panel())[0])
    got = {
        "factor/low_vol_weights": _digest(weights),
        "factor/nonzero_cells": int((weights != 0).to_numpy().sum()),
    }
    want = {k: GOLDEN[k] for k in got}
    assert got == want, f"factor weights changed: {got}{REGOLD}"


def test_cross_section_engine_golden() -> None:
    close = clean_panel(_close_panel())[0]
    port, _weights, _rets = VectorEngine().oos_returns(
        lambda bundle: low_vol_long(bundle["close"]),
        {"close": close},
        n_folds=5,
        embargo=5,
        fee=0.001,
    )
    total = float((1.0 + port).prod() - 1.0)
    got = {
        "engine/xs_oos_returns": _digest(port),
        "engine/xs_total_return": round(total, 8),
        "engine/xs_daily_mean_bps": round(float(port.mean()) * 1e4, 6),
    }
    want = {k: GOLDEN[k] for k in got}
    assert got == want, f"cross-sectional OOS result changed: {got}{REGOLD}"


def test_single_asset_strategy_golden() -> None:
    bars = _bars("SPY")
    close = pd.DataFrame({"SPY": bars.set_index("ts")["close"]})
    fn = strategy_signal_fn(SmaCrossover(20, 50), bars, code="SPY")
    port, weights, _rets = VectorEngine().oos_returns(
        fn, {"close": close}, n_folds=5, embargo=5, fee=0.001
    )
    got = {
        "engine/sma_weights": _digest(weights),
        "engine/sma_total_return": round(float((1.0 + port).prod() - 1.0), 8),
    }
    want = {k: GOLDEN[k] for k in got}
    assert got == want, f"single-asset strategy result changed: {got}{REGOLD}"


def test_store_backend_must_not_change_the_report(tmp_path: Path) -> None:
    """Swapping the storage backend (CSV -> DuckDB) must be invisible downstream:
    same bars, same strategy report. Catches store-layer normalization drift; the
    same harness is the extension point for source-swap equivalence (EODHD vs
    Yahoo fixtures) once the EODHD L1 adapter lands."""
    sym = Symbol.parse("us.stock.SPY")
    csv_bars = _bars("SPY")
    duck = DuckDBStore(path=tmp_path / "golden.duckdb")
    duck.write_bars(sym, "1d", csv_bars)
    duck_bars = duck.read_bars(sym, "1d")
    pd.testing.assert_frame_equal(csv_bars.reset_index(drop=True), duck_bars.reset_index(drop=True))
    reports = []
    for bars in (csv_bars, duck_bars):
        close = pd.DataFrame({"SPY": bars.set_index("ts")["close"]})
        fn = strategy_signal_fn(SmaCrossover(20, 50), bars, code="SPY")
        port, _w, _r = VectorEngine().oos_returns(
            fn, {"close": close}, n_folds=5, embargo=5, fee=0.001
        )
        reports.append(_digest(port))
    assert reports[0] == reports[1], "storage backend changed the strategy report"


if __name__ == "__main__":  # regold helper: python tests/test_strategy_golden_e2e.py
    close = clean_panel(_close_panel())[0]
    cleaned, n_removed, dropped = clean_panel(_close_panel())
    weights = low_vol_long(cleaned)
    port, w, _ = VectorEngine().oos_returns(
        lambda b: low_vol_long(b["close"]),
        {"close": close},
        n_folds=5,
        embargo=5,
        fee=0.001,
    )
    bars_spy = _bars("SPY")
    fn = strategy_signal_fn(SmaCrossover(20, 50), bars_spy, code="SPY")
    sport, sw, _ = VectorEngine().oos_returns(
        fn,
        {"close": pd.DataFrame({"SPY": bars_spy.set_index("ts")["close"]})},
        n_folds=5,
        embargo=5,
        fee=0.001,
    )
    print("GOLDEN = {")
    for c in CODES:
        print(f'    "bars/{c}": "{_digest(_bars(c))}",')
    print(f'    "clean/panel": "{_digest(cleaned)}",')
    print(f'    "clean/n_removed": {n_removed},')
    print(f'    "clean/dropped": {dropped},')
    print(f'    "factor/low_vol_weights": "{_digest(weights)}",')
    print(f'    "factor/nonzero_cells": {int((weights != 0).to_numpy().sum())},')
    print(f'    "engine/xs_oos_returns": "{_digest(port)}",')
    print(f'    "engine/xs_total_return": {round(float((1.0 + port).prod() - 1.0), 8)},')
    print(f'    "engine/xs_daily_mean_bps": {round(float(port.mean()) * 1e4, 6)},')
    print(f'    "engine/sma_weights": "{_digest(sw)}",')
    print(f'    "engine/sma_total_return": {round(float((1.0 + sport).prod() - 1.0), 8)},')
    print("}")
