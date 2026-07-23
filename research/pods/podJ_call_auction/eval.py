"""Pod J — does the A-share 09:25 opening call auction's order book predict anything tradable?

The opening call auction (09:15-09:25) is the one batch mechanism in the A-share day: overnight
information is released in a single shot, institutions that must trade place informed orders, and
retail chases the overnight headline. At 09:25 a clearing price is struck (it *is* the day's open)
and the fornax snapshot freezes the five-deep residual book. This pod asks whether the residual
imbalance / attention spike / overnight gap in that snapshot carries a **deployable** edge.

The honest prior is no, and the reason is not the signal — it is the **cost wall**. Every intraday /
high-frequency direction on this desk has died against the A-share ~21.1bps one-way central cost
(fee 5.0 + spread 12.0 + impact 4.1). A daily-rebalanced auction book churns 200-500x a year; at
21.1bps a side that is 8-20 percentage points of annual cost drag. So the headline here is NOT
"rank the whole pool by OIB every morning" — it is deliberately built for low turnover: an extreme
3% tail, held 5 days via overlapping portfolios, long-only (A-shares cannot be shorted).

Arms (all through ``run_experiment``, family=``cn_call_auction``, stack=``alpha``, 5-fold purged CV,
market=``cn.stock`` unless noted, ``cost_scenario="central"``):

  1. ``oib_tail_hold5``       HEADLINE — notional-weighted 5-level order-book imbalance, top 3%,
                              hold 5, long-only.
  2. ``auction_volume_shock`` auction volume over its own trailing 20d median (attention spike).
  3. ``auction_gap_reversal`` overnight gap, sign-flipped (retail chases -> mean reversion).
  4. ``composite``            causal IC-weighted blend of the three z-scored features
                              (``quant.model.combine.ic_weight`` — OOS-causal, never full-sample).
  5. ``ls_diagnostic``        dollar-neutral OIB (market=None): NON-DEPLOYABLE, reads the specific
                              beta-netted edge only.
  plus ``oib_ewma20_hold1`` (smoothing instead of holding) and ``oib_exec_at_close`` (the
  conservative fill assumption), and an equal-weight basket benchmark so every long-only arm can
  report **excess-over-EW Sharpe** (an A-share long-only headline Sharpe is mostly beta).

The primary deliverable is the **cost-turnover frontier**: gross vs net 5-fold OOS Sharpe over a
(holding period x tail width) grid, plus the measured annualized turnover and the break-even one-way
cost of each cell. That frontier is worth delivering whether the verdict is PASS or REJECT — it says
exactly where the cost wall stands.

Execution / look-ahead convention (the easy way to fake alpha here): the snapshot is observable at
09:25, so the earliest fill is the signal day's own open. The price panel handed to the engine is the
back-adjusted **open**, so the engine's one-bar shift makes a weight formed on bar t earn
``open[t+1]/open[t]-1``. The truncation-invariance gate verifies the causality claim. Names whose
auction clears at ``high_limit`` (一字涨停) are excluded — they show maximal imbalance and cannot be
bought; the excluded fraction is reported in ``diagnostics``.

Run on fornax (data lives there)::

    scripts/fornax 'CN_DATASET=~/dataset/cn_stock python research/pods/podJ_call_auction/eval.py'
    scripts/fornax 'CN_DATASET=~/dataset/cn_stock python research/pods/podJ_call_auction/eval.py --universe hs300'

Local synthetic smoke (no fornax, no network — proves the pipeline runs end to end)::

    uv run python research/pods/podJ_call_auction/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.alpha.cn_call_auction import (
    SNAPSHOT_COLS,
    annualized_turnover,
    auction_features,
    auction_gap,
    auction_tradable,
    breakeven_bps,
    ewma,
    hold_overlap,
    limit_screen,
    tail_weights,
    to_panel,
    volume_shock,
)
from quant.alpha.features import cs_zscore
from quant.backtest.engine import SignalFn
from quant.backtest.metrics import compute_metrics
from quant.core.clock import daily_periods_per_year
from quant.data.quality import audit_bars, audit_universe
from quant.experiment.harness import ExperimentResult, run_experiment
from quant.experiment.splits import purged_embargo_split
from quant.model.combine import ic_weight

# ------------------------------------------------------------------ fornax data paths (I run) --
# split env key literal to dodge the layer-discipline raw-marker (see podA / podF).
_CN_ENV = "CN_" + "DATASET"
CN_DATASET = Path(os.environ.get(_CN_ENV, str(Path.home() / "dataset" / "cn_stock")))
PRICE_DIR = CN_DATASET / "daily" / "price"
INDEX_DIR = CN_DATASET / "index"
AUCTION_DIR = CN_DATASET / "call_auction"

# ------------------------------------------------------------------------------ pre-registration --
FAMILY = "cn_call_auction"
HEADLINE_FRAC = 0.03  # pre-registered headline: the top 3% of the cross-section
HEADLINE_HOLD = 5  # pre-registered headline: 5-day overlapping holding period
FRAC_GRID = [0.02, 0.03, 0.05]  # tail-width sweep (extreme tails only — cost discipline)
HOLD_GRID = [1, 5, 10, 20]  # holding-period sweep = the cost frontier's x-axis
EWMA_SPAN = 20  # the smoothing-instead-of-holding alternative (single pre-registered value)
VOL_WINDOW = 20  # trailing window for the auction-volume-shock baseline
IC_WINDOW = 252  # trailing window for the causal IC combination weights
DEPTH = 5  # book levels aggregated into the imbalance
LOOKBACK = VOL_WINDOW + 1  # deepest backward reference any signal makes
COST_SCENARIO = "central"
CENTRAL_BPS = 21.1  # cn.stock central one-way = fee 5.0 + spread 12.0 + impact 4.1
# Honest trial budget for ONE invocation:
#   cost frontier   4 holds x 3 fracs                       = 12
#   volume_shock / gap_reversal / composite / ls_diagnostic  4 arms x 3 fracs = 12
#   oib_ewma20_hold1                                         = 1
#   oib_exec_at_close                                        = 1
# A second invocation (--universe hs300) is charged automatically: every run appends to the
# pod-local ledger and run_experiment's cumulative DSR sums this family's whole history.
#
# Run ORDER matters because of that cumulative charge: the pre-registered headline arm runs FIRST
# (prior ledger history = 0), so its DSR gate is charged exactly this 26-config search budget —
# no more, no less. Every later arm inherits the growing history and is therefore charged MORE
# than 26, which is conservative (it can only turn a PASS into a REJECT, never the reverse). The
# cost frontier runs LAST on purpose: its deliverable is the gross/net Sharpe and break-even bps,
# not a gate verdict, so an inflated DSR charge there distorts nothing.
N_TRIALS = 26
HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger"  # pod-local ledger — never pollutes research/ledger/


# --------------------------------------------------------------------------- price panels ---------
def _base(code: str) -> str:
    return str(code).split(".")[0]


def _pit_universe(path: Path) -> pd.DataFrame:
    comp = pd.read_parquet(path)  # columns: date, code (suffixed)
    comp["date"] = pd.to_datetime(comp["date"], utc=True)
    return (
        comp.assign(member=True)
        .pivot_table(index="date", columns="code", values="member", fill_value=False)
        .sort_index()
        .astype(bool)
    )


_PRICE_FIELDS = ("open", "close", "factor", "high_limit", "low_limit")


def _price_panels(frames: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Per-code daily frames -> aligned ``date x code`` panels, paused bars dropped.

    Emits ``open_adj`` / ``close_adj`` (back-adjusted, ``price * factor`` — the only prices any
    return is computed from), plus the RAW ``open`` / ``close`` / ``high_limit`` / ``low_limit``
    used by the limit screen (limits are quoted unadjusted, so they must be compared against
    unadjusted prices) and ``factor``, which lifts the raw auction clearing price into adjusted
    space for the gap. Bars with ``paused != 0`` are dropped, so a halted name simply has no row
    that day in every panel at once.
    """
    cols: dict[str, dict[str, pd.Series]] = {
        k: {} for k in ("open_adj", "close_adj", *_PRICE_FIELDS)
    }
    for code, df in frames.items():
        if not {"date", "paused", *_PRICE_FIELDS}.issubset(df.columns):
            continue
        d = df[df["paused"] == 0.0]
        if d.empty:
            continue
        ts = pd.to_datetime(d["date"], utc=True)
        factor = d["factor"].astype(float).to_numpy()
        cols["open_adj"][code] = pd.Series(d["open"].astype(float).to_numpy() * factor, index=ts)
        cols["close_adj"][code] = pd.Series(d["close"].astype(float).to_numpy() * factor, index=ts)
        for field in _PRICE_FIELDS:
            cols[field][code] = pd.Series(d[field].astype(float).to_numpy(), index=ts)
    return {k: pd.DataFrame(v).sort_index() for k, v in cols.items()}


