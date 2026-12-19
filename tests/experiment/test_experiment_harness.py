from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.experiment.harness import ExperimentResult, run_experiment


def _panel(n: int = 800, cols: int = 6, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def momentum_weights(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    r = close.pct_change(20, fill_method=None)
    top = r.rank(axis=1, ascending=False) <= 2
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def leaky_weights(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    top = bundle["close"].shift(-1).rank(axis=1, ascending=False) <= 2  # peeks ahead
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def long_short_weights(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    r = bundle["close"].pct_change(20, fill_method=None)
    hi = (r.rank(axis=1, ascending=False) <= 2).astype(float)
    lo = (r.rank(axis=1, ascending=True) <= 2).astype(float)
    return (hi / 2 - lo / 2).fillna(0.0)  # long winners, short losers


def test_harness_runs_and_records(tmp_path) -> None:  # type: ignore[no-untyped-def]
    res = run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
    )
    assert isinstance(res, ExperimentResult)
    assert res.verdict in {"PASS", "REJECT"}
    assert (tmp_path / f"{res.exp_id}.parquet").exists()  # ledgered


def test_harness_exposes_trade_stats_from_oos_weights(tmp_path) -> None:  # type: ignore[no-untyped-def]
    res = run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
    )
    stats = res.detail["trades"]  # trade-quality stats derived from realized OOS weights
    assert set(stats) >= {
        "n_trades",
        "win_rate",
        "profit_factor",
        "expectancy",
        "avg_bars",
        "best",
        "worst",
    }
    assert stats["n_trades"] > 0  # momentum holds names => some trades exist
    assert 0.0 <= stats["win_rate"] <= 1.0
    # gates/verdict are unchanged by the added derivation
    assert res.detail["max_dd"] <= 0.0


def test_harness_writes_trade_stats_into_ledger(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import quant.experiment.ledger as ledger

    res = run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
    )
    row = ledger.load_ledger(tmp_path).iloc[0]
    stats = res.detail["trades"]
    for key, value in stats.items():
        col = f"trade_{key}"
        assert col in row.index
        if value in (float("inf"), float("-inf")):
            assert row[col] == value
        else:
            assert row[col] == pytest.approx(value)


def test_harness_rejects_lookahead(tmp_path) -> None:  # type: ignore[no-untyped-def]
    res = run_experiment(
        leaky_weights,
        {"close": _panel()},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
    )
    assert res.verdict == "REJECT"
    assert any(g.name == "truncation_invariance" and g.severity.value == "fail" for g in res.gates)


def test_harness_rejects_corrupt_data(tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = _panel()
    p.iloc[400, 0] = p.iloc[399, 0] * 6.0  # uncleaned spike reaching the harness
    res = run_experiment(
        momentum_weights,
        {"close": p},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
    )
    assert res.verdict == "REJECT"
    assert any(g.name == "data_quality" and g.severity.value == "fail" for g in res.gates)


def test_harness_market_flags_unshortable_shorts(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # naming a no-short market makes the harness reject a long/short signal up front
    res = run_experiment(
        long_short_weights,
        {"close": _panel()},
        family="ls",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
        market="cn.stock",
    )
    assert res.verdict == "REJECT"
    assert any(g.name == "trade_mode" and g.severity.value == "fail" for g in res.gates)


def test_harness_market_ok_for_long_only(tmp_path) -> None:  # type: ignore[no-untyped-def]
    res = run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
        market="cn.stock",
    )
    tm = [g for g in res.gates if g.name == "trade_mode"]
    assert tm and tm[0].severity.value == "ok"


def test_harness_records_market_in_ledger(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The gated market must land in the ledger row so scoreboards/reports can group
    by market without re-parsing exp_ids."""
    import pandas as pd

    run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
        market="cn.stock",
        exp_id="mkt_test",
    )
    row = pd.read_parquet(tmp_path / "mkt_test.parquet").iloc[0]
    assert row["market"] == "cn.stock"


def test_harness_no_market_skips_trade_mode_gate(tmp_path) -> None:  # type: ignore[no-untyped-def]
    res = run_experiment(
        long_short_weights,
        {"close": _panel()},
        family="ls",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
    )
    assert not any(g.name == "trade_mode" for g in res.gates)  # opt-in: no market -> no check


def test_harness_market_auto_applies_structure_enforcement(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Naming a no-short market is the single source: run_experiment auto-applies the same
    # MarketStructure.enforce on the traded book that you'd otherwise have to pass a second
    # time as construct=MarketStructure.from_market(...).as_construct(). The realized OOS
    # returns must be identical to the explicit-construct path (locality: market named once).
    from quant.core.market_structure import MarketStructure

    bundle = {"close": _panel()}
    # fee_bps pinned so this isolates ENFORCEMENT: naming a market now also applies that market's
    # measured cost by default, which the explicit-construct path (no market=) would not — so we
    # fix the cost on both sides to compare only the enforced book.
    common = dict(
        family="ls", lookback=20, holding=5, n_trials=3, periods_per_year=243, fee_bps=5.0
    )
    auto = run_experiment(
        long_short_weights,
        bundle,
        market="cn.stock",
        ledger_root=tmp_path,
        **common,  # type: ignore[arg-type]
    )
    explicit = run_experiment(
        long_short_weights,
        bundle,
        ledger_root=tmp_path,
        construct=MarketStructure.from_market("cn.stock").as_construct(),
        **common,  # type: ignore[arg-type]
    )
    pd.testing.assert_series_equal(auto.detail["oos_returns"], explicit.detail["oos_returns"])


def test_harness_permissive_market_enforce_is_noop(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # A permissive market (US: allow_short + no price limit) makes the auto-enforce a no-op, so
    # market="us.stock" produces byte-identical realized OOS returns to passing no market at all.
    bundle = {"close": _panel()}
    # fee_bps pinned so the comparison isolates ENFORCEMENT (a no-op for permissive US), not the
    # per-market default cost that naming us.stock would otherwise apply.
    common = dict(
        family="mom", lookback=20, holding=5, n_trials=3, ledger_root=tmp_path, fee_bps=5.0
    )
    mkt = run_experiment(momentum_weights, bundle, market="us.stock", **common)  # type: ignore[arg-type]
    nomkt = run_experiment(momentum_weights, bundle, **common)  # type: ignore[arg-type]
    pd.testing.assert_series_equal(mkt.detail["oos_returns"], nomkt.detail["oos_returns"])


def test_harness_auto_enforce_exempts_hedge_cols(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # A long basket + a short *declared hedge* leg in a no-short market: the auto-enforce must
    # leave the hedge short (a futures hedge in a shortable venue), so its short P&L survives —
    # the realized OOS returns differ from the un-exempt run where the hedge short is clipped.
    def long_with_short_hedge(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = b["close"]
        w = pd.DataFrame(0.0, index=c.index, columns=c.columns)
        nonhedge = [col for col in c.columns if col != "S0"]
        w[nonhedge] = 1.0 / len(nonhedge)
        w["S0"] = -1.0  # short the declared hedge leg
        return w

    common = dict(
        family="h", lookback=20, holding=5, n_trials=3, ledger_root=tmp_path, periods_per_year=243
    )
    exempt = run_experiment(
        long_with_short_hedge,
        {"close": _panel()},
        market="cn.stock",
        hedge_cols=["S0"],
        **common,  # type: ignore[arg-type]
    )
    clipped = run_experiment(
        long_with_short_hedge,
        {"close": _panel()},
        market="cn.stock",
        **common,  # type: ignore[arg-type]
    )
    # hedge exempt -> its short survives auto no-short enforce -> different realized OOS returns
    assert not np.allclose(
        exempt.detail["oos_returns"].to_numpy(), clipped.detail["oos_returns"].to_numpy()
    )
    # and the gate passes when the only short is the declared hedge
    tm = next(g for g in exempt.gates if g.name == "trade_mode")
    assert tm.severity.value == "ok"


def test_harness_market_auto_enforce_keeps_gate_on_intended_direction(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # The auto-enforce must NOT defang the trade_mode guardrail: even though the engine now
    # trades the enforced (long-only) book, the gate still judges the *intended* L/S direction
    # and FAILs — otherwise a short-the-bottom A-share factor would silently pass as long-only.
    res = run_experiment(
        long_short_weights,
        {"close": _panel()},
        family="ls",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
        market="cn.stock",
    )
    assert res.verdict == "REJECT"
    assert any(g.name == "trade_mode" and g.severity.value == "fail" for g in res.gates)


def test_harness_annualizes_from_market_calendar(tmp_path) -> None:  # type: ignore[no-untyped-def]
    bundle = {"close": _panel()}
    # fee_bps pinned so this isolates ANNUALIZATION only: naming crypto.spot would otherwise also
    # swap in that market's measured default cost, changing the returns before annualization.
    common = dict(family="m", lookback=20, holding=5, n_trials=3, ledger_root=tmp_path, fee_bps=5.0)
    # crypto.spot calendar is 24x7 -> 365: auto-derived annualization == explicit 365
    auto = run_experiment(momentum_weights, bundle, market="crypto.spot", **common)  # type: ignore[arg-type]
    explicit = run_experiment(momentum_weights, bundle, periods_per_year=365, **common)  # type: ignore[arg-type]
    assert abs(auto.sharpe - explicit.sharpe) < 1e-9
    # ... and that differs from the 252 default (no market)
    default = run_experiment(momentum_weights, bundle, **common)  # type: ignore[arg-type]
    assert abs(auto.sharpe - default.sharpe) > 1e-6


def test_harness_emits_mandatory_tearsheet_and_report_gate(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # qs-kuuy.6: every gated strategy MUST carry the standardized benchmark-relative Tearsheet
    # in detail["tearsheet"] (full standard field set) and the WARN-only report_beta_dominated
    # gate must be appended — without ever flipping the PASS/REJECT verdict.
    res = run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
    )
    ts = res.detail["tearsheet"]
    # the whole standard set travels with the report (comparability): return / risk /
    # risk-adjusted / the mandatory benchmark-relative half / the honesty count.
    assert set(ts) >= {
        "family",
        "benchmark",
        "cagr",
        "ann_vol",
        "sharpe",
        "sortino",
        "calmar",
        "max_drawdown",
        "var_95",
        "cvar_95",
        "beta",
        "alpha_ann",
        "information_ratio",
        "alpha_sharpe",
        "correlation",
        "n_trials",
        "n_obs",
        "beta_dominated",
    }
    # the report_gate landed in the gate list, and it is WARN-only (never FAIL)
    report_gates = [g for g in res.gates if g.name == "report_beta_dominated"]
    assert len(report_gates) == 1
    assert report_gates[0].severity.value in {"warn", "ok"}

    # qs-kuuy: the standard report must be QUERYABLE — the numeric fields are flattened into
    # the ledger row as ts_*, so a scoreboard can rank on ALPHA, not an absolute Sharpe that
    # may be mostly beta. A report that only lives in memory is not a standard.
    from quant.experiment.ledger import load_ledger

    row = load_ledger(tmp_path)
    assert len(row) == 1
    cols = set(row.columns)
    assert {"ts_beta", "ts_alpha_ann", "ts_information_ratio", "ts_alpha_sharpe"} <= cols
    assert {"ts_var_95", "ts_cvar_95", "ts_sharpe", "ts_beta_dominated"} <= cols
    # WARN-only: the tearsheet gate does not change the verdict (only Severity.FAIL blocks)
    assert res.verdict in {"PASS", "REJECT"}
    assert not any(
        g.name == "report_beta_dominated" and g.severity.value == "fail" for g in res.gates
    )


def test_harness_discloses_net_exposure_from_the_realized_weights(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # qs-mrf2: how much capital the book tied up is MEASURED from the realized OOS weights, never
    # declared by the caller — the C7 FP-BAB lead reported +4.88%/yr on a +0.635 net-long book with
    # a zero financing charge, and nothing in the pipeline said so. Long-only momentum runs net
    # +1.0 by construction; the dollar-neutral L/S book runs ~0.0 and IS self-financing.
    from quant.core.audit import Severity
    from quant.experiment.ledger import load_ledger

    common = dict(lookback=20, holding=5, n_trials=3)
    long_only = run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom",
        ledger_root=tmp_path / "lo",
        **common,  # type: ignore[arg-type]
    )
    ts = long_only.detail["tearsheet"]
    assert ts["net_exposure"] == pytest.approx(1.0, abs=0.02)  # fully invested, all long
    # qs-be5w flipped this block from pinning the DEFECT to pinning the FIX. It used to assert
    # `financing_rate == 0.0` and `financing_undisclosed is True` and a WARN — i.e. it pinned the
    # fact that a fully-invested book paid nothing to borrow and the gate merely grumbled. Now the
    # charge is taken out of the returns before anything scores them, so the rate is real, the
    # book is no longer "undisclosed", and the gate has nothing left to warn about.
    assert ts["financing_rate"] > 0.0, "a net-long book must be charged a real rate"
    assert ts["financing_undisclosed"] is False
    fin = [g for g in long_only.gates if g.name == "financing_disclosure"]
    assert len(fin) == 1 and fin[0].severity is Severity.OK
    assert "+1.00" in fin[0].message  # the size is still in the message, not buried
    # queryable, like the rest of the standard report
    assert load_ledger(tmp_path / "lo")["ts_net_exposure"].iloc[0] == pytest.approx(1.0, abs=0.02)

    neutral = run_experiment(
        long_short_weights,
        {"close": _panel()},
        family="ls",
        ledger_root=tmp_path / "ls",
        **common,  # type: ignore[arg-type]
    )
    assert neutral.detail["tearsheet"]["net_exposure"] == pytest.approx(0.0, abs=0.02)
    assert neutral.detail["tearsheet"]["financing_undisclosed"] is False
    fin_n = [g for g in neutral.gates if g.name == "financing_disclosure"]
    assert len(fin_n) == 1 and fin_n[0].severity is Severity.OK
    # WARN-only: disclosure never flips a verdict (only Severity.FAIL blocks)
    assert not any(
        g.name == "financing_disclosure" and g.severity is Severity.FAIL for g in long_only.gates
    )


def test_harness_named_market_applies_measured_cost_by_default(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # The blanket ("Quanjude") global default: naming a market with no explicit fee_bps charges that
    # market's config-default measured cost (cn.stock central ~21bps), NOT the academic 5.0 — so the
    # realized OOS returns differ from an explicit fee_bps=5.0 run. Making a market's real cost the
    # default is the whole point; the escape hatch is passing fee_bps explicitly.
    from quant.core.cost_model import cost_bps

    bundle = {"close": _panel()}
    common = dict(family="m", lookback=20, holding=5, n_trials=3, ledger_root=tmp_path)
    auto = run_experiment(momentum_weights, bundle, market="cn.stock", **common)  # type: ignore[arg-type]
    flat5 = run_experiment(momentum_weights, bundle, market="cn.stock", fee_bps=5.0, **common)  # type: ignore[arg-type]
    scen = run_experiment(
        momentum_weights,
        bundle,
        market="cn.stock",
        fee_bps=cost_bps("cn.stock", "central"),
        **common,
    )  # type: ignore[arg-type]
    # measured cn central (~21bps) != 5bps -> auto differs from flat-5 ...
    assert not np.allclose(
        auto.detail["oos_returns"].to_numpy(), flat5.detail["oos_returns"].to_numpy()
    )
    # ... and equals an explicit central-cost run (the config default IS central)
    pd.testing.assert_series_equal(auto.detail["oos_returns"], scen.detail["oos_returns"])
