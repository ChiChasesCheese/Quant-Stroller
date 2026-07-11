"""End-to-end validation of the FOMC-cycle drift strategy on US broad-market ETFs.

Follows the routine's disciplinary requirements: (i) at least two traditional-
market symbols in the headline; (ii) 5+ years; (iii) 70/30 + 5-fold OOS with
per-fold Sharpe reported (never just the mean); (iv) 2x-cost robustness;
(v) parameter stability; (vi) regime decomposition; (vii) correlation with
existing books; (viii) honest multiple-testing haircut.

We test three variants of the Cieslak-Morse-Vissing-Jorgensen (2019) signal
on the equal-weight basket of SPY / QQQ / IWM / DIA:

    A. LONG-EVEN-WEEKS
       State = 1 iff current trading day is in an "even" FOMC cycle week
       (0, 2, 4). Flat otherwise. This is the paper's contract.

    B. LONG-EVEN-SHORT-ODD (long/short version)
       State = +1 in even weeks, -1 in odd (-1, 1, 3, 5). Dollar-neutral
       across the cycle (roughly half long, half short). Same signal
       source; different exposure profile.

    C. BUY-AND-HOLD (control)
       Long always. The baseline the paper compares against.

Each strategy is evaluated on the equal-weight basket at fee = 0, 5, 10 bps
per side. The last is the routine's 2x cost robustness check. Turnover is
low (~two flips per FOMC cycle x~8 cycles/year x2 sides = ~32
transactions/year per ETF, so ~64bps of drag at 10 bps/side).

Parts:
    Part 1: raw decomposition — even weeks vs odd weeks (buy-and-hold, no cost).
    Part 2: strategies vs buy-and-hold at 3 cost levels.
    Part 3: 5-fold expanding OOS for strategy A at each cost level.
    Part 4: 70/30 train/test split for strategy A at 5bps.
    Part 5: regime split (2008 GFC, 2020-2021, 2022 hike, post-2023) at 5bps.
    Part 6: parameter neighbours (which even weeks?) at 5bps.
    Part 7: run_experiment DSR verdict — the harness gate.
    Part 8: correlation vs SPY buy-and-hold.

Run:
    uv run python research/fomc_cycle_e2e.py
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.fomc_calendar import cycle_week, fomc_dates, is_even_week
from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment

STORE = CsvBarStore(root="market_data")
UNIVERSE = ("SPY", "QQQ", "IWM", "DIA")  # 4 traditional US broad-market ETFs
LEDGER = Path("research/ledger")
NOTE_JSON = Path("research/fomc_cycle_results.json")


def load_close_panel() -> pd.DataFrame:
    """Return a close panel aligned on shared trading days (UTC index)."""
    closes: dict[str, pd.Series] = {}
    for t in UNIVERSE:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if df.empty:
            raise RuntimeError(f"missing bars for {t}")
        closes[t] = df.set_index("ts")["close"].astype(float)
    c = pd.DataFrame(closes).sort_index().dropna(how="any")
    return c


def close_to_close_returns(close: pd.DataFrame) -> pd.DataFrame:
    return close.pct_change(fill_method=None)


def basket_equal_weight(r: pd.DataFrame) -> pd.Series:
    return r.mean(axis=1)


def _sharpe(rets: pd.Series, ppy: int = 252) -> float:
    r = rets.dropna()
    if r.std() == 0 or len(r) < 2:
        return 0.0
    return float(r.mean() / r.std() * np.sqrt(ppy))


def _annualised_return(rets: pd.Series, ppy: int = 252) -> float:
    r = rets.dropna()
    if r.empty:
        return 0.0
    eq = (1.0 + r).cumprod()
    return float(eq.iloc[-1] ** (ppy / len(r)) - 1.0)


def _maxdd(rets: pd.Series) -> float:
    eq = (1.0 + rets.fillna(0.0)).cumprod()
    if eq.empty:
        return 0.0
    return float((eq / eq.cummax() - 1.0).min())


def signed_state(
    trading_days: pd.DatetimeIndex,
    *,
    long_weeks: tuple[int, ...] = (0, 2, 4),
    short_weeks: tuple[int, ...] = (),
) -> pd.Series:
    """State as ±1 or 0.

    +1 on trading days in ``long_weeks``, -1 on trading days in ``short_weeks``,
    0 otherwise (or where the cycle week is undefined).
    """
    w = cycle_week(trading_days)
    state = np.zeros(len(trading_days), dtype=float)
    long_mask = w.isin([float(x) for x in long_weeks]).to_numpy()
    short_mask = w.isin([float(x) for x in short_weeks]).to_numpy()
    state[long_mask] = 1.0
    state[short_mask] = -1.0
    return pd.Series(state, index=trading_days, name="fomc_state")


def strategy_returns(
    total_returns: pd.DataFrame,
    state: pd.Series,
    fee_per_side_bps: float,
) -> pd.Series:
    """Basket close-to-close return of a state-gated strategy.

    ``state`` is a per-day ±1/0 series broadcast to all basket names.
    Transaction cost: when |state_t| != |state_{t-1}|, we book
    (fee_bps / 10000) * (|state_t - state_{t-1}|) as drag.

    Portfolio return per day = state_{t-1} * mean(basket_returns) - cost_t
    (the -1 shift enforces causality: today's state was chosen from
    yesterday's close.)
    """
    basket_r = basket_equal_weight(total_returns.fillna(0.0))
    st = state.reindex(basket_r.index).fillna(0.0)
    prev = st.shift(1).fillna(0.0)
    fee_frac = fee_per_side_bps / 10_000.0
    turnover = (st - prev).abs()  # 0, 1, or 2 (flip)
    return prev * basket_r - turnover * fee_frac


def buy_and_hold_returns(total_returns: pd.DataFrame, fee_per_side_bps: float) -> pd.Series:
    r = basket_equal_weight(total_returns).copy()
    if not r.empty:
        r.iloc[0] = r.iloc[0] - fee_per_side_bps / 10_000.0
    return r


def n_fold_expanding(rets: pd.Series, n_folds: int = 5, ppy: int = 252) -> list[dict[str, float]]:
    r = rets.dropna()
    if len(r) < n_folds:
        return []
    fold_size = len(r) // n_folds
    out: list[dict[str, float]] = []
    for f in range(n_folds):
        start = f * fold_size
        end = (f + 1) * fold_size if f < n_folds - 1 else len(r)
        fold_r = r.iloc[start:end]
        out.append(
            {
                "fold": f + 1,
                "start": str(fold_r.index[0].date()),
                "end": str(fold_r.index[-1].date()),
                "sharpe": _sharpe(fold_r, ppy),
                "ann_return": _annualised_return(fold_r, ppy),
                "max_dd": _maxdd(fold_r),
            }
        )
    return out


def train_test_70_30(rets: pd.Series, ppy: int = 252) -> tuple[dict[str, float], dict[str, float]]:
    r = rets.dropna()
    split = int(len(r) * 0.7)
    tr, te = r.iloc[:split], r.iloc[split:]
    return (
        {
            "start": str(tr.index[0].date()),
            "end": str(tr.index[-1].date()),
            "sharpe": _sharpe(tr, ppy),
            "ann_return": _annualised_return(tr, ppy),
            "max_dd": _maxdd(tr),
        },
        {
            "start": str(te.index[0].date()),
            "end": str(te.index[-1].date()),
            "sharpe": _sharpe(te, ppy),
            "ann_return": _annualised_return(te, ppy),
            "max_dd": _maxdd(te),
        },
    )


def regime_split(rets: pd.Series, ppy: int = 252) -> dict[str, dict[str, float]]:
    r = rets.dropna()

    def slice_stats(a: pd.Timestamp, b: pd.Timestamp) -> dict[str, float]:
        sub = r.loc[a:b]
        if sub.empty:
            return {"sharpe": 0.0, "ann_return": 0.0, "max_dd": 0.0, "n_days": 0.0}
        return {
            "sharpe": _sharpe(sub, ppy),
            "ann_return": _annualised_return(sub, ppy),
            "max_dd": _maxdd(sub),
            "n_days": float(len(sub)),
        }

    return {
        "gfc_2008": slice_stats(
            pd.Timestamp("2008-01-01", tz="UTC"),
            pd.Timestamp("2009-12-31", tz="UTC"),
        ),
        "post_qe_2013_2019": slice_stats(
            pd.Timestamp("2013-01-01", tz="UTC"),
            pd.Timestamp("2019-12-31", tz="UTC"),
        ),
        "covid_and_rally_2020_2021": slice_stats(
            pd.Timestamp("2020-01-01", tz="UTC"),
            pd.Timestamp("2021-12-31", tz="UTC"),
        ),
        "hike_bear_2022": slice_stats(
            pd.Timestamp("2022-01-01", tz="UTC"),
            pd.Timestamp("2022-12-31", tz="UTC"),
        ),
        "post_2023": slice_stats(
            pd.Timestamp("2023-01-01", tz="UTC"),
            pd.Timestamp("2026-06-30", tz="UTC"),
        ),
    }


PARAM_NEIGHBOURS: tuple[tuple[int, ...], ...] = (
    (0, 2, 4),  # canonical Cieslak et al.
    (0, 2),  # first two even weeks only
    (2, 4),  # weeks 2 and 4 (skip week 0's noise)
    (0, 2, 4, -1),  # include pre-FOMC week
    (0, 4),  # extreme neighbours
)


def parameter_stability(total_r: pd.DataFrame, fee: float) -> list[dict[str, float | str]]:
    out: list[dict[str, float | str]] = []
    for weeks in PARAM_NEIGHBOURS:
        state = signed_state(total_r.index, long_weeks=weeks)
        r = strategy_returns(total_r, state, fee)
        out.append(
            {
                "long_weeks": "+".join(str(w) for w in weeks),
                "sharpe": _sharpe(r),
                "ann_return": _annualised_return(r),
                "max_dd": _maxdd(r),
                "avg_exposure": float(state.abs().mean()),
            }
        )
    return out


def correlation_vs_spy_buy_hold(strategy_rets: pd.Series, close_spy: pd.Series) -> float:
    spy = close_spy.pct_change().dropna()
    both = pd.concat([strategy_rets.rename("s"), spy.rename("spy")], axis=1).dropna()
    if len(both) < 30:
        return float("nan")
    return float(both["s"].corr(both["spy"]))


def make_signal_fn(long_weeks: tuple[int, ...]) -> object:
    """A signal function that reads bundle['close'] and emits 1.0 in the
    designated cycle weeks (long side), else 0.0. The synthetic close is
    already net of cost, so cost=0 at the harness layer."""

    def signal_fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        w = cycle_week(close.index)
        long_mask = w.isin([float(x) for x in long_weeks]).astype(float)
        # Broadcast to all columns.
        weights = pd.DataFrame(
            np.broadcast_to(long_mask.to_numpy()[:, None], close.shape),
            index=close.index,
            columns=close.columns,
        )
        return weights

    return signal_fn


def run_harness_gate(
    total_r: pd.DataFrame,
    fee_per_side_bps: float,
    *,
    long_weeks: tuple[int, ...],
    n_trials: int,
    exp_id: str,
) -> dict[str, float | str]:
    """Feed the strategy through run_experiment so DSR/truncation gates weigh in.

    Same trick as the overnight-anomaly script: bake the cost into a synthetic
    net-of-cost price panel, then the harness's cost_bps=0.
    """
    state = signed_state(total_r.index, long_weeks=long_weeks)
    fee_frac = fee_per_side_bps / 10_000.0
    turnover = (state - state.shift(1).fillna(0.0)).abs()
    # Per-day net return AS IF fully invested in the state (before averaging):
    # net_r = prev_state * basket_r - turnover * fee_frac
    prev = state.shift(1).fillna(0.0)
    # For each ETF: return * prev_state - turnover_cost_shared
    # Turnover cost splits equally across the N-symbol basket at rebalancing;
    # for the harness bundle we scale each column's net return the same way.
    # But signal weights of 1.0 * pct_change(synthetic_close) will reproduce
    # (prev * total_r - cost). To make that work per-column, subtract the
    # per-day cost inside each column:
    per_col_net = total_r.mul(prev, axis=0).sub(turnover * fee_frac, axis=0)
    # Cumulate to get a synthetic close panel whose pct_change == per_col_net.
    synth_close = (1.0 + per_col_net.fillna(0.0)).cumprod()
    # But we need weights that multiply that pct_change to give per-col net.
    # Because pct_change of synth_close IS per_col_net, a signal of 1.0 gives
    # us the net return directly. The state was baked into per_col_net via
    # the prev shift + turnover cost, so signal=1.0 is right.

    bundle: dict[str, pd.DataFrame] = {"close": synth_close}

    # Signal function: always long (weight 1.0).
    def signal_always_long(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return pd.DataFrame(1.0, index=bundle["close"].index, columns=bundle["close"].columns)

    res = run_experiment(
        signal_always_long,
        bundle,
        family="fomc_cycle_us_etf",
        stack="alpha",
        lookback=1,
        holding=1,
        n_trials=n_trials,
        ledger_root=LEDGER,
        periods_per_year=252,
        fee_bps=0.0,  # baked in
        exp_id=exp_id,
    )
    return {
        "verdict": res.verdict,
        "sharpe": res.sharpe,
        "max_dd": float(res.detail.get("max_dd", float("nan"))),
        "dsr_prob": float(
            next(
                (
                    g.detail.get("prob", float("nan"))
                    for g in res.gates
                    if g.name == "deflated_sharpe"
                ),
                float("nan"),
            )
        ),
        "gates_failed": ",".join(g.name for g in res.gates if g.severity.value == "fail"),
    }


def main() -> None:
    print(f"[universe] {UNIVERSE}")
    close = load_close_panel()
    print(
        f"[data] {close.shape[0]} bars, {close.shape[1]} names, "
        f"{close.index[0].date()} -> {close.index[-1].date()}"
    )

    total_r = close_to_close_returns(close)
    fm = fomc_dates()
    print(f"[fomc] {len(fm)} FOMC events from {fm[0].date()} to {fm[-1].date()}")

    # --- Part 1: raw decomposition (even vs odd cycle weeks) --------------
    print("\n[Part 1] even-week vs odd-week vs undefined (basket buy-and-hold, no cost)")
    basket_r = basket_equal_weight(total_r).dropna()
    ew = is_even_week(basket_r.index)
    w = cycle_week(basket_r.index)
    part1: dict[str, dict[str, float]] = {}
    for lab, mask in [
        ("even (weeks 0,2,4)", ew.to_numpy()),
        ("odd  (weeks -1,1,3,5)", (~ew & (w.isin([-1, 1, 3, 5]))).to_numpy()),
        ("all trading days", np.ones(len(basket_r), dtype=bool)),
    ]:
        r = basket_r[mask]
        if r.empty:
            continue
        m = compute_metrics((1.0 + r).cumprod())
        part1[lab] = {
            "sharpe": m.sharpe,
            "cagr": m.cagr,
            "max_dd": m.max_drawdown,
            "n_days": float(len(r)),
            "avg_daily_ret_bps": float(r.mean() * 10_000),
        }
        print(
            f"  {lab:26s}  Sharpe {m.sharpe:+.2f}  CAGR {m.cagr:+.1%}  MaxDD {m.max_drawdown:.1%}  "
            f"n_days {len(r):>5}  avg {r.mean() * 10_000:+5.1f}bps"
        )

    # --- Part 2: strategy variants vs buy-and-hold at 3 cost levels ------
    print("\n[Part 2] strategy net-of-cost basket returns (equal-weight SPY/QQQ/IWM/DIA):")
    print(
        f"  {'strategy':32s} {'fee_bps/side':>13s} {'Sharpe':>7s} {'CAGR':>7s} {'MaxDD':>7s} {'corr(SPY)':>10s}"
    )
    part2: list[dict[str, float | str]] = []
    spy_close = close["SPY"]
    for fee_bps in (0.0, 5.0, 10.0):
        state_a = signed_state(basket_r.index, long_weeks=(0, 2, 4))
        state_b = signed_state(basket_r.index, long_weeks=(0, 2, 4), short_weeks=(-1, 1, 3, 5))
        r_a = strategy_returns(total_r, state_a, fee_bps)
        r_b = strategy_returns(total_r, state_b, fee_bps)
        r_c = buy_and_hold_returns(total_r, fee_bps)
        for lab, r in [
            ("A. long-even-weeks", r_a),
            ("B. long-even/short-odd", r_b),
            ("C. buy-and-hold basket", r_c),
        ]:
            rec = {
                "strategy": lab,
                "fee_bps": fee_bps,
                "sharpe": _sharpe(r),
                "cagr": float(
                    (1.0 + r.fillna(0.0)).cumprod().iloc[-1] ** (252 / max(len(r), 1)) - 1.0
                ),
                "max_dd": _maxdd(r),
                "corr_spy_buy_hold": correlation_vs_spy_buy_hold(r, spy_close),
            }
            part2.append(rec)
            print(
                f"  {lab:32s} {fee_bps:13.1f} {rec['sharpe']:+7.2f} "
                f"{rec['cagr']:+7.1%} {rec['max_dd']:7.1%} {rec['corr_spy_buy_hold']:+10.2f}"
            )

    # --- Part 3: 5-fold expanding OOS on strategy A at each cost level ----
    print("\n[Part 3] 5-fold expanding OOS Sharpe on strategy A (long-even-weeks):")
    print(
        f"  {'fee_bps/side':>13s} {'f1':>7s} {'f2':>7s} {'f3':>7s} {'f4':>7s} {'f5':>7s} {'worst':>7s} {'mean':>7s}"
    )
    part3: dict[str, list[dict[str, float]]] = {}
    for fee_bps in (0.0, 5.0, 10.0):
        state_a = signed_state(basket_r.index, long_weeks=(0, 2, 4))
        r_a = strategy_returns(total_r, state_a, fee_bps)
        folds = n_fold_expanding(r_a, n_folds=5)
        part3[f"fee_{fee_bps:g}"] = folds
        sharpes = [f["sharpe"] for f in folds]
        worst = min(sharpes) if sharpes else float("nan")
        avg = sum(sharpes) / len(sharpes) if sharpes else float("nan")
        print(
            f"  {fee_bps:13.1f}"
            + "".join(f"{s:+7.2f}" for s in sharpes)
            + f"{worst:+7.2f}{avg:+7.2f}"
        )

    # --- Part 4: 70/30 train / test on strategy A -------------------------
    print("\n[Part 4] 70/30 train / test split on strategy A at 5bps/side:")
    state_a = signed_state(basket_r.index, long_weeks=(0, 2, 4))
    r_a_5bps = strategy_returns(total_r, state_a, 5.0)
    tr, te = train_test_70_30(r_a_5bps)
    print(
        f"  train ({tr['start']} -> {tr['end']}): Sharpe {tr['sharpe']:+.2f}  "
        f"CAGR {tr['ann_return']:+.1%}  MaxDD {tr['max_dd']:.1%}"
    )
    print(
        f"  test  ({te['start']} -> {te['end']}): Sharpe {te['sharpe']:+.2f}  "
        f"CAGR {te['ann_return']:+.1%}  MaxDD {te['max_dd']:.1%}"
    )

    # --- Part 5: regime split at 5bps -------------------------------------
    print("\n[Part 5] regime breakdown for strategy A at 5bps/side:")
    reg = regime_split(r_a_5bps)
    for k, v in reg.items():
        print(
            f"  {k:32s}  Sharpe {v['sharpe']:+.2f}  CAGR {v['ann_return']:+.1%}  "
            f"MaxDD {v['max_dd']:.1%}  n_days {int(v['n_days'])}"
        )

    # --- Part 6: parameter neighbours (which even weeks?) at 5bps ---------
    print("\n[Part 6] parameter stability at 5bps (long-week set sweep):")
    stab = parameter_stability(total_r, 5.0)
    for row in stab:
        print(
            f"  long_weeks={row['long_weeks']:>10s}  Sharpe {row['sharpe']:+.2f}  "
            f"CAGR {row['ann_return']:+.1%}  MaxDD {row['max_dd']:.1%}  "
            f"exposure {row['avg_exposure']:.1%}"
        )

    # --- Part 7: run_experiment DSR verdict -------------------------------
    # n_trials for the DSR haircut: 5 parameter neighbours x3 cost levels = 15.
    print("\n[Part 7] run_experiment DSR gate on strategy A (n_trials=15 for the sweep):")
    part7: list[dict[str, float | str]] = []
    for fee_bps in (0.0, 5.0, 10.0):
        for weeks in PARAM_NEIGHBOURS:
            weeks_lbl = "+".join(str(w) for w in weeks)
            exp_id = f"fomc_cycle_{weeks_lbl}_c{fee_bps:g}"
            row = run_harness_gate(
                total_r,
                fee_bps,
                long_weeks=weeks,
                n_trials=15,
                exp_id=exp_id,
            )
            row_full = {"fee_bps": fee_bps, "long_weeks": weeks_lbl, **row}
            part7.append(row_full)
            print(
                f"  long={weeks_lbl:>10s} fee={fee_bps:4.1f}  verdict={row['verdict']:<7s} "
                f"Sharpe {row['sharpe']:+.2f}  MaxDD {row['max_dd']:.1%}  "
                f"DSR_prob {row['dsr_prob']:.3f}  failed={row['gates_failed']}"
            )

    # --- Part 7b: pre/post-publication era split (has the effect decayed?)
    #     Cieslak et al. 2019 JF; sample 1994-2016.
    print("\n[Part 7b] pre-vs-post-Cieslak publication era on strategy A at 5bps:")
    r_a_5bps_all = strategy_returns(total_r, signed_state(basket_r.index), 5.0)
    era_pre = r_a_5bps_all.loc[
        pd.Timestamp("2004-01-01", tz="UTC") : pd.Timestamp("2016-12-31", tz="UTC")
    ]
    era_post = r_a_5bps_all.loc[
        pd.Timestamp("2017-01-01", tz="UTC") : pd.Timestamp("2026-06-30", tz="UTC")
    ]
    bh_all = buy_and_hold_returns(total_r, 5.0)
    bh_pre = bh_all.loc[pd.Timestamp("2004-01-01", tz="UTC") : pd.Timestamp("2016-12-31", tz="UTC")]
    bh_post = bh_all.loc[
        pd.Timestamp("2017-01-01", tz="UTC") : pd.Timestamp("2026-06-30", tz="UTC")
    ]
    print(
        f"  pre-2017  (2004-01 -> 2016-12): strat A Sharpe {_sharpe(era_pre):+.2f}  "
        f"vs B&H {_sharpe(bh_pre):+.2f}  n={len(era_pre)}"
    )
    print(
        f"  post-2016 (2017-01 -> 2026-06): strat A Sharpe {_sharpe(era_post):+.2f}  "
        f"vs B&H {_sharpe(bh_post):+.2f}  n={len(era_post)}"
    )
    # Even vs odd raw daily bps by era, no cost:
    for era_lab, era_slice in [
        ("pre-2017", (pd.Timestamp("2004-01-01", tz="UTC"), pd.Timestamp("2016-12-31", tz="UTC"))),
        ("post-2016", (pd.Timestamp("2017-01-01", tz="UTC"), pd.Timestamp("2026-06-30", tz="UTC"))),
    ]:
        r_era = basket_r.loc[era_slice[0] : era_slice[1]]
        ew_era = is_even_week(r_era.index)
        w_era = cycle_week(r_era.index)
        even_r = r_era[ew_era.to_numpy()]
        odd_r = r_era[(~ew_era & w_era.isin([-1, 1, 3, 5])).to_numpy()]
        print(
            f"  {era_lab:10s}: even_avg {even_r.mean() * 10_000:+5.1f}bps/d  "
            f"odd_avg {odd_r.mean() * 10_000:+5.1f}bps/d  "
            f"gap {(even_r.mean() - odd_r.mean()) * 10_000:+5.1f}bps/d"
        )

    # --- Part 8: cost sensitivity at exactly 2x cost ----------------------
    print("\n[Part 8] cost sensitivity: strategy A at 0 / 5 / 10 bps/side:")
    for fee_bps in (0.0, 5.0, 10.0):
        state_a = signed_state(basket_r.index, long_weeks=(0, 2, 4))
        r_a = strategy_returns(total_r, state_a, fee_bps)
        turnover_state = (state_a - state_a.shift(1).fillna(0.0)).abs()
        n_flips = int(turnover_state.sum())
        print(
            f"  fee={fee_bps:4.1f}bps/side  Sharpe {_sharpe(r_a):+.2f}  "
            f"CAGR {_annualised_return(r_a):+.1%}  MaxDD {_maxdd(r_a):.1%}  "
            f"n_flips {n_flips}"
        )

    NOTE_JSON.write_text(
        json.dumps(
            {
                "universe": list(UNIVERSE),
                "coverage": {
                    "start": str(close.index[0].date()),
                    "end": str(close.index[-1].date()),
                    "n_bars": len(close),
                },
                "part1_even_vs_odd": part1,
                "part2_strategies_at_costs": part2,
                "part3_5_fold_oos": part3,
                "part5_regimes": regime_split(r_a_5bps),
                "part6_param_stability": stab,
                "part7_dsr_gate": part7,
                "n_fomc": len(fm),
            },
            indent=2,
            default=str,
        )
    )
    print(f"\n[write] results → {NOTE_JSON}")


if __name__ == "__main__":
    main()