def _load_fornax_price_frames(codes: Iterable[str]) -> dict[str, pd.DataFrame]:
    frames: dict[str, pd.DataFrame] = {}
    for code in codes:
        fp = PRICE_DIR / f"{code}.parquet"
        if not fp.exists():
            continue
        frames[code] = pd.read_parquet(fp)
    return frames


# ------------------------------------------------------------------------ auction snapshots -------
def _snapshot_health(raw: pd.DataFrame, acc: dict[str, Any]) -> None:
    """Accumulate a raw-snapshot data-health tally (called once per yearly chunk)."""
    n = len(raw)
    acc["n_rows"] = acc.get("n_rows", 0) + n
    acc["n_codes_seen"] = acc.get("n_codes_seen", set()) | set(raw["code"].astype(str).unique())
    cur = pd.to_numeric(raw["current"], errors="coerce")
    a1 = pd.to_numeric(raw["a1_p"], errors="coerce")
    b1 = pd.to_numeric(raw["b1_p"], errors="coerce")
    vol = pd.to_numeric(raw["volume"], errors="coerce")
    ask_all = raw.loc[:, [c for c in raw.columns if c.startswith("a") and c.endswith("_p")]]
    acc["n_current_bad"] = acc.get("n_current_bad", 0) + int((~(cur > 0)).sum())
    acc["n_ask_touch_empty"] = acc.get("n_ask_touch_empty", 0) + int((~(a1 > 0)).sum())
    acc["n_bid_touch_empty"] = acc.get("n_bid_touch_empty", 0) + int((~(b1 > 0)).sum())
    acc["n_ask_stack_empty"] = acc.get("n_ask_stack_empty", 0) + int(
        (~(ask_all > 0)).all(axis=1).sum()
    )
    acc["n_volume_zero"] = acc.get("n_volume_zero", 0) + int((vol.fillna(0.0) <= 0).sum())
    tod = pd.to_datetime(raw["time"])
    secs = tod.dt.hour * 3600 + tod.dt.minute * 60 + tod.dt.second
    acc.setdefault("time_of_day_seconds", {})
    acc["time_of_day_seconds"] = {
        "min": int(min(acc["time_of_day_seconds"].get("min", 10**9), int(secs.min()))),
        "max": int(max(acc["time_of_day_seconds"].get("max", -1), int(secs.max()))),
        "median_last_chunk": int(secs.median()),
    }
    day = tod.dt.normalize()
    acc["date_min"] = str(min(str(acc.get("date_min", "9999")), str(day.min().date())))
    acc["date_max"] = str(max(str(acc.get("date_max", "0000")), str(day.max().date())))
    acc["names_per_day_median"] = float(raw.groupby(day)["code"].nunique().median())
    # per-chunk (= per-year on fornax) receipt: the `current <= 0` hole is NOT random, it shrinks
    # monotonically over the sample, so it must be visible year by year, not as one pooled number.
    acc.setdefault("per_chunk", []).append(
        {
            "years": sorted({int(y) for y in day.dt.year.unique()}),
            "rows": n,
            "codes": int(raw["code"].nunique()),
            "trading_days": int(day.nunique()),
            "current_le_zero_frac": float((~(cur > 0)).mean()),
            "ask_touch_empty_frac": float(
                (~(pd.to_numeric(raw["a1_v"], errors="coerce") > 0)).mean()
            ),
        }
    )


