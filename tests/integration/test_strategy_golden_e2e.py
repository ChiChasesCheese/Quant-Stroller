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
import pytest

from quant.alpha.cross_section import low_vol_long
from quant.backtest.engine import VectorEngine
from quant.core.symbols import Symbol
from quant.data.artifacts import clean_panel
from quant.data.storage.csv_store import CsvBarStore
from quant.data.storage.duckdb_store import DuckDBStore
from quant.strategy.adapter import strategy_signal_fn
from quant.strategy.sma_crossover import SmaCrossover

FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "golden_store"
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
    # engine layer (cross-sectional) — regolded 2026-07-27 (qs-pbbj) from
    # 0efcad914eaa98e2 / 0.42999138 / 4.197445. VectorEngine used to compute fold turnover
    # as `w_test.diff().fillna(0)`, so the first bar of each of the 5 OOS folds — the bar
    # that actually builds or rolls the book — was traded for free. Turnover is now measured
    # against the book carried across the fold boundary, which can only ADD cost: total
    # return falls 0.43 -> 0.4286 at this fixture's 10bps fee. A backtest that stopped
    # subsidizing its own entries is a pipeline gain, not a regression.
    "engine/xs_oos_returns": "629803b83e2f84bd",
    "engine/xs_total_return": 0.42856322,
    "engine/xs_daily_mean_bps": 4.187505,
    # engine layer (single-asset strategy path) — same qs-pbbj regold; the weight digest is
    # UNCHANGED (positions identical), only the cost side moved: 0.00285275 -> 0.00185118,
    # i.e. exactly the 10bps entry into the 0/1 book that used to be free.
    "engine/sma_weights": "05f0a608af8dfaf8",
    "engine/sma_total_return": 0.00185118,
    # audit layer — the data-quality report on the fixture
    "audit/ok": True,
    "audit/checks": [
        ("schema", "ok"),
        ("sample_size", "ok"),
        ("ohlc_sanity", "ok"),
        ("constant_series", "ok"),
        ("staleness", "ok"),
        # regolded qs-m8ez: audit_bars gained quote_bounce (lag-1 return autocorrelation +
        # weekend-print share). SPY's own daily bars read **-0.1355** over this 8-year
        # fixture — genuinely, not as a defect: that is the documented post-2000 US index
        # reversal regime. The check WARNs precisely because a single series cannot tell
        # that apart from a noisy feed (EODHD's EURUSD reads -0.14 and IS a defect), so it
        # names the ambiguity instead of blocking. A WARN here is the correct reading of
        # the most liquid instrument in the world, not a false positive to tune away.
        ("quote_bounce", "warn"),
        ("outliers", "ok"),
        # regolded qs-3qyx: audit_bars gained a new ohlc_basis_consistency check (catches
        # open/close columns disagreeing on adjustment basis — the .baseline_cache
        # phantom-dividend bug qs-3qyx fixed). The AAPL/MSFT/SPY golden fixture is on one
        # consistent basis throughout, so this new check reports "ok" — a new field
        # appearing, not a behavior change to any prior check.
        ("ohlc_basis_consistency", "ok"),
        ("freshness_regimes", "ok"),
        ("calendar_gaps", "ok"),
    ],
    # gate layer — the verdict the researcher actually reads
    "gates/verdict": "REJECT",
    # Regolded qs-be5w, 0.585771 -> 0.357108: this fixture is a LONG-ONLY book, and financing on
    # its net exposure is now charged into the returns before any gate scores them, so this is an
    # excess Sharpe for the first time. **The charge is 0.229 of Sharpe** — on a fixture nobody
    # thought of as leveraged. That is the whole argument for the change: the money was always
    # being spent, it just was not being counted. Verdict is unchanged (REJECT); the only other
    # movement is financing_disclosure warn -> ok, because the cost it used to complain about is
    # now actually paid.
    "gates/sharpe": 0.357108,
    # regolded qs-d847: run_experiment now always appends a realized_beta advisory gate
    # (causal rolling beta report for cross-sectional L/S books). low_vol_long is
    # long-only here, so it is out of scope ("ok", not eligible) — verdict/Sharpe/every
    # other gate are byte-identical; this is the new field, not a behavior change.
    "gates/severities": [
        ("data_quality", "ok"),
        ("truncation_invariance", "ok"),
        ("deflated_sharpe", "fail"),
        ("crowding", "ok"),
        # regolded qs-qqk: run_experiment now always appends the scoring-coverage gate, so the
        # realized OOS interval (oos_start/oos_end) is on the record for every run — the panel's
        # span can no longer be mistaken for the scoring span. It only BLOCKS when the caller
        # declares `target_events`; this fixture declares none, so it is "ok". Verdict, Sharpe
        # and every other gate are byte-identical: a new field, not a behavior change.
        ("scoring_coverage", "ok"),
        ("realized_beta", "ok"),
        # qs-kuuy.6: run_experiment now emits the mandatory benchmark-relative tearsheet and its
        # report_gate (WARN-only). This is the new gate in the list, not a verdict change —
        # verdict stays REJECT and every prior gate is byte-identical.
        ("report_beta_dominated", "warn"),
        # qs-mrf2: ... and the financing disclosure that qualifies that Sharpe. low_vol_long is
        # fully invested long (net exposure ~+1.0) while the harness charges 0%/yr financing, so
        # 0.586 is NOT an excess Sharpe — WARN says so. Again a new advisory field: WARN never
        # blocks, verdict stays REJECT and every prior gate is byte-identical.
        # qs-be5w: was "warn" — the gate objected that a net-long book charged 0%/yr financing.
        # It is now charged, so there is nothing left to object to.
        ("financing_disclosure", "ok"),
    ],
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


