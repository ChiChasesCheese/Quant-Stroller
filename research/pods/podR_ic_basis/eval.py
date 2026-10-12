"""Pod R -- CN index-futures basis roll-down: long IC (+cash) instead of CSI500 total return.

Pre-registration: ``README.md`` in this directory (committed before any real-data run).

**What is judged.** The EXCESS series of a fully-collateralised long index future over the index
total return, per unit of capital::

    r_c,t = F_c,t / F_c,t-1 - 1                      # one contract's own price return (no splice)
          + (1 - m_t) * rf_t-1 * dcal / 365          # idle cash at SHIBOR 3M; margin earns zero
          - (S_t / S_t-1 - 1 + d_t)                  # index total return (price + ex-date yield)

Who pays: neutral / hedged products are *forced* to short IC/IM (A-share stock borrow is scarce),
so the futures trade at a persistent discount to fair value; a long holder collects that hedging
premium as the contract converges to spot.

**Arms (k=2, both charged):** ``ic_rolldown`` (IC vs CSI500 TR, headline) and ``im_rolldown``
(IM vs CSI1000 TR, report-only -- 2022-07 onward is too short to judge). One roll rule, no sweep.

**Engine plumbing.** The bundle carries one column per contract whose ``close`` compounds that
contract's excess return over its own life; the signal is a PIT state machine that holds exactly
one contract (weight 1) and re-selects only when the held contract is within ``ROLL_DTE`` calendar
days of its last trading day, picking the largest dividend-adjusted annualised discount among
liquid contracts. A roll is therefore a real ``|dw| = 2`` in the engine and pays two legs through
the per-(date, contract) ``fee_bps`` panel. Every contract column is declared ``excess_return`` in
the ledger's carry convention (#730): the cash credit and the index TR are already inside it, so
no UST3M net-exposure financing is charged on top (that would put a USD rate on a CNY book).

There is no ``cn.futures`` market yaml, so ``market=None`` / ``construct=None`` (the ``cn.stock``
lot / price-limit / stamp-duty physics are wrong for futures -- same choice as podK), with the
full futures cost passed explicitly.

Run on fornax::

    FORNAX_DIR=workspace/zc/pods-run-podR_ic_basis scripts/pod_fleet.sh run podR_ic_basis

Local synthetic positive + negative control::

    uv run python research/pods/podR_ic_basis/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.engine import VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.core.financing import CarryConvention
from quant.core.research import purged_embargo_split
from quant.data.cn_ashare import cn_archive_root, cn_index_close, cn_root
from quant.data.quality import audit_bars
from quant.experiment.harness import run_experiment

HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger"  # pod-local scratch ledger; the PM promotes rows into canonical

# ------------------------------------------------------------------------- pre-registered config --
FAMILY = "cn_index_futures_basis"
N_TRIALS = 2  # ic_rolldown + im_rolldown; charged to BOTH arms (new family, nothing inherited)
PPY = 243  # A-share / CFFEX sessions per year
N_FOLDS = 5
HOLDING = 21  # declared cadence for the truncation gate; the rule rolls ~quarterly
LOOKBACK = 21

ROLL_DTE = 7  # re-select when the held contract is <= 7 calendar days from its last trading day
MIN_DTE = 20  # a candidate must have > 20 calendar days left
MIN_OI_SHARE = 0.10  # ... and >= 10% of the variety's open interest that day (PIT liquidity)

COMM_BPS = 0.5  # per leg: CFFEX 0.23 bps + broker
TICK_PTS = 0.2  # IC / IM tick
SLIP_TICKS = 2.0
SLIP_TICKS_RESTRICTED = 6.0
RESTRICTED = ("2015-09-07", "2019-04-21")  # CFFEX trading restrictions: far months dried up
BROKER_MARGIN_ADD = 0.03
# CFFEX speculative margin for IC (approximate step schedule); IM listed at 12%.
MARGIN_STEPS: tuple[tuple[str, float], ...] = (
    ("2000-01-01", 0.10),
    ("2015-08-26", 0.20),
    ("2015-08-28", 0.30),
    ("2015-09-07", 0.40),
    ("2017-02-17", 0.30),
    ("2018-12-03", 0.15),
    ("2019-04-22", 0.12),
)

REGIME_SPLIT = "2023-01-01"
REGIMES: dict[str, tuple[str, str]] = {
    "listing_2015": ("2015-01-01", "2015-09-06"),
    "restricted_2015_2019": RESTRICTED,
    "normalised_2019_2022": ("2019-04-22", "2022-12-31"),
    "post_2023": (REGIME_SPLIT, "2099-12-31"),
}

# pass criteria (README §通过标准) -- headline arm only
BREAKEVEN_SHARPE = 0.647  # breakeven_sharpe(k=2, T=11.2y)
FLOOR_SHARPE = 0.497
MAX_ABS_CORR = 0.4


@dataclass(frozen=True)
class Arm:
    name: str
    variety: str
    index_code: str
    weights_name: str
    headline: bool


ARMS = (
    Arm("ic_rolldown", "IC", "000905.XSHG", "zz500", headline=True),
    Arm("im_rolldown", "IM", "000852.XSHG", "zz1000", headline=False),
)


@dataclass(frozen=True)
class VarietyData:
    """Everything one arm needs, all on UTC daily indices."""

    fut_close: pd.DataFrame  # date x contract, raw futures close
    oi: pd.DataFrame  # date x contract, open interest
    expiry: pd.Series  # contract -> last trading day (UTC)
    spot: pd.Series  # price index level
    div: pd.Series  # index dividend yield going ex on each day (fraction of index)
    rf: pd.Series  # annual short rate (decimal), forward-filled
    receipts: dict[str, Any]


# ------------------------------------------------------------------------------------- helpers ---
def _utc(s: Any) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(pd.to_datetime(s))
    return idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")


def margin_series(index: pd.DatetimeIndex) -> pd.Series:
    """Exchange margin + broker add-on on each date (fraction of notional that earns nothing)."""
    steps = pd.Series(
        [m for _, m in MARGIN_STEPS], index=_utc([d for d, _ in MARGIN_STEPS])
    ).sort_index()
    return steps.reindex(index.union(steps.index)).ffill().reindex(index) + BROKER_MARGIN_ADD


def third_friday(year: int, month: int) -> pd.Timestamp:
    first = pd.Timestamp(year=year, month=month, day=1)
    offset = (4 - first.weekday()) % 7
    return (first + pd.Timedelta(days=offset + 14)).tz_localize("UTC")


def _sharpe(r: pd.Series) -> float:
    r = r.dropna()
    if len(r) < 20 or float(r.std()) == 0.0:
        return float("nan")
    return float(compute_metrics((1 + r).cumprod(), periods_per_year=PPY).sharpe)


def _ann_mean(r: pd.Series) -> float:
    r = r.dropna()
    return float(r.mean() * PPY) if len(r) else float("nan")


def _slice(r: pd.Series, lo: str, hi: str) -> pd.Series:
    return r.loc[(r.index >= pd.Timestamp(lo, tz="UTC")) & (r.index <= pd.Timestamp(hi, tz="UTC"))]


# ------------------------------------------------------------------------------- bundle builder --
def excess_close_panel(vd: VarietyData, index: pd.DatetimeIndex) -> tuple[pd.DataFrame, dict]:
    """Per-contract compounded excess return (the panel the engine trades) + the components."""
    fut = vd.fut_close.reindex(index)
    alive = fut.notna().cumsum().gt(0) & fut[::-1].notna().cumsum()[::-1].gt(0)
    fut = fut.ffill(limit=5).where(alive)
    fret = fut.pct_change(fill_method=None)
    spot = vd.spot.reindex(index).ffill()
    sret = spot.pct_change(fill_method=None).fillna(0.0)
    div = vd.div.reindex(index).fillna(0.0)
    dcal = index.to_series().diff().dt.days.fillna(1.0).to_numpy()
    rf = vd.rf.reindex(index.union(vd.rf.index)).ffill().reindex(index).shift(1).bfill()
    margin = margin_series(index)
    cash = (1.0 - margin) * rf * dcal / 365.0
    bench = sret + div
    ex = fret.add(cash - bench, axis=0)
    started = alive & fret.notna()
    close = (1.0 + ex.where(started, 0.0)).cumprod().where(alive)
    comps = {"fret": fret, "spot_ret": sret, "div": div, "cash": cash, "rf": rf, "margin": margin}
    return close, comps


def expected_dividend_panel(
    div: pd.Series, index: pd.DatetimeIndex, expiry: pd.Series
) -> pd.DataFrame:
    """PIT expected dividend yield until each contract's expiry: last year's same window.

    ``D_hat[t, c] = sum(d over (t - 365d, expiry_c - 365d])`` -- realised dividends only, with the
    window's right edge clipped to ``t`` so no row ever reads a dividend dated after itself.
    """
    d = div.sort_index()
    cum = d.cumsum()

    def cum_at(ts: np.ndarray) -> np.ndarray:
        pos = np.searchsorted(cum.index.asi8, ts, side="right") - 1
        out = np.where(pos >= 0, cum.to_numpy()[np.clip(pos, 0, None)], 0.0)
        return out

    year = pd.Timedelta(days=365).value
    t = index.asi8
    out = np.empty((len(index), len(expiry)))
    for j, exp in enumerate(expiry.to_numpy()):
        right = np.minimum(pd.Timestamp(exp).value - year, t)
        out[:, j] = np.maximum(cum_at(right) - cum_at(t - year), 0.0)
    return pd.DataFrame(out, index=index, columns=expiry.index)


def fee_panel(
    spot: pd.Series, index: pd.DatetimeIndex, cols: list[str], mult: float
) -> pd.DataFrame:
    s = spot.reindex(index).ffill()
    restricted = (index >= pd.Timestamp(RESTRICTED[0], tz="UTC")) & (
        index <= pd.Timestamp(RESTRICTED[1], tz="UTC")
    )
    ticks = np.where(restricted, SLIP_TICKS_RESTRICTED, SLIP_TICKS)
    bps = mult * (COMM_BPS + ticks * TICK_PTS / s.to_numpy() * 1e4)
    return pd.DataFrame(np.tile(bps[:, None], (1, len(cols))), index=index, columns=cols)


def build_bundle(vd: VarietyData) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    first = vd.fut_close.dropna(how="all").index.min()
    last = min(vd.fut_close.dropna(how="all").index.max(), vd.spot.index.max())
    index = vd.spot.loc[(vd.spot.index >= first) & (vd.spot.index <= last)].index
    index = pd.DatetimeIndex(index)
    close, comps = excess_close_panel(vd, index)
    cols = [c for c in close.columns if close[c].notna().sum() >= 5]
    close = close[cols]
    expiry = vd.expiry.reindex(cols)
    bundle = {
        "close": close,
        "fut_close": vd.fut_close.reindex(index=index, columns=cols),
        "oi": vd.oi.reindex(index=index, columns=cols),
        "spot": vd.spot.reindex(index).ffill().to_frame("spot"),
        "div_hat": expected_dividend_panel(vd.div, index, expiry),
    }
    return bundle, {"index": index, "expiry": expiry, "comps": comps}


# ------------------------------------------------------------------------------------- signals ---
def _state_machine(
    b: dict[str, pd.DataFrame], expiry: pd.Series, *, front_month: bool
) -> pd.DataFrame:
    fut = b["fut_close"]
    idx = pd.DatetimeIndex(fut.index)
    cols = list(fut.columns)
    exp_ns = np.array([pd.Timestamp(expiry[c]).value for c in cols], dtype=np.int64)
    dte = (exp_ns[None, :] - idx.asi8[:, None]) / 86_400e9
    fv = fut.to_numpy(dtype=float)
    oi = b["oi"].reindex(index=idx, columns=cols).to_numpy(dtype=float)
    tot = np.nansum(oi, axis=1, keepdims=True)
    spot = b["spot"]["spot"].reindex(idx).to_numpy(dtype=float)[:, None]
    dhat = b["div_hat"].reindex(index=idx, columns=cols).to_numpy(dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        basis = (spot * (1.0 - dhat) - fv) / spot * 365.0 / dte
    live = np.isfinite(fv) & (dte > MIN_DTE)
    eligible = live if front_month else live & (np.nan_to_num(oi) >= MIN_OI_SHARE * tot)
    w = np.zeros_like(fv)
    held = -1
    for i in range(len(idx)):
        if held >= 0 and (dte[i, held] <= ROLL_DTE or not np.isfinite(fv[i, held])):
            held = -1
        if held < 0:
            cand = np.flatnonzero(eligible[i])
            if cand.size:
                if front_month:
                    held = int(cand[np.argmin(dte[i, cand])])
                else:
                    sc = np.nan_to_num(basis[i, cand], nan=-np.inf)
                    held = int(cand[np.argmax(sc)])
        if held >= 0:
            w[i, held] = 1.0
    return pd.DataFrame(w, index=idx, columns=cols)


def make_signal(expiry: pd.Series, *, front_month: bool = False) -> Any:
    def sig(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _state_machine(b, expiry, front_month=front_month)

    return sig


def truncation_selfcheck(sig: Any, bundle: dict[str, pd.DataFrame], n_cuts: int = 6) -> dict:
    """Holding path on truncated data must equal the full path up to the cut (PIT receipt)."""
    full = sig(bundle)
    idx = full.index
    mism = 0
    cuts = [idx[int(len(idx) * k / (n_cuts + 1))] for k in range(1, n_cuts + 1)]
    for cut in cuts:
        part = sig({k: v.loc[:cut] for k, v in bundle.items()})
        if not np.allclose(part.to_numpy(), full.loc[:cut].to_numpy()):
            mism += 1
    return {"n_cuts": len(cuts), "n_mismatch": mism, "ok": mism == 0}


# ------------------------------------------------------------------------------- arm evaluation --
def _held_path(w: pd.DataFrame) -> pd.Series:
    held = w.idxmax(axis=1).where(w.sum(axis=1) > 0)
    return held


def _path_returns(
    w: pd.DataFrame, close: pd.DataFrame, fee: pd.DataFrame
) -> tuple[pd.Series, pd.Series]:
    """Full-sample (not CV) net return of a deterministic rule: report-only diagnostics."""
    rets = close.pct_change(fill_method=None)
    lag = w.shift(1).fillna(0.0)
    gross = (lag * rets).sum(axis=1)
    cost = (lag.diff().abs().fillna(lag.abs()) * fee / 1e4).sum(axis=1)
    return gross - cost, gross


def evaluate_arm(arm: Arm, vd: VarietyData, label: str) -> dict[str, Any]:
    bundle, info = build_bundle(vd)
    index: pd.DatetimeIndex = info["index"]
    expiry: pd.Series = info["expiry"]
    cols = list(bundle["close"].columns)
    sig = make_signal(expiry)
    fee1 = fee_panel(vd.spot, index, cols, 1.0)
    fee2 = fee_panel(vd.spot, index, cols, 2.0)
    carry = CarryConvention(
        legs=dict.fromkeys(cols, "excess_return"),
        sources={
            "rate": "SHIBOR 3M credited inside each contract column on (1 - margin) of notional",
            "legs": f"long {arm.variety} contract + idle cash - {arm.index_code} total return",
        },
    )
    print(
        f"[{arm.name}] {len(cols)} contracts x {len(index)} sessions "
        f"{index[0].date()} -> {index[-1].date()}",
        flush=True,
    )
    res = run_experiment(
        sig,
        bundle,
        family=FAMILY,
        stack="alpha",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=N_TRIALS,
        n_folds=N_FOLDS,
        periods_per_year=PPY,
        fee_bps=fee1,
        cost_scenario="central",
        market=None,  # no cn.futures yaml: cn.stock physics would be wrong for futures
        construct=None,
        carry=carry,
        ledger_root=LEDGER,
        use_ledger_trials=False,  # the honest family count (2) is passed explicitly
        exp_id=f"podR_{arm.name}_{label}",
    )
    oos: pd.Series = res.detail["oos_returns"]
    embargo = max(LOOKBACK, HOLDING)
    folds = []
    for _tr, test in purged_embargo_split(index, n_folds=N_FOLDS, embargo=embargo):
        r = oos.reindex(test)
        folds.append(
            {
                "start": str(test.min().date()),
                "end": str(test.max().date()),
                "sharpe": _sharpe(r),
                "ann_excess": _ann_mean(r),
            }
        )
    fold_sr = [f["sharpe"] for f in folds]

    eng = VectorEngine()
    r2, _, _ = eng.oos_returns(sig, bundle, n_folds=N_FOLDS, embargo=embargo, fee=fee2 / 1e4)
    r0, w0, _ = eng.oos_returns(sig, bundle, n_folds=N_FOLDS, embargo=embargo, fee=0.0)

    # ---- report-only diagnostics on the deterministic full-sample path ---------------------
    w = sig(bundle)
    net, gross = _path_returns(w, bundle["close"], fee1)
    held = _held_path(w)
    n_rolls = int((held != held.shift(1)).sum() - 1)
    comps = info["comps"]
    lag = w.shift(1).fillna(0.0)
    on = lag.sum(axis=1) > 0
    fut_part = (lag * comps["fret"]).sum(axis=1)
    decomposition = {
        "futures_minus_spot_price_ann": _ann_mean((fut_part - comps["spot_ret"]).where(on)),
        "dividends_paid_by_benchmark_ann": -_ann_mean(comps["div"].where(on)),
        # cash at rf on the FULL notional; the margin share's lost interest is the next line
        "cash_credit_gross_ann": _ann_mean(
            (comps["rf"] * index.to_series().diff().dt.days / 365.0).where(on)
        ),
        "margin_drag_ann": -_ann_mean(
            (comps["margin"] * comps["rf"] * index.to_series().diff().dt.days / 365.0).where(on)
        ),
        "roll_and_trade_cost_ann": _ann_mean((gross - net).where(on)),
        "net_excess_ann": _ann_mean(net.where(on)),
    }
    # held-contract annualised dividend-adjusted basis (PIT, at close t) + raw front basis by year
    fut = bundle["fut_close"]
    spot = bundle["spot"]["spot"]
    exp_ns = np.array([pd.Timestamp(expiry[c]).value for c in cols], dtype=np.int64)
    dte = pd.DataFrame(
        (exp_ns[None, :] - index.asi8[:, None]) / 86_400e9, index=index, columns=cols
    )
    adj_basis = (spot.to_numpy()[:, None] * (1 - bundle["div_hat"]) - fut).div(spot, axis=0) * (
        365.0 / dte
    )
    held_basis = (adj_basis * w).sum(axis=1).where(w.sum(axis=1) > 0)
    front = dte.where(fut.notna() & (dte > ROLL_DTE)).idxmin(axis=1)
    raw_front = pd.Series(
        [
            (spot.iloc[i] - fut.iloc[i][c]) / spot.iloc[i] * 365.0 / dte.iloc[i][c]
            if isinstance(c, str)
            else np.nan
            for i, c in enumerate(front)
        ],
        index=index,
    )
    years = index.year
    yearly = pd.DataFrame(
        {
            "excess_ann": net.groupby(years).mean() * PPY,
            "excess_sharpe": net.groupby(years).apply(_sharpe),
            "held_adj_basis_ann_mean": held_basis.groupby(years).mean(),
            "front_raw_basis_ann_mean": raw_front.groupby(years).mean(),
            "dividend_yield_sum": comps["div"].groupby(years).sum(),
            "rf_mean": comps["rf"].groupby(years).mean(),
        }
    )

    # hedge cost of a SHORT (zz1000 sleeve): -(long excess) + the short's own roll cost
    hedge: dict[str, Any] = {}
    for rule, s in (("front_month", make_signal(expiry, front_month=True)), ("this_rule", sig)):
        wh = s(bundle)
        n_h, g_h = _path_returns(wh, bundle["close"], fee1)
        cost_h = g_h - n_h
        onh = wh.shift(1).fillna(0.0).sum(axis=1) > 0
        short_cost = (g_h + cost_h).where(
            onh
        )  # a short pays the long's gross excess + its own cost
        hedge[rule] = {
            "ann_cost_full": _ann_mean(short_cost),
            "ann_cost_post_2023": _ann_mean(_slice(short_cost, REGIME_SPLIT, "2099-12-31")),
            "ann_cost_pre_2023": _ann_mean(_slice(short_cost, "2000-01-01", "2022-12-31")),
            "roll_cost_ann": _ann_mean(cost_h.where(onh)),
        }

    regimes = {
        k: {
            "sharpe": _sharpe(_slice(oos, lo, hi)),
            "ann_excess": _ann_mean(_slice(oos, lo, hi)),
            "n_obs": int(_slice(oos, lo, hi).dropna().shape[0]),
        }
        for k, (lo, hi) in REGIMES.items()
    }
    # The harness scores an anchored walk-forward (OOS = the last ~half of the span), so the OOS
    # regimes above cannot see 2015-2020. The rule fits nothing, so the full-sample path is a
    # legitimate REPORT-ONLY view of every regime -- never a gate input.
    net_on = net.where(on)
    regimes_full_path = {
        k: {
            "sharpe": _sharpe(_slice(net_on, lo, hi)),
            "ann_excess": _ann_mean(_slice(net_on, lo, hi)),
            "n_obs": int(_slice(net_on, lo, hi).dropna().shape[0]),
        }
        for k, (lo, hi) in REGIMES.items()
    }
    pre = _slice(oos, "2000-01-01", "2022-12-31")
    post = _slice(oos, REGIME_SPLIT, "2099-12-31")
    bench = (comps["spot_ret"] + comps["div"]).reindex(oos.index)
    common = oos.dropna().index.intersection(bench.dropna().index)
    corr = float(oos.reindex(common).corr(bench.reindex(common))) if len(common) > 30 else np.nan
    beta = (
        float(
            np.cov(oos.reindex(common), bench.reindex(common))[0, 1] / bench.reindex(common).var()
        )
        if len(common) > 30
        else float("nan")
    )
    fe = bundle["fut_close"]
    sample = [c for c in cols if fe[c].notna().sum() > 30][-3:]
    audits = {
        c: audit_bars(
            pd.DataFrame(
                {
                    "ts": fe[c].dropna().index,
                    **{k: fe[c].dropna().to_numpy() for k in ("open", "high", "low", "close")},
                    "volume": np.ones(int(fe[c].notna().sum())),
                }
            )
        ).to_dict()
        for c in sample
    }
    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    return {
        "arm": arm.name,
        "headline": arm.headline,
        "family": FAMILY,
        "variety": arm.variety,
        "benchmark": f"{arm.index_code} total return (price + reconstructed ex-date dividends)",
        "span": [str(index[0].date()), str(index[-1].date())],
        "years": round(len(index) / PPY, 2),
        "n_contracts": len(cols),
        "n_trials_charged": N_TRIALS,
        "sharpe_5f_oos": float(res.sharpe),
        "verdict_gates": res.verdict,
        "gates": {g.name: {"severity": g.severity.value, "message": g.message} for g in res.gates},
        "dsr_prob": float(dsr.detail.get("prob", np.nan)) if dsr is not None else float("nan"),
        "max_dd": float(res.detail.get("max_dd", np.nan)),
        "per_fold": folds,
        "per_fold_oos_sharpe": fold_sr,
        "worst_fold": float(np.nanmin(fold_sr)) if np.isfinite(fold_sr).any() else float("nan"),
        "sharpe_2x_cost": _sharpe(r2),
        "sharpe_gross_no_cost": _sharpe(r0),
        "ann_excess_oos": _ann_mean(oos),
        "ann_te_oos": float(oos.std() * np.sqrt(PPY)),
        "turnover_ann": float(w0.diff().abs().sum(axis=1).mean() * PPY),
        "n_rolls_full_path": n_rolls,
        "oos_span": [str(oos.index.min().date()), str(oos.index.max().date())],
        "regime_split": regimes,
        "regime_split_full_path_report_only": regimes_full_path,
        "sharpe_full_path_report_only": _sharpe(net_on),
        "ann_excess_full_path_report_only": _ann_mean(net_on),
        "sharpe_pre_2023": _sharpe(pre),
        "sharpe_post_2023": _sharpe(post),
        "ann_excess_post_2023": _ann_mean(post),
        "corr_vs_index_tr": corr,
        "beta_vs_index_tr": beta,
        "decomposition_full_path": decomposition,
        "yearly": {str(k): v for k, v in yearly.round(5).to_dict(orient="index").items()},
        "hedge_cost_short": hedge,
        "truncation_selfcheck": truncation_selfcheck(sig, bundle),
        "lots_at_usd_500k": _lots(vd.spot, arm),
        "audit_bars_sample": audits,
        "receipts": vd.receipts,
    }


def _lots(spot: pd.Series, arm: Arm) -> dict[str, float]:
    mult = 200.0  # CNY per index point for both IC and IM
    last = float(spot.dropna().iloc[-1])
    cny = 500_000 * 7.1
    return {"index_last": last, "cny_per_lot": last * mult, "lots": cny / (last * mult)}


def judge(headline: dict[str, Any]) -> dict[str, Any]:
    h = headline
    checks = {
        "P1_harness_pass": h["verdict_gates"] == "PASS",
        "P2_sharpe_ge_breakeven": bool(h["sharpe_5f_oos"] >= BREAKEVEN_SHARPE),
        "P3_worst_fold_ge_0": bool(np.isfinite(h["worst_fold"]) and h["worst_fold"] >= 0),
        "P4_2x_cost_ge_floor": bool(
            np.isfinite(h["sharpe_2x_cost"]) and h["sharpe_2x_cost"] >= FLOOR_SHARPE
        ),
        "P5_post_2023_positive": bool(
            np.isfinite(h["sharpe_post_2023"]) and h["sharpe_post_2023"] > 0
        ),
        "P6_not_disguised_beta": bool(
            np.isfinite(h["corr_vs_index_tr"]) and abs(h["corr_vs_index_tr"]) < MAX_ABS_CORR
        ),
    }
    passed = all(checks.values())
    cause = None
    if not passed:
        order = [
            ("P5_post_2023_positive", "decay: the discount closed after 2023 (edge gone today)"),
            (
                "P3_worst_fold_ge_0",
                "worst fold: basis widening (2015 crash / restriction era) loses",
            ),
            ("P1_harness_pass", "harness gate(s) failed (DSR or other)"),
            ("P2_sharpe_ge_breakeven", "Sharpe below breakeven"),
            ("P4_2x_cost_ge_floor", "cost: dies at 2x cost"),
            ("P6_not_disguised_beta", "beta: excess co-moves with the index"),
        ]
        cause = "; ".join(msg for k, msg in order if not checks[k])
    return {
        "verdict": "PASS" if passed else "REJECT",
        "confirmed": False,
        "confirmed_note": (
            "research gate only; execution gate (Nautilus / book_e2e) not run for CN index futures"
        ),
        "checks": checks,
        "death_cause": cause,
    }


# ------------------------------------------------------------------------------- fornax loaders ---
FUT_DAILY = cn_archive_root() / "cn_futures" / "daily"
FUT_META = cn_archive_root() / "cn_futures" / "meta" / "securities.parquet"
#: vendor spliced continuous series (主力/指数连续) -- never a tradable contract
CONTINUOUS_SUFFIXES = frozenset({"8888", "9999", "0000"})


def _load_contracts(variety: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    meta = pd.read_parquet(FUT_META)
    meta = meta[meta["code"].astype(str).str.match(rf"^{variety}\d{{4}}\.CCFX$")]
    end = pd.Series(pd.to_datetime(meta["end_date"]).to_numpy(), index=meta["code"].astype(str))
    closes: dict[str, pd.Series] = {}
    ois: dict[str, pd.Series] = {}
    expiry: dict[str, pd.Timestamp] = {}
    for fp in sorted(FUT_DAILY.glob(f"{variety}[0-9][0-9][0-9][0-9].CCFX.parquet")):
        code = fp.name.removesuffix(".parquet")
        # Run 1 (invalid, quarantined) let IC9999 through this glob: its far-future end_date
        # made it the "largest annualised discount" forever, so the rule held the splice.
        if code[len(variety) : len(variety) + 4] in CONTINUOUS_SUFFIXES:
            continue
        d = pd.read_parquet(fp, columns=["date", "close", "open_interest"]).dropna(subset=["close"])
        d = d[d["close"] > 0]
        if d.empty:
            continue
        ts = _utc(d["date"])
        closes[code] = pd.Series(d["close"].to_numpy(float), index=ts)
        ois[code] = pd.Series(d["open_interest"].to_numpy(float), index=ts)
        e = end.get(code, pd.NaT)
        if pd.notna(e):
            expiry[code] = _utc([e])[0]
        else:
            digits = code[len(variety) : len(variety) + 4]
            expiry[code] = third_friday(2000 + int(digits[:2]), int(digits[2:]))
    close = pd.DataFrame(closes).sort_index()
    return close, pd.DataFrame(ois).reindex_like(close), pd.Series(expiry).reindex(close.columns)


def _load_rf() -> pd.Series:
    d = pd.read_parquet(cn_root() / "macro" / "MAC_LEND_RATE.parquet")
    d = d[(d["currency_id"] == 1) & (d["market_id"] == 5) & (d["term_id"] == 6)]
    s = pd.Series(d["interest_rate"].to_numpy(float) / 100.0, index=_utc(d["day"]))
    return s[~s.index.duplicated(keep="last")].sort_index()


def _load_dividends(weights_names: list[str]) -> tuple[dict[str, pd.Series], dict[str, Any]]:
    """Index ex-date dividend yield, rebuilt from PIT weights x xr_xd pre-tax DPS / prior close."""
    root = cn_root()
    xr = pd.read_parquet(
        root / "finance_extra" / "xr_xd.parquet", columns=["code", "a_xr_date", "bonus_ratio_rmb"]
    )
    xr = xr[xr["a_xr_date"].notna() & (xr["bonus_ratio_rmb"] > 0)]
    xr = xr.drop_duplicates(["code", "a_xr_date", "bonus_ratio_rmb"])
    xr = xr.assign(date=_utc(xr["a_xr_date"]), dps=xr["bonus_ratio_rmb"] / 10.0)
    xr = xr[xr["date"] >= pd.Timestamp("2009-01-01", tz="UTC")]
    xr = xr.groupby(["code", "date"], as_index=False)["dps"].sum()
    weights = {n: pd.read_parquet(root / "index_weights" / f"{n}.parquet") for n in weights_names}
    codes = sorted(set().union(*[set(w["index"].astype(str)) for w in weights.values()]))
    codes = [c for c in codes if c in set(xr["code"])]
    prev_close: dict[tuple[str, pd.Timestamp], float] = {}
    by_code = {c: g for c, g in xr[xr["code"].isin(codes)].groupby("code")}
    n_read = 0
    for c in codes:
        fp = root / "daily" / "price" / f"{c}.parquet"
        if not fp.exists():
            continue
        p = pd.read_parquet(fp, columns=["date", "close"]).dropna()
        n_read += 1
        s = pd.Series(p["close"].to_numpy(float), index=_utc(p["date"])).sort_index()
        for dt in by_code[c]["date"]:
            pos = s.index.searchsorted(dt, side="left") - 1
            if pos >= 0:
                prev_close[(c, dt)] = float(s.iloc[pos])
    out: dict[str, pd.Series] = {}
    rec: dict[str, Any] = {"n_price_files_read": n_read}
    for n, w in weights.items():
        w = w.assign(date=_utc(w["date"]), code=w["index"].astype(str))
        wide = w.pivot_table(index="date", columns="code", values="weight").sort_index()
        snaps = wide.index
        ev = xr[xr["code"].isin(wide.columns)].copy()
        pos = snaps.searchsorted(pd.DatetimeIndex(ev["date"]), side="left") - 1
        ev = ev[pos >= 0]
        pos = pos[pos >= 0]
        wv = wide.to_numpy()
        col_ix = {c: i for i, c in enumerate(wide.columns)}
        ev["w"] = [wv[p, col_ix[c]] for p, c in zip(pos, ev["code"], strict=True)]
        ev["pc"] = [
            prev_close.get((c, d), np.nan) for c, d in zip(ev["code"], ev["date"], strict=True)
        ]
        ev = ev[ev["w"].notna() & (ev["w"] > 0) & ev["pc"].notna()]
        ev["y"] = ev["w"] / 100.0 * ev["dps"] / ev["pc"]
        s = ev.groupby("date")["y"].sum().sort_index()
        out[n] = s
        rec[f"{n}_dividend_yield_by_year"] = s.groupby(s.index.year).sum().round(5).to_dict()
        rec[f"{n}_n_events"] = len(ev)
    return out, rec


def load_fornax() -> dict[str, VarietyData]:
    rf = _load_rf()
    divs, rec = _load_dividends([a.weights_name for a in ARMS])
    out: dict[str, VarietyData] = {}
    for arm in ARMS:
        close, oi, expiry = _load_contracts(arm.variety)
        spot = cn_index_close(arm.index_code)
        print(
            f"[load] {arm.variety}: {close.shape[1]} contracts {close.index.min().date()} -> "
            f"{close.index.max().date()}; spot {len(spot)}",
            flush=True,
        )
        out[arm.name] = VarietyData(
            fut_close=close,
            oi=oi,
            expiry=expiry,
            spot=spot,
            div=divs[arm.weights_name],
            rf=rf,
            receipts={
                "dividends": {
                    k: v for k, v in rec.items() if arm.weights_name in k or k.startswith("n_")
                },
                "rf_source": "MAC_LEND_RATE market 5 term 6 (SHIBOR 3M), /100",
                "rf_mean": float(rf.loc[rf.index >= close.index.min()].mean()),
                "first_contract": str(close.columns[0]),
                "last_contract": str(close.columns[-1]),
            },
        )
    return out


# ------------------------------------------------------------------------------------ synthetic ---
def synthetic_variety(discount: float, seed: int, start: str = "2015-04-16") -> VarietyData:
    """Index + seasonal dividends + a CFFEX-style contract ladder priced at fair value - discount.

    ``F = S * exp((r - q_c - discount_t) * tau)`` with ``q_c`` the true dividends until expiry and
    ``discount_t`` an AR(1) around ``discount``. ``discount > 0`` is the positive control (excess
    must be clearly positive); ``discount = 0`` is fair pricing (excess ~ -margin drag: REJECT).
    """
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, "2026-07-31", tz="UTC")
    n = len(idx)
    spot = pd.Series(5000.0 * np.exp(np.cumsum(rng.normal(0.0002, 0.016, n))), index=idx)
    season = ((idx.month == 6) | (idx.month == 7)).astype(float)
    div = pd.Series(season * 0.015 / max(season.sum() / (n / 252), 1.0), index=idx)
    rf = pd.Series(0.025, index=idx)
    disc = np.zeros(n)
    for t in range(1, n):
        disc[t] = 0.97 * disc[t - 1] + rng.normal(0.0, 0.006)
    disc = discount + disc
    cumd = div.cumsum().to_numpy()
    closes, ois, expiry = {}, {}, {}
    for y in range(idx[0].year, 2027):
        for m in range(1, 13):
            exp = third_friday(y, m)
            if exp < idx[0] or exp > idx[-1] + pd.Timedelta(days=300):
                continue
            listed_days = 280 if m in (3, 6, 9, 12) else 62
            live = (idx > exp - pd.Timedelta(days=listed_days)) & (idx <= exp)
            if live.sum() < 5:
                continue
            tau = (exp.value - idx.asi8) / 86_400e9 / 365.0
            pos_e = min(idx.searchsorted(exp, side="right") - 1, n - 1)
            q = np.clip(cumd[pos_e] - cumd, 0.0, None) if exp <= idx[-1] else 0.015 * tau
            fair = spot.to_numpy() * np.exp((0.025 - disc) * tau) * (1 - q)
            px = np.round(fair * (1 + rng.normal(0, 0.0004, n)) / TICK_PTS) * TICK_PTS
            code = f"IC{y % 100:02d}{m:02d}.CCFX"
            closes[code] = pd.Series(np.where(live, px, np.nan), index=idx)
            ois[code] = pd.Series(np.where(live, 1e5 * np.exp(-tau * 4), np.nan), index=idx)
            expiry[code] = exp
    close = pd.DataFrame(closes)
    return VarietyData(
        fut_close=close,
        oi=pd.DataFrame(ois),
        expiry=pd.Series(expiry),
        spot=spot,
        div=div,
        rf=rf,
        receipts={"synthetic": True, "discount": discount, "seed": seed},
    )


# ------------------------------------------------------------------------------------------ main --
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="local positive/negative control")
    args = ap.parse_args()
    if args.synthetic:
        result: dict[str, Any] = {"pod": "podR_ic_basis", "family": FAMILY, "label": "synthetic"}
        arm = ARMS[0]
        pos = evaluate_arm(arm, synthetic_variety(0.08, seed=1), "synthetic_pos")
        neg = evaluate_arm(arm, synthetic_variety(0.0, seed=2), "synthetic_neg")
        jp, jn = judge(pos), judge(neg)
        result["positive_control"] = {**pos, "judgement": jp}
        result["negative_control"] = {**neg, "judgement": jn}
        result["controls_ok"] = jp["verdict"] == "PASS" and jn["verdict"] == "REJECT"
        result["verdict"] = "CONTROLS_OK" if result["controls_ok"] else "CONTROLS_FAILED"
        out = HERE / "results_synthetic.json"
        print(
            f"positive: SR {pos['sharpe_5f_oos']:.3f} -> {jp['verdict']}  |  "
            f"negative: SR {neg['sharpe_5f_oos']:.3f} -> {jn['verdict']}  controls_ok={result['controls_ok']}"
        )
    else:
        if not FUT_META.exists():
            print(f"no cn_futures meta at {FUT_META} -- run on fornax; use --synthetic locally")
            return
        data = load_fornax()
        arms = {a.name: evaluate_arm(a, data[a.name], "cn_futures") for a in ARMS}
        head = arms["ic_rolldown"]
        j = judge(head)
        result = {
            "pod": "podR_ic_basis",
            "ticket": "qs-2ytu.4",
            "family": FAMILY,
            "label": "cn_index_futures",
            "market": "cn.futures (no market yaml -- costs passed explicitly, market=None)",
            "n_trials": N_TRIALS,
            "trial_accounting": (
                f"new family {FAMILY}: 2 pre-registered arms (IC headline + IM report-only), both "
                "charged n_trials=2; 2x cost, regime split, hedge-cost and controls are "
                "re-evaluations of the same configs (no new trial)"
            ),
            "verdict": j["verdict"],
            "death_cause": j["death_cause"],
            "self_judgement": j,
            "headline": head,
            "arms": arms,
        }
        out = HERE / "results.json"
        for name, a in arms.items():
            print(
                f"== {name}: SR {a['sharpe_5f_oos']:+.3f} folds {[round(x, 2) for x in a['per_fold_oos_sharpe']]} "
                f"2x {a['sharpe_2x_cost']:+.3f} pre23 {a['sharpe_pre_2023']:+.3f} "
                f"post23 {a['sharpe_post_2023']:+.3f} ann_ex {a['ann_excess_oos']:+.4f} "
                f"corr {a['corr_vs_index_tr']:+.2f} -> {a['verdict_gates']}",
                flush=True,
            )
        print(json.dumps(j, indent=2, ensure_ascii=False))
    out.write_text(json.dumps(result, indent=2, default=str, ensure_ascii=False))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