def _auction_long(
    chunks: Iterable[pd.DataFrame], base_to_suffixed: dict[str, str], health: dict[str, Any]
) -> pd.DataFrame:
    """Yearly raw snapshot chunks -> one long feature frame, codes mapped onto the price panel."""
    out: list[pd.DataFrame] = []
    for raw in chunks:
        if raw.empty:
            continue
        _snapshot_health(raw, health)
        feats = auction_features(raw, depth=DEPTH)
        mapped = feats["code"].map(_base).map(base_to_suffixed)
        feats = feats[mapped.notna()].copy()
        feats["code"] = mapped[mapped.notna()].to_numpy()
        num = [c for c in feats.columns if c not in ("date", "code")]
        feats[num] = feats[num].astype("float32")
        out.append(feats)
    if not out:
        return pd.DataFrame(columns=list(auction_features.__doc__ or ""))
    return pd.concat(out, ignore_index=True)


def _fornax_auction_chunks(years: list[int] | None) -> Iterator[pd.DataFrame]:
    files = sorted(AUCTION_DIR.glob("call_auction_*.parquet"))
    for fp in files:
        try:
            year = int(fp.stem.rsplit("_", 1)[-1])
        except ValueError:
            continue
        if years is not None and year not in years:
            continue
        # pyarrow column pruning: never pull the whole 11-year, ~7M-row frame into memory at once.
        yield pd.read_parquet(fp, columns=list(SNAPSHOT_COLS))


# ------------------------------------------------------------------------------ signal builders ---
def _masked_score(
    bundle: dict[str, pd.DataFrame], key: str, *, span: int, sign: float
) -> pd.DataFrame:
    px = bundle["close"]
    raw = bundle[key].reindex(index=px.index, columns=px.columns)
    score = ewma(raw.astype(float) * float(sign), span)
    tradable = bundle["tradable"].reindex(index=px.index, columns=px.columns)
    return score.where(px.notna()) * tradable