def test_audit_layer_golden() -> None:
    """Pin the data-quality auditor's own report — a new check that starts flagging
    (or stops flagging) the fixture is a behavior change to review like any other."""
    from quant.data.quality import audit_bars

    rep = audit_bars(_bars("SPY"), symbol=Symbol.parse("us.stock.SPY"))
    got = {
        "audit/ok": rep.ok,
        "audit/checks": [(c.name, c.severity.value) for c in rep.checks],
    }
    want = {k: GOLDEN[k] for k in got}
    assert got == want, f"audit_bars behavior changed: {got}{REGOLD}"


def test_gate_report_golden(tmp_path: Path) -> None:
    """Pin the experiment chokepoint's verdict itself — THE strategy test report.

    run_experiment on the fixture must keep returning the same verdict, Sharpe and
    per-gate severities (n_trials pinned local via use_ledger_trials=False, ledger
    to tmp). The honest REJECT (deflated_sharpe fails on a 3-name fixture) is part
    of the golden: a change that suddenly "passes" the gate is as suspicious as one
    that breaks it."""
    from quant.experiment.harness import run_experiment

    close = clean_panel(_close_panel())[0]
    r = run_experiment(
        lambda b: low_vol_long(b["close"]),
        {"close": close},
        family="golden_e2e",
        lookback=60,
        holding=21,
        n_trials=1,
        ledger_root=tmp_path,
        fee_bps=10.0,
        exp_id="golden",
        use_ledger_trials=False,
    )
    got = {
        "gates/verdict": r.verdict,
        "gates/sharpe": round(r.sharpe, 6),
        "gates/severities": [(g.name, g.severity.value) for g in r.gates],
    }
    want = {k: GOLDEN[k] for k in got}
    assert got == want, f"gate report changed: {got}{REGOLD}"


@pytest.mark.parametrize("backend", ["duckdb", "parquet"])
def test_store_backend_must_not_change_the_report(tmp_path: Path, backend: str) -> None:
    """Round-tripping bars through any storage backend must be invisible downstream:
    same bars frame, same strategy report. Catches store-layer normalization drift
    (this matrix is what surfaced the DuckDB local-tz and volume-dtype bugs)."""
    from quant.data.storage.parquet_store import ParquetStore

    sym = Symbol.parse("us.stock.SPY")
    csv_bars = _bars("SPY")
    store = (
        DuckDBStore(path=tmp_path / "golden.duckdb")
        if backend == "duckdb"
        else ParquetStore(root=tmp_path / "pq")
    )
    store.write_bars(sym, "1d", csv_bars)
    rt_bars = store.read_bars(sym, "1d")
    pd.testing.assert_frame_equal(csv_bars.reset_index(drop=True), rt_bars.reset_index(drop=True))
    reports = []
    for bars in (csv_bars, rt_bars):
        close = pd.DataFrame({"SPY": bars.set_index("ts")["close"]})
        fn = strategy_signal_fn(SmaCrossover(20, 50), bars, code="SPY")
        port, _w, _r = VectorEngine().oos_returns(
            fn, {"close": close}, n_folds=5, embargo=5, fee=0.001
        )
        reports.append(_digest(port))
    assert reports[0] == reports[1], "storage backend changed the strategy report"


if __name__ == "__main__":  # regold helper: python tests/integration/test_strategy_golden_e2e.py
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
