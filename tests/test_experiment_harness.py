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


def test_harness_charges_cumulative_trials_across_runs(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # The DSR gate must remember history: re-running the same family charges the ledger's
    # cumulative trials on top of the passed n_trials, so the bar only ever rises. On a fresh
    # ledger the first run is charged exactly what was passed (no-history => unchanged).
    from quant.experiment.ledger import load_ledger

    bundle = {"close": _panel()}
    common = dict(family="mom", lookback=20, holding=5, n_trials=1, ledger_root=tmp_path)
    first = run_experiment(momentum_weights, bundle, **common)  # type: ignore[arg-type]
    second = run_experiment(momentum_weights, bundle, **common)  # type: ignore[arg-type]
    led = load_ledger(tmp_path).set_index("exp_id")
    assert led.loc[first.exp_id, "n_trials"] == 1  # fresh ledger: behavior unchanged
    assert led.loc[second.exp_id, "n_trials"] == 2  # 1 prior run + this call's 1
    dsr = next(g for g in second.gates if g.name == "deflated_sharpe")
    assert dsr.detail["n_trials"] == 2  # the gate judged the cumulative N


def test_harness_uses_measured_sr_std_once_family_has_history(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # With >= 5 prior runs of the family on the ledger, the DSR gate's trials_sr_std switches
    # from the null approximation to the MEASURED dispersion of the family's recorded Sharpes,
    # and the gate detail says so (auditable deflation).
    from quant.experiment.ledger import record

    sharpes = [0.1, 0.5, -0.2, 0.9, 0.3]
    for i, s in enumerate(sharpes):
        record({"exp_id": f"h{i}", "family": "mom", "sharpe": s, "n_trials": 1}, root=tmp_path)
    res = run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
    )
    dsr = next(g for g in res.gates if g.name == "deflated_sharpe")
    assert dsr.detail["trials_sr_std_source"] == "measured"
    assert dsr.detail["trials_sr_std"] == pytest.approx(pd.Series(sharpes).std(ddof=1))
    assert dsr.detail["n_trials"] == 6  # 5 prior + this run


def test_harness_records_dsr_prob_for_the_scoreboard(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # the ledger row carries the run's DSR probability, so the scoreboard can show
    # 「累计 N + 当前 DSR」 per family without re-running the experiment.
    from quant.experiment.ledger import load_ledger, scoreboard

    res = run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
    )
    dsr = next(g for g in res.gates if g.name == "deflated_sharpe")
    led = load_ledger(tmp_path)
    assert float(led.loc[0, "dsr_prob"]) == pytest.approx(dsr.detail["prob"])
    sb = scoreboard(led)
    assert float(sb.loc[0, "dsr_prob"]) == pytest.approx(dsr.detail["prob"])
    assert int(sb.loc[0, "cum_trials"]) == 3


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


def test_harness_named_market_applies_measured_cost_by_default(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # The "全聚德" global default: naming a market with no explicit fee_bps charges that market's
    # config-default measured cost (cn.stock central ~21bps), NOT the academic 5.0 — so the realized
    # OOS returns differ from an explicit fee_bps=5.0 run. Making a market's real cost the default
    # is the whole point; the escape hatch is passing fee_bps explicitly.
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