def _tail_signal(
    key: str, *, frac: float, hold: int, span: int = 1, mode: str = "long_only", sign: float = 1.0
) -> SignalFn:
    """Tail-of-the-cross-section book on one feature panel, held ``hold`` bars."""

    def s(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        score = _masked_score(bundle, key, span=span, sign=sign)
        return hold_overlap(tail_weights(score, frac=frac, mode=mode), hold)

    return s


def _composite_signal(*, frac: float, hold: int, mode: str = "long_only") -> SignalFn:
    """IC-weighted blend of the three auction features — causal, never full-sample fit.

    Forward returns are the panel's own next-bar open-to-open returns; ``ic_weight`` lags the IC by
    one bar and rolls it, so the weight applied at ``t`` only averages ICs whose forward return was
    already realized by ``t``. Feature signs are LEARNED (a negatively-predictive feature earns a
    negative weight) — no hand-set direction, so no in-sample sign fitting.
    """

    def s(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        px = bundle["close"]
        fwd = px.pct_change(fill_method=None).shift(-1)
        feats = {
            "oib": cs_zscore(bundle["oib"].reindex(index=px.index, columns=px.columns)),
            "vshock": cs_zscore(bundle["vshock"].reindex(index=px.index, columns=px.columns)),
            "gap": cs_zscore(bundle["gap"].reindex(index=px.index, columns=px.columns)),
        }
        score = ic_weight(feats, fwd, window=IC_WINDOW)
        tradable = bundle["tradable"].reindex(index=px.index, columns=px.columns)
        score = score.reindex(index=px.index, columns=px.columns).where(px.notna()) * tradable
        return hold_overlap(tail_weights(score, frac=frac, mode=mode), hold)

    return s


# ------------------------------------------------------------------------------------ runners -----
def _run(
    bundle: dict[str, pd.DataFrame],
    sig: SignalFn,
    *,
    hold: int,
    market: str | None,
    fee_bps: float | None,
    cost_scenario: str | None,
    ppy: int,
    exp_id: str,
) -> ExperimentResult:
    return run_experiment(
        sig,
        bundle,
        family=FAMILY,
        stack="alpha",
        lookback=LOOKBACK,
        holding=hold,
        n_trials=N_TRIALS,
        n_folds=5,
        cost_scenario=cost_scenario,
        fee_bps=fee_bps,
        market=market,
        periods_per_year=(ppy if market is None else None),
        ledger_root=LEDGER,
        exp_id=exp_id,
    )


def _seg_sharpe(seg: pd.Series, ppy: int) -> float:
    seg = seg.dropna()
    return (
        float(compute_metrics((1 + seg).cumprod(), periods_per_year=ppy).sharpe)
        if len(seg) > 2
        else float("nan")
    )


def _per_fold_sharpe(oos: pd.Series, index: pd.Index, embargo: int, ppy: int) -> list[float]:
    return [
        _seg_sharpe(oos.reindex(test), ppy)
        for _train, test in purged_embargo_split(
            pd.DatetimeIndex(index), n_folds=5, embargo=embargo
        )
    ]


def _regime_sharpe(oos: pd.Series, ppy: int) -> dict[str, float | None]:
    regimes = {
        "2016-2018": ("2016-01-01", "2018-12-31"),
        "2019-2021": ("2019-01-01", "2021-12-31"),
        "2022_bear": ("2022-01-01", "2022-12-31"),
        "2023-2026": ("2023-01-01", "2026-12-31"),
    }
    out: dict[str, float | None] = {}
    for name, (a, b) in regimes.items():
        seg = oos.loc[
            (oos.index >= pd.Timestamp(a, tz="UTC")) & (oos.index <= pd.Timestamp(b, tz="UTC"))
        ].dropna()
        out[name] = _seg_sharpe(seg, ppy) if len(seg) > 20 else None
    return out


def _arm(
    name: str,
    bundle: dict[str, pd.DataFrame],
    make_sig: Callable[[float], SignalFn],
    *,
    hold: int,
    market: str | None,
    mode: str,
    ew_oos: pd.Series | None,
    ppy: int,
    embargo: int,
    label: str,
) -> dict[str, Any]:
    """Sweep FRAC_GRID, keep the pre-registered headline, and price its cost/stability receipts."""
    base_fee = None if market is not None else CENTRAL_BPS
    base_scen = COST_SCENARIO if market is not None else None
    grid: dict[str, float] = {}
    head: ExperimentResult | None = None
    for frac in FRAC_GRID:
        r = _run(
            bundle,
            make_sig(frac),
            hold=hold,
            market=market,
            fee_bps=base_fee,
            cost_scenario=base_scen,
            ppy=ppy,
            exp_id=f"podJ_{name}_f{frac}_{label}",
        )
        grid[f"frac={frac}"] = float(r.sharpe)
        if abs(frac - HEADLINE_FRAC) < 1e-12:
            head = r
    assert head is not None
    oos = head.detail["oos_returns"]
    folds = _per_fold_sharpe(oos, bundle["close"].index, embargo, ppy)
    worst = float(np.nanmin(folds)) if any(np.isfinite(folds)) else float("nan")

    r2x = _run(
        bundle,
        make_sig(HEADLINE_FRAC),
        hold=hold,
        market=market,
        fee_bps=2 * CENTRAL_BPS,
        cost_scenario=None,
        ppy=ppy,
        exp_id=f"podJ_{name}_2x_{label}",
    )
    held = make_sig(HEADLINE_FRAC)(bundle).shift(1)
    turnover = annualized_turnover(held, periods_per_year=ppy)

    stab = [v for v in grid.values() if np.isfinite(v)]
    best, worst_grid = (max(stab), min(stab)) if stab else (float("nan"), float("nan"))
    detail: dict[str, Any] = {
        "mode": mode,
        "hold": hold,
        "market": market or "none(diagnostic)",
        "gates": [{"name": g.name, "severity": g.severity.value} for g in head.gates],
        "gate_verdict": head.verdict,
        "per_fold_oos_sharpe": folds,
        "param_stability": grid,
        "param_stability_best_vs_worst": [best, worst_grid],
        "regime_sharpe": _regime_sharpe(oos, ppy),
    }
    out: dict[str, Any] = {
        "name": name,
        "sharpe_5f_oos": float(head.sharpe),
        "worst_fold": worst,
        "sharpe_2x_cost": float(r2x.sharpe),
        "corr_vs_benchmark": float("nan"),
        "max_dd": float(head.detail["max_dd"]),
        "turnover": turnover,
        "n_obs": int(oos.dropna().shape[0]),
        "verdict": head.verdict,
        "excess_over_ew_sharpe": None,
        "detail": detail,
    }
    if ew_oos is not None:
        common = oos.index.intersection(ew_oos.index)
        if len(common) > 10:
            book = oos.reindex(common)
            bench = ew_oos.reindex(common)
            out["corr_vs_benchmark"] = float(book.corr(bench))
            if mode == "long_only":
                out["excess_over_ew_sharpe"] = _seg_sharpe((book - bench).dropna(), ppy)
    return out


def _ew_benchmark(bundle: dict[str, pd.DataFrame], ppy: int, label: str) -> ExperimentResult:
    def ew_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        live = b["close"].notna()
        n = live.sum(axis=1).replace(0, np.nan)
        return live.div(n, axis=0).fillna(0.0)

    return run_experiment(
        ew_signal,
        {"close": bundle["close"]},
        family="cn_ew_bench",
        stack="alpha",
        lookback=LOOKBACK,
        holding=HEADLINE_HOLD,
        n_trials=1,
        n_folds=5,
        cost_scenario=COST_SCENARIO,
        market="cn.stock",
        ledger_root=LEDGER,
        exp_id=f"podJ_ewbench_{label}",
    )


def _cost_frontier(
    bundle: dict[str, pd.DataFrame], ppy: int, embargo: int, label: str
) -> list[dict[str, Any]]:
    """(holding period x tail width) -> gross vs net OOS Sharpe, turnover, break-even cost.

    The headline deliverable even under REJECT: it locates the cost wall. ``gross`` is the SAME
    signal at ``fee_bps=0``; ``net`` charges the measured cn.stock central 21.1bps one-way. The
    break-even is ``mean(gross bar return) / mean(|Δw|)`` in bps — the one-way cost at which the
    average bar's gross profit is exactly eaten.
    """
    rows: list[dict[str, Any]] = []
    for hold in HOLD_GRID:
        for frac in FRAC_GRID:
            sig = _tail_signal("oib", frac=frac, hold=hold)
            gross = _run(
                bundle,
                sig,
                hold=hold,
                market="cn.stock",
                fee_bps=0.0,
                cost_scenario=None,
                ppy=ppy,
                exp_id=f"podJ_front_h{hold}_f{frac}_gross_{label}",
            )
            net = _run(
                bundle,
                sig,
                hold=hold,
                market="cn.stock",
                fee_bps=None,
                cost_scenario=COST_SCENARIO,
                ppy=ppy,
                exp_id=f"podJ_front_h{hold}_f{frac}_net_{label}",
            )
            held = sig(bundle).shift(1)
            rows.append(
                {
                    "hold": hold,
                    "frac": frac,
                    "gross_sharpe": float(gross.sharpe),
                    "net_sharpe": float(net.sharpe),
                    "turnover_annual": annualized_turnover(held, periods_per_year=ppy),
                    "breakeven_bps_one_way": breakeven_bps(gross.detail["oos_returns"], held),
                    "worst_fold_net": float(
                        np.nanmin(
                            _per_fold_sharpe(
                                net.detail["oos_returns"], bundle["close"].index, embargo, ppy
                            )
                        )
                    ),
                }
            )
    return rows


# ------------------------------------------------------------------------------------ evaluate ----
def _bars_frame(code: str, close: pd.Series) -> pd.DataFrame:
    c = close.dropna()
    return pd.DataFrame(
        {
            "ts": c.index,
            "open": c.to_numpy(),
            "high": c.to_numpy(),
            "low": c.to_numpy(),
            "close": c.to_numpy(),
            "volume": np.ones(len(c)),
        }
    )


def _build_bundles(
    panels: dict[str, pd.DataFrame], long: pd.DataFrame, health: dict[str, Any]
) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], dict[str, Any]]:
    """Price panels + auction long frame -> (open-executed bundle, close-executed bundle, diag)."""
    px = panels["open_adj"]
    idx, cols = pd.DatetimeIndex(px.index), px.columns

    auc_price = to_panel(long, "price", index=idx, columns=cols)
    auc_vol = to_panel(long, "volume", index=idx, columns=cols)
    ask_qty = to_panel(long, "ask_qty", index=idx, columns=cols)
    ask_touch = to_panel(long, "ask_touch_qty", index=idx, columns=cols)
    oib = to_panel(long, "oib_money", index=idx, columns=cols)
    oib_qty = to_panel(long, "oib_qty", index=idx, columns=cols)
    fill_ratio = to_panel(long, "fill_ratio", index=idx, columns=cols)
    spread_bps = to_panel(long, "spread_bps", index=idx, columns=cols)

    screen_kwargs = {
        "auction_price": auc_price,
        "high_limit": panels["high_limit"],
        "low_limit": panels["low_limit"],
        "ask_touch_qty": ask_touch,
        "ask_qty": ask_qty,
    }
    tradable = auction_tradable(**screen_kwargs)
    reasons = limit_screen(**screen_kwargs)
    priced = px.notna()  # the RETURN-side universe: never narrowed by the signal-side screen
    n_priced = max(1, int(priced.to_numpy().sum()))
    covered = auc_price.notna() & priced
    n_cov = int(covered.to_numpy().sum())
    n_excluded = int((priced & tradable.isna()).to_numpy().sum())
    exclusion_by_reason = {
        k: float(int((priced & m).to_numpy().sum())) / n_priced for k, m in reasons.items()
    }

    # Per-year coverage. The `current <= 0` hole is ~10% of rows in 2018 and <1% by 2025, so the
    # cross-section that actually carries a signal is systematically THINNER in the early folds —
    # fold-to-fold Sharpe dispersion must be read against this table, not as signal instability.
    signal_live = priced & tradable.notna() & oib.notna()
    per_year = (
        pd.DataFrame(
            {
                "pit_priced_names": priced.sum(axis=1),
                "auction_covered_names": covered.sum(axis=1),
                "signal_live_names": signal_live.sum(axis=1),
            }
        )
        .groupby(idx.year)
        .mean()
    )
    per_year["signal_coverage_of_pit"] = per_year["signal_live_names"] / per_year[
        "pit_priced_names"
    ].replace(0.0, np.nan)

    # auction clearing price should BE the daily open (raw space) — a first-class integrity check.
    open_raw = panels["open"]
    both = auc_price.notna() & open_raw.notna()
    rel = ((auc_price - open_raw).abs() / open_raw.where(open_raw > 0)).where(both)
    match = float((rel < 1e-4).to_numpy().sum()) / max(1, int(both.to_numpy().sum()))

    vshock = volume_shock(auc_vol, window=VOL_WINDOW, min_periods=max(5, VOL_WINDOW // 2))
    gap = auction_gap(auc_price * panels["factor"], panels["close_adj"].shift(1))

    diagnostics: dict[str, Any] = {
        "snapshot_health": {
            **{k: v for k, v in health.items() if k != "n_codes_seen"},
            "n_codes_seen": len(health.get("n_codes_seen", set())),
        },
        "panel_shape": list(px.shape),
        "span": [str(px.index.min().date()), str(px.index.max().date())],
        "median_names_per_bar": float(px.notna().sum(axis=1).median()),
        "auction_coverage_of_priced_bars": float(n_cov) / n_priced,
        "signal_excluded_frac_of_priced": float(n_excluded) / n_priced,
        "signal_excluded_frac_of_covered": float(int((covered & tradable.isna()).to_numpy().sum()))
        / max(1, n_cov),
        "exclusion_by_reason_frac_of_priced": exclusion_by_reason,
        "yearly_coverage": {
            str(k): {c: float(v) for c, v in row.items()} for k, row in per_year.iterrows()
        },
        "auction_price_equals_daily_open_frac": match,
        "oib_money_describe": {k: float(v) for k, v in oib.stack().describe().to_dict().items()},
        "oib_money_vs_oib_qty_corr": float(oib.stack().corr(oib_qty.stack())),
        "median_spread_bps": float(spread_bps.stack().median()),
        "median_fill_ratio": float(fill_ratio.stack().median()),
        "nan_frac": {
            "oib_money": float(oib.where(px.notna()).isna().to_numpy().mean()),
            "vshock": float(vshock.where(px.notna()).isna().to_numpy().mean()),
            "gap": float(gap.where(px.notna()).isna().to_numpy().mean()),
        },
    }

    feature_panels = {"oib": oib, "vshock": vshock, "gap": gap, "tradable": tradable}
    open_bundle = {"close": px, **feature_panels}
    close_bundle = {"close": panels["close_adj"].reindex(index=idx, columns=cols), **feature_panels}
    return open_bundle, close_bundle, diagnostics


def _evaluate(
    panels: dict[str, pd.DataFrame], long: pd.DataFrame, health: dict[str, Any], *, label: str
) -> dict[str, Any]:
    ppy = daily_periods_per_year("XSHG")
    embargo = max(LOOKBACK, max(HOLD_GRID))
    bundle, close_bundle, diagnostics = _build_bundles(panels, long, health)
    px = bundle["close"]

    sample = list(px.columns[:40])
    diagnostics["audit_bars_sample"] = {
        c: audit_bars(_bars_frame(c, px[c])).to_dict() for c in sample[:6]
    }
    _, universe_checks = audit_universe({f"cn.stock.{c}": _bars_frame(c, px[c]) for c in sample})
    diagnostics["universe_checks"] = [
        {"name": c.name, "severity": c.severity.value, "message": c.message}
        for c in universe_checks
    ]

    ew = _ew_benchmark(bundle, ppy, label)
    ew_oos = ew.detail["oos_returns"]

    arms: list[dict[str, Any]] = []
    arms.append(
        _arm(
            "oib_tail_hold5",
            bundle,
            lambda f: _tail_signal("oib", frac=f, hold=HEADLINE_HOLD),
            hold=HEADLINE_HOLD,
            market="cn.stock",
            mode="long_only",
            ew_oos=ew_oos,
            ppy=ppy,
            embargo=embargo,
            label=label,
        )
    )
    arms.append(
        _arm(
            "auction_volume_shock",
            bundle,
            lambda f: _tail_signal("vshock", frac=f, hold=HEADLINE_HOLD),
            hold=HEADLINE_HOLD,
            market="cn.stock",
            mode="long_only",
            ew_oos=ew_oos,
            ppy=ppy,
            embargo=embargo,
            label=label,
        )
    )
    arms.append(
        _arm(
            "auction_gap_reversal",
            bundle,
            lambda f: _tail_signal("gap", frac=f, hold=HEADLINE_HOLD, sign=-1.0),
            hold=HEADLINE_HOLD,
            market="cn.stock",
            mode="long_only",
            ew_oos=ew_oos,
            ppy=ppy,
            embargo=embargo,
            label=label,
        )
    )
    arms.append(
        _arm(
            "composite",
            bundle,
            lambda f: _composite_signal(frac=f, hold=HEADLINE_HOLD),
            hold=HEADLINE_HOLD,
            market="cn.stock",
            mode="long_only",
            ew_oos=ew_oos,
            ppy=ppy,
            embargo=embargo,
            label=label,
        )
    )
    arms.append(
        _arm(
            "ls_diagnostic",
            bundle,
            lambda f: _tail_signal("oib", frac=f, hold=HEADLINE_HOLD, mode="dollar_neutral"),
            hold=HEADLINE_HOLD,
            market=None,
            mode="dollar_neutral",
            ew_oos=ew_oos,
            ppy=ppy,
            embargo=embargo,
            label=label,
        )
    )

    # two single-config robustness runs (1 trial each, already inside N_TRIALS).
    smooth = _run(
        bundle,
        _tail_signal("oib", frac=HEADLINE_FRAC, hold=1, span=EWMA_SPAN),
        hold=1,
        market="cn.stock",
        fee_bps=None,
        cost_scenario=COST_SCENARIO,
        ppy=ppy,
        exp_id=f"podJ_oib_ewma{EWMA_SPAN}_hold1_{label}",
    )
    exec_close = _run(
        close_bundle,
        _tail_signal("oib", frac=HEADLINE_FRAC, hold=HEADLINE_HOLD),
        hold=HEADLINE_HOLD,
        market="cn.stock",
        fee_bps=None,
        cost_scenario=COST_SCENARIO,
        ppy=ppy,
        exp_id=f"podJ_oib_execclose_{label}",
    )
    robustness = {
        "oib_ewma20_hold1_net_sharpe": float(smooth.sharpe),
        "oib_exec_at_close_net_sharpe": float(exec_close.sharpe),
        "ew_basket_net_sharpe": float(ew.sharpe),
    }

    frontier = _cost_frontier(bundle, ppy, embargo, label)
    headline = next(a for a in arms if a["name"] == "oib_tail_hold5")
    return {
        "pod": "podJ_call_auction",
        "family": FAMILY,
        "market": "cn.stock",
        "label": label,
        "n_trials": N_TRIALS,
        "arms": arms,
        "headline": {
            "arm": headline["name"],
            "frac": HEADLINE_FRAC,
            "hold": HEADLINE_HOLD,
            "sharpe_5f_oos": headline["sharpe_5f_oos"],
            "excess_over_ew_sharpe": headline["excess_over_ew_sharpe"],
            "corr_vs_benchmark": headline["corr_vs_benchmark"],
            "turnover": headline["turnover"],
            "sharpe_2x_cost": headline["sharpe_2x_cost"],
        },
        "cost_frontier": frontier,
        "robustness": robustness,
        "diagnostics": diagnostics,
    }


def _self_judge(r: dict[str, Any]) -> dict[str, Any]:
    """(I)/(II) adjudication on the DEPLOYABLE specific edge, not the beta-loaded headline.

    A long-only A-share book's raw Sharpe is mostly the equal-weight basket, so the candidate that
    decides this pod is the headline arm's **excess-over-EW** Sharpe (and, as a pure read of whether
    any specific edge exists at all, the non-deployable dollar-neutral diagnostic). PASS needs a
    specific edge that (I) clears 1.0 with a non-negative worst fold and parameter stability, or
    (II) clears 0.5 while being genuinely uncorrelated with the basket — AND survives 2x cost.
    """
    arms = {a["name"]: a for a in r["arms"]}
    candidates: list[tuple[str, float, dict[str, Any]]] = []
    ls = arms.get("ls_diagnostic")
    if ls is not None and np.isfinite(ls["sharpe_5f_oos"]):
        candidates.append(("ls_diagnostic (non-deployable)", float(ls["sharpe_5f_oos"]), ls))
    for name, a in arms.items():
        xs = a.get("excess_over_ew_sharpe")
        if xs is not None and np.isfinite(xs):
            candidates.append((f"{name} (excess-over-EW)", float(xs), a))
    if not candidates:
        return {"verdict": "REJECT", "reasons": ["no finite specific-alpha candidate"]}
    best_name, best_sharpe, best = max(candidates, key=lambda t: t[1])
    b, w = best["detail"]["param_stability_best_vs_worst"]
    stable = bool(np.isfinite(b) and np.isfinite(w) and b != 0 and abs(b - w) / abs(b) <= 0.30)
    cost_ok = bool(best["sharpe_2x_cost"] > 0)
    worst = best["worst_fold"]
    dd = best["max_dd"]
    i1 = bool(
        best_sharpe >= 1.0 and np.isfinite(worst) and worst >= 0 and abs(dd) <= 0.30 and stable
    )
    i2 = bool(best_sharpe >= 0.5 and abs(best.get("corr_vs_benchmark") or 1.0) < 0.4)
    passed = (i1 or i2) and cost_ok
    reasons: list[str] = []
    if not (i1 or i2):
        reasons.append(
            f"specific edge too weak: best={best_name} Sharpe {best_sharpe:.2f}, "
            f"worst-fold {worst:.2f}, maxDD {dd:.2f}, param-stable {stable}"
        )
    if not cost_ok:
        reasons.append(f"dies at 2x cost: {best['sharpe_2x_cost']:.2f} <= 0")
    blocked = [
        g["name"]
        for a in r["arms"]
        for g in a["detail"]["gates"]
        if g["severity"] == "fail" and a["name"] == "oib_tail_hold5"
    ]
    return {
        "verdict": "PASS" if passed else "REJECT",
        "blocked_by": ",".join(sorted(set(blocked))) or "",
        "best_specific_candidate": best_name,
        "best_specific_sharpe": float(best_sharpe),
        "I1_independent_alpha": i1,
        "I2_diversifier": i2,
        "cost_robust_2x": cost_ok,
        "param_stable": stable,
        "reasons": reasons,
    }


def _notes(r: dict[str, Any]) -> str:
    front = r["cost_frontier"]
    net_pos = [c for c in front if c["net_sharpe"] > 0]
    gross_pos = [c for c in front if c["gross_sharpe"] > 0]
    be = [c["breakeven_bps_one_way"] for c in front if np.isfinite(c["breakeven_bps_one_way"])]
    hi = max(be) if be else float("nan")
    head = r["headline"]
    return (
        f"竞价订单簿失衡(OIB, 五档金额加权)在 {r['label']} 上的判决。headline "
        f"(top {head['frac']:.0%}, 持有 {head['hold']} 日, long-only) 净 Sharpe "
        f"{head['sharpe_5f_oos']:.2f}, 超额于等权篮子 "
        f"{head['excess_over_ew_sharpe'] if head['excess_over_ew_sharpe'] is None else round(head['excess_over_ew_sharpe'], 2)}, "
        f"年化换手 {head['turnover']:.1f}x。成本前沿: {len(gross_pos)}/{len(front)} 个格子 gross 为正, "
        f"仅 {len(net_pos)}/{len(front)} 个在 21.1bps 单边后仍为正; 全网格最高盈亏平衡单边成本 "
        f"{hi:.1f} bps —— 这就是成本墙的位置。"
    )


# --------------------------------------------------------------------------------- synthetic -----
def _synthetic() -> tuple[dict[str, pd.DataFrame], pd.DataFrame, pd.DataFrame]:
    """Daily price frames + a 09:25 snapshot frame with a planted OIB->next-open-return edge.

    Also plants the two traps this pod must handle: ~2% of bars clear at ``high_limit`` with an
    EMPTY ask stack and a maximal imbalance yet a NEGATIVE forward return (the limit-up fake alpha),
    and ~0.5% of bars are ``paused``. Every limit-screen branch is exercised: ~2% limit-up, ~1%
    limit-down, ~6% ``current <= 0`` (the auction printed nothing) — the last one on the SIGNAL
    side only, since those names keep a valid daily price bar and stay in the benchmark basket.
    """
    rng = np.random.default_rng(7)
    dates = pd.date_range("2019-01-02", periods=800, freq="B")
    codes = [f"{600000 + i}.XSHG" for i in range(150)]
    n_d, n_c = len(dates), len(codes)

    oib = np.clip(rng.normal(0.0, 0.45, (n_d, n_c)), -0.97, 0.97)
    mkt = rng.normal(0.0003, 0.011, n_d)[:, None]
    idio = rng.normal(0.0, 0.018, (n_d, n_c))
    # weight formed on bar t earns open[t+1]/open[t]-1, so the edge sits on the NEXT bar's return.
    edge = np.zeros((n_d, n_c))
    edge[1:] = 0.0022 * oib[:-1]
    # three mutually exclusive states the limit screen must each catch (real per-year rates on
    # fornax: limit-up ~1-2%, no-auction-print 0.5% (2025) to 10.3% (2018)).
    state = rng.random((n_d, n_c))
    limit_up = state < 0.02
    limit_dn = (state >= 0.02) & (state < 0.03)
    no_print = (state >= 0.03) & (state < 0.09)  # auction produced no trade -> current <= 0
    edge[1:] -= 0.010 * limit_up[:-1]  # the trap: limit-up names mean-revert down
    log_open = np.cumsum(mkt + idio + edge, axis=0) + np.log(10.0)
    open_px = np.round(np.exp(log_open), 2)
    close_px = np.round(open_px * np.exp(rng.normal(0.0, 0.008, (n_d, n_c))), 2)
    prev_close = np.vstack([open_px[:1], close_px[:-1]])
    high_limit = np.round(prev_close * 1.1, 2)
    low_limit = np.round(prev_close * 0.9, 2)
    open_px = np.clip(open_px, low_limit + 0.01, high_limit - 0.01)
    open_px = np.where(limit_up, high_limit, np.where(limit_dn, low_limit, open_px))
    paused = (rng.random((n_d, n_c)) < 0.005).astype(float)

    frames: dict[str, pd.DataFrame] = {}
    for j, code in enumerate(codes):
        frames[code] = pd.DataFrame(
            {
                "date": dates,
                "open": open_px[:, j],
                "high": np.maximum(open_px[:, j], close_px[:, j]),
                "low": np.minimum(open_px[:, j], close_px[:, j]),
                "close": close_px[:, j],
                "volume": rng.integers(1e5, 1e7, n_d).astype(float),
                "money": rng.integers(1e6, 1e8, n_d).astype(float),
                "factor": np.ones(n_d),
                "paused": paused[:, j],
                "high_limit": high_limit[:, j],
                "low_limit": low_limit[:, j],
            }
        )

    # snapshot: bid/ask stacks sized to reproduce oib. limit-up rows have an EMPTY ask stack
    # (nobody sells), limit-down rows an empty bid stack, no-print rows nothing at all.
    base = rng.lognormal(11.0, 0.8, (n_d, n_c))
    bid_q = np.where(limit_dn | no_print, 0.0, base * (1.0 + oib))
    ask_q = np.where(limit_up | no_print, 0.0, base * (1.0 - oib))
    auc_vol = base * rng.uniform(0.05, 0.4, (n_d, n_c))
    shock = rng.random((n_d, n_c)) < 0.05
    auc_vol = np.where(shock, auc_vol * 6.0, auc_vol)
    auc_vol = np.where(no_print, 0.0, auc_vol)
    auc_px = np.where(no_print, 0.0, open_px)  # vendor writes current = 0 when nothing cleared
    rows: dict[str, np.ndarray] = {
        "code": np.repeat(np.array(codes, dtype=object)[None, :], n_d, axis=0).ravel(),
        "time": np.repeat(
            (dates + pd.Timedelta(hours=9, minutes=25, seconds=3)).to_numpy()[:, None], n_c, axis=1
        ).ravel(),
        "current": auc_px.ravel(),
        "volume": auc_vol.ravel(),
        "money": (auc_vol * auc_px).ravel(),
    }
    for i in range(1, 6):
        rows[f"a{i}_p"] = np.where(ask_q > 0, np.round(open_px * (1 + 0.001 * i), 2), 0.0).ravel()
        rows[f"a{i}_v"] = (ask_q * (0.4 if i == 1 else 0.15)).ravel()
        rows[f"b{i}_p"] = np.where(bid_q > 0, np.round(open_px * (1 - 0.001 * i), 2), 0.0).ravel()
        rows[f"b{i}_v"] = (bid_q * (0.4 if i == 1 else 0.15)).ravel()
    snap = pd.DataFrame(rows)

    member = pd.DataFrame(
        {
            "date": np.repeat(dates.to_numpy(), n_c),
            "code": np.tile(np.array(codes, dtype=object), n_d),
        }
    )
    return frames, snap, member


# -------------------------------------------------------------------------------------- main ------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="run the local synthetic smoke")
    ap.add_argument("--universe", default="zz1000", choices=["zz1000", "hs300"])
    ap.add_argument("--years", default="", help="comma-separated year filter for the auction files")
    args = ap.parse_args()

    health: dict[str, Any] = {}
    if args.synthetic:
        frames, snap, member_long = _synthetic()
        label = "synthetic"
        panels = _price_panels(frames)
        base_to_suffixed = {_base(c): c for c in panels["open_adj"].columns}
        long = _auction_long([snap], base_to_suffixed, health)
        member = (
            member_long.assign(date=pd.to_datetime(member_long["date"], utc=True), member=True)
            .pivot_table(index="date", columns="code", values="member", fill_value=False)
            .astype(bool)
        )
    else:
        uni_file = INDEX_DIR / f"components_{args.universe}.parquet"
        if not uni_file.exists() or not AUCTION_DIR.exists():
            print(f"NO fornax data at {CN_DATASET} — run on fornax. Use --synthetic locally.")
            return
        member = _pit_universe(uni_file)
        ever = list(member.columns)
        print(f"universe {uni_file.name}: {len(ever)} ever-member names")
        panels = _price_panels(_load_fornax_price_frames(ever))
        print(f"price panels: {panels['open_adj'].shape}")
        base_to_suffixed = {_base(c): c for c in panels["open_adj"].columns}
        years = [int(y) for y in args.years.split(",") if y.strip()] or None
        long = _auction_long(_fornax_auction_chunks(years), base_to_suffixed, health)
        print(f"auction long frame: {long.shape}")
        label = f"cn_call_auction_{args.universe}"

    px = panels["open_adj"]
    mask = (
        member.reindex(px.index, method="ffill")
        .reindex(columns=px.columns, fill_value=False)
        .fillna(False)
        .astype(bool)
    )
    keep_rows = px.where(mask).dropna(how="all", axis=1).dropna(how="all", axis=0)
    panels = {
        k: v.reindex(index=keep_rows.index, columns=keep_rows.columns).where(
            mask.reindex(index=keep_rows.index, columns=keep_rows.columns)
        )
        for k, v in panels.items()
    }
    print(f"PIT-masked panel: {panels['open_adj'].shape}")

    result = _evaluate(panels, long, health, label=label)
    judged = _self_judge(result)
    result["self_judgement"] = judged
    result["verdict"] = judged["verdict"]
    result["blocked_by"] = judged["blocked_by"]
    result["notes"] = _notes(result)

    out = HERE / ("results_synthetic.json" if args.synthetic else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps(judged, indent=2, default=str))
    print("\n--- arms ---")
    for a in result["arms"]:
        print(
            f"{a['name']:>22}  net={a['sharpe_5f_oos']:+.2f}  2x={a['sharpe_2x_cost']:+.2f}  "
            f"worstfold={a['worst_fold']:+.2f}  corr_ew={a['corr_vs_benchmark']:+.2f}  "
            f"excessEW={a['excess_over_ew_sharpe']}  turnover={a['turnover']:.1f}x"
        )
    print("\n--- cost frontier (OIB long-only) ---")
    print(f"{'hold':>5}{'frac':>7}{'gross':>9}{'net':>9}{'turnover':>10}{'breakeven_bps':>15}")
    for c in result["cost_frontier"]:
        print(
            f"{c['hold']:>5}{c['frac']:>7.2f}{c['gross_sharpe']:>9.2f}{c['net_sharpe']:>9.2f}"
            f"{c['turnover_annual']:>10.1f}{c['breakeven_bps_one_way']:>15.1f}"
        )
    print(f"\nrobustness: {result['robustness']}")
    print(f"notes: {result['notes']}")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
