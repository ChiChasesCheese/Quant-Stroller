"""Pod S — CN wide-book minimum-commission drag: a no-trade band on the construct seam (qs-2ytu.9).

Pre-registration: ``README.md`` (committed before any fornax run). Execution-side measurement of
the CNY 5 per-order commission floor on two existing CN books (the zz1000 sleeve — headline — and
podI2's cheap500 basket) with and without ``quant.core.market_structure.no_trade_band`` at three
pre-registered widths, in three views (VectorEngine tickets, drift-aware vector tickets, real
Nautilus fills via ``quant.experiment.book_e2e``). The sleeve arms also go through
``run_experiment`` (family ``cn_zz1000_futures_hedge``, ``n_trials=14``, ``use_ledger_trials=False``).

``--synthetic`` runs an offline random-walk smoke (positive control: ``B0`` must show floor drag
that the bands cut). Without it the script needs fornax's ``~/dataset`` + the zz1000 score cache.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "podI_lockup_supply"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "podP_predicted_st"))

from cn_lockup_supply import _equal_weight, _hold, limit_aware_construct  # podI, reused
from predicted_st import sleeve_weights  # podP's frozen-sleeve builder, reused

from quant.backtest.metrics import compute_metrics
from quant.core.cost_model import cost_profile
from quant.core.market_structure import compose_constructs, no_trade_band
from quant.data.cn_ashare import cn_iter_price_frames, cn_pit_universe
from quant.data.quality import audit_bars, audit_universe
from quant.experiment.harness import run_experiment

# ------------------------------------------------------------------ pre-registered configuration ---
HERE = Path(__file__).resolve().parent
FAMILY = "cn_zz1000_futures_hedge"  # the sleeve's family; band arms are its execution variants
MARKET = "cn.stock"
UNIVERSE = "zz1000"
COST_SCENARIO = "central"
CAPITAL_CNY = 500_000.0 * 7.2  # propshop ceiling $0.5M
LOT = 100
PPY = 243  # A-share sessions/yr (the sleeve's own scripts)
N_FOLDS = 5
HOLD, FRAC, GROSS = 21, 0.1, 0.95  # frozen zz1000 sleeve (podP README)
N_CHEAP = 500  # podI2 A1 cheap500
BANDS: dict[str, float] = {"B0": 0.0, "B10": 0.10, "B25": 0.25, "B50": 0.50}  # fixed (README)
N_TRIALS_INHERITED = 11  # cn_zz1000_futures_hedge after podP
N_TRIALS_NEW = 3  # B10, B25, B50 (B0 = the family's existing long_only config)
N_TRIALS = N_TRIALS_INHERITED + N_TRIALS_NEW  # 14
D1_MIN_DRAG_CUT = 0.50
D3_MAX_TE = 0.01
HEADLINE_BOOK = "sleeve"
SCORE_FILE = "cn_zoo_score_zz1000.parquet"
LEDGER = HERE / "ledger"  # pod-local scratch ledger; the PM promotes rows

SCEN = cost_profile(MARKET).scenario(COST_SCENARIO)
PROP_BPS = SCEN.total_bps  # proportional one-way cost the engines charge (21.1 bps central)


# --------------------------------------------------------------------------- min-fee accounting ---
def min_fee_residual(notional: np.ndarray) -> np.ndarray:
    """Per ticket: what the CNY floor adds on top of the proportional fee the engines charged
    (``CostScenario.effective_fee_bps`` minus ``fee_bps``, in CNY). Zero-size tickets cost 0."""
    n = np.abs(np.asarray(notional, dtype=float))
    n = n[n > 0.0]
    return np.maximum(0.0, SCEN.min_fee - SCEN.fee_bps / 1e4 * n)


def ticket_stats(notional: np.ndarray, mean_nav: float, years: float) -> dict[str, float]:
    n = np.abs(np.asarray(notional, dtype=float))
    n = n[n > 1.0]  # sub-CNY "tickets" are float noise, not orders
    resid = min_fee_residual(n)
    denom = max(mean_nav, 1e-9) * max(years, 1e-9)
    return {
        "n_tickets": len(n),
        "tickets_per_year": len(n) / max(years, 1e-9),
        "median_ticket_cny": float(np.median(n)) if len(n) else float("nan"),
        "share_below_floor": float(np.mean(SCEN.fee_bps / 1e4 * n < SCEN.min_fee))
        if len(n)
        else float("nan"),
        "min_fee_drag_bps_yr": float(resid.sum() / denom * 1e4),
        "prop_cost_drag_bps_yr": float(n.sum() * PROP_BPS / 1e4 / denom * 1e4),
    }


def drift_trades(weights: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Drift-aware trade sizes (fraction of NAV) on each rebalance row: ``|w_t - drift(w_{t-1})|``.

    Between rows the book drifts with close-to-close returns (cash earns 0) — what an account
    holding the panel actually trades, as opposed to VectorEngine's ``|Δw|`` (constant weights)."""
    w = weights.fillna(0.0).to_numpy(dtype=float)
    r = np.nan_to_num(
        close.reindex_like(weights).pct_change(fill_method=None).to_numpy(dtype=float)
    )
    out = np.zeros_like(w)
    held = np.zeros(w.shape[1])
    for i in range(len(w)):
        if i > 0:
            nav = 1.0 + float(held @ r[i])
            held = held * (1.0 + r[i]) / nav if nav > 0.0 else held
            if not (np.abs(w[i] - w[i - 1]) > 1e-12).any():
                continue
        out[i] = np.abs(w[i] - held)
        held = w[i].copy()
    return pd.DataFrame(out, index=weights.index, columns=weights.columns)


def vector_views(weights: pd.DataFrame, close: pd.DataFrame, *, capital: float) -> dict[str, Any]:
    """VectorEngine-view and drift-aware-view tickets for a weight panel at ``capital`` CNY."""
    ret = close.reindex_like(weights).pct_change(fill_method=None).fillna(0.0)
    dw = weights.diff().abs()
    dw.iloc[0] = weights.iloc[0].abs()
    gross = (weights.shift(1).fillna(0.0) * ret).sum(axis=1)
    net = gross - dw.sum(axis=1) * PROP_BPS / 1e4
    nav = capital * (1.0 + net).cumprod()
    nav_prev = nav.shift(1).fillna(capital)
    years = max(1e-9, (weights.index[-1] - weights.index[0]).days / 365.25)
    ve = (dw.mul(nav_prev, axis=0)).to_numpy().ravel()
    drift = drift_trades(weights, close).mul(nav_prev, axis=0).to_numpy().ravel()
    return {
        "vector": ticket_stats(ve, float(nav.mean()), years),
        "drift_aware": ticket_stats(drift, float(nav.mean()), years),
        "vector_cagr_prop_cost": float((nav.iloc[-1] / capital) ** (1.0 / years) - 1.0),
    }


# ------------------------------------------------------------------------------- Nautilus view ---
def _e2e_bars(
    ohlcv: dict[str, pd.DataFrame], codes: list[str], start: pd.Timestamp
) -> dict[str, pd.DataFrame]:
    """podI2's e2e bars: back-adjusted OHLC re-based to factor 1 at the window start (traded px)."""
    out: dict[str, pd.DataFrame] = {}
    for c in codes:
        df = ohlcv.get(c)
        if df is None:
            continue
        df = df.loc[df.index >= start]
        if df.empty:
            continue
        base = float(df["factor"].iloc[0]) or 1.0
        scale = df["factor"] / base
        out[c] = pd.DataFrame(
            {
                "ts": df.index,
                "open": (df["open"] * scale).to_numpy(),
                "high": (df["high"] * scale).to_numpy(),
                "low": (df["low"] * scale).to_numpy(),
                "close": (df["close"] * scale).to_numpy(),
                "volume": df["volume"].to_numpy(),
            }
        )
    return out


def nautilus_view(
    weights: pd.DataFrame, bars: dict[str, pd.DataFrame], *, capital: float
) -> dict[str, Any]:
    from quant.experiment.book_e2e import book_e2e_check

    t0 = time.perf_counter()
    cols = [c for c in weights.columns if c in bars and (weights[c].abs() > 0).any()]
    res = book_e2e_check(
        weights[cols],
        {c: bars[c] for c in cols},
        market=MARKET,
        fee_bps=PROP_BPS,
        starting_balance=capital,
        periods_per_year=PPY,
    )
    eq = res.book.equity
    fills = res.book.fills
    years = max(1e-9, (eq.index[-1] - eq.index[0]).days / 365.25)
    notional = (fills["qty"].abs() * fills["px"]).to_numpy() if len(fills) else np.zeros(0)
    stats = ticket_stats(notional, float(eq.mean()), years)
    # net equity: subtract the cumulative floor residual at each fill's bar
    resid = pd.Series(0.0, index=eq.index)
    if len(fills):
        r = np.maximum(0.0, SCEN.min_fee - SCEN.fee_bps / 1e4 * notional)
        ts = pd.DatetimeIndex(pd.to_datetime(fills["ts"]))
        eidx = pd.DatetimeIndex(eq.index)
        if (ts.tz is None) != (eidx.tz is None):
            ts = ts.tz_localize(None) if ts.tz is not None else ts.tz_localize("UTC")
        locs = np.clip(eidx.searchsorted(ts.to_numpy()), 0, len(eq) - 1)
        np.add.at(resid.to_numpy(), locs, r)
    net = eq - resid.cumsum()
    skipped = res.book.skipped
    return {
        "e2e_cagr_prop_cost": float(res.e2e_cagr),
        "vector_cagr": float(res.vector_cagr),
        "gap_bps": float(res.gap_bps),
        "e2e_cagr_net_min_fee": float((net.iloc[-1] / net.iloc[0]) ** (1.0 / years) - 1.0),
        "e2e_sharpe_net": float(compute_metrics(net, periods_per_year=PPY).sharpe),
        "fills": len(fills),
        **stats,
        "skipped_by_reason": {str(k): int(v) for k, v in skipped["reason"].value_counts().items()}
        if len(skipped)
        else {},
        "lot_truncated_notional": float(res.book.constraints.get("lot_truncated_notional", 0.0)),
        "seconds": round(time.perf_counter() - t0, 1),
        "_net_returns": net.pct_change(fill_method=None).dropna(),
    }


# ------------------------------------------------------------------------------- research gate ---
def research_gate(
    signal: Callable[[dict[str, pd.DataFrame]], pd.DataFrame],
    bundle: dict[str, pd.DataFrame],
    band: float,
    exp_id: str,
) -> dict[str, Any]:
    res = run_experiment(
        signal,
        bundle,
        family=FAMILY,
        stack="alpha",
        lookback=HOLD,
        holding=HOLD,
        n_trials=N_TRIALS,
        n_folds=N_FOLDS,
        periods_per_year=PPY,
        cost_scenario=COST_SCENARIO,
        market=MARKET,
        construct=[limit_aware_construct(MARKET), no_trade_band(band)],
        ledger_root=LEDGER,
        exp_id=exp_id,
        use_ledger_trials=False,  # n_trials already carries the family's 11 + this pod's 3
    )
    oos: pd.Series = res.detail["oos_returns"]
    return {
        "verdict": res.verdict,
        "oos_sharpe": float(res.sharpe),
        "oos_ann_return": float((1.0 + oos.mean()) ** PPY - 1.0),
        "turnover_ann": float(res.detail.get("turnover_ann", float("nan"))),
        "failed_gates": [g.name for g in res.gates if g.severity.value == "fail"],
    }


# ------------------------------------------------------------------------------------- verdict ---
def judge_book(arms: dict[str, dict[str, Any]]) -> dict[str, Any]:
    base = arms["B0"]["nautilus"]
    out: dict[str, Any] = {}
    adopted = None
    for name in ("B10", "B25", "B50"):
        n = arms[name]["nautilus"]
        cut = (
            1.0 - n["min_fee_drag_bps_yr"] / base["min_fee_drag_bps_yr"]
            if base["min_fee_drag_bps_yr"] > 0
            else float("nan")
        )
        d1 = bool(cut >= D1_MIN_DRAG_CUT)
        d2 = bool(n["e2e_cagr_net_min_fee"] >= base["e2e_cagr_net_min_fee"])
        d3 = bool(n["te_vs_B0"] <= D3_MAX_TE)
        out[name] = {
            "D1_drag_cut": {"pass": d1, "value": cut},
            "D2_net_cagr_vs_B0": {
                "pass": d2,
                "value": n["e2e_cagr_net_min_fee"] - base["e2e_cagr_net_min_fee"],
            },
            "D3_te_vs_B0": {"pass": d3, "value": n["te_vs_B0"]},
            "pass": d1 and d2 and d3,
        }
        if adopted is None and d1 and d2 and d3:
            adopted = name
    if adopted is not None:
        return {"verdict": "ADOPT", "adopted_band": adopted, "criteria": out, "death_cause": None}
    b25 = out["B25"]
    first = next(
        k for k in ("D1_drag_cut", "D2_net_cagr_vs_B0", "D3_te_vs_B0") if not b25[k]["pass"]
    )
    return {
        "verdict": "REJECT",
        "adopted_band": None,
        "criteria": out,
        "death_cause": f"B25 {first}",
    }


# ---------------------------------------------------------------------------------------- data ---
def _score_path() -> Path:
    env = os.environ.get("QS_ZOO_SCORE")
    return Path(env) if env else HERE.parents[1] / "data_cache" / SCORE_FILE


def _naive(idx: pd.Index) -> pd.DatetimeIndex:
    d = pd.DatetimeIndex(idx)
    return d.tz_localize(None) if d.tz is not None else d


def _load_fornax() -> dict[str, Any]:
    member = cn_pit_universe(UNIVERSE)
    member.index = _naive(member.index)
    ever = [str(c) for c in member.columns]
    print(f"universe {UNIVERSE}: {len(ever)} ever-member names", flush=True)
    adj: dict[str, pd.Series] = {}
    raw: dict[str, pd.Series] = {}
    lim: dict[str, pd.Series] = {}
    ohlcv: dict[str, pd.DataFrame] = {}
    need = {"date", "open", "high", "low", "close", "volume", "factor", "paused"}
    for code, df in cn_iter_price_frames(ever):
        if not need.issubset(df.columns):
            continue
        df = df[df["paused"] == 0.0].dropna(subset=["close", "factor"])
        if df.empty:
            continue
        ts = _naive(pd.to_datetime(df["date"]))
        c = pd.to_numeric(df["close"], errors="coerce").to_numpy()
        f = pd.to_numeric(df["factor"], errors="coerce").to_numpy()
        adj[code] = pd.Series(c * f, index=ts)
        raw[code] = pd.Series(c, index=ts)
        if {"high_limit", "low_limit"}.issubset(df.columns):
            hi = pd.to_numeric(df["high_limit"], errors="coerce").to_numpy()
            lo = pd.to_numeric(df["low_limit"], errors="coerce").to_numpy()
            lim[code] = pd.Series(
                np.isclose(c, hi, rtol=1e-4) | np.isclose(c, lo, rtol=1e-4), index=ts
            )
        ohlcv[code] = pd.DataFrame(
            {
                k: pd.to_numeric(df[k], errors="coerce").to_numpy()
                for k in ("open", "high", "low", "close", "volume", "factor")
            },
            index=pd.DatetimeIndex(ts).tz_localize("UTC"),
        )
    close_all = pd.DataFrame(adj).sort_index()
    members = (
        member.reindex(close_all.index, method="ffill")
        .reindex(columns=close_all.columns, fill_value=False)
        .fillna(False)
        .astype(bool)
    )
    score = pd.read_parquet(_score_path())
    score.index = _naive(score.index)
    return {
        "close_all": close_all,
        "raw_close": pd.DataFrame(raw).reindex_like(close_all),
        "at_limit": pd.DataFrame(lim).reindex_like(close_all).fillna(False).astype(bool),
        "members": members,
        "score": score,
        "ohlcv": ohlcv,
    }


def _synthetic() -> dict[str, Any]:
    """Random-walk A-share-like panel (no planted alpha). Positive control for the plumbing: the
    B0 books trade every held name back to target, so their tiny drift tickets must sit under the
    floor, and a band must cut that drag."""
    rng = np.random.default_rng(11)
    dates = pd.bdate_range("2019-01-02", "2022-12-30")
    n = 160
    codes = [f"{600000 + i}.XSHG" for i in range(n)]
    mkt = rng.normal(0.0002, 0.011, len(dates))
    rets = 0.9 * mkt[:, None] + rng.normal(0.0, 0.018, (len(dates), n))
    px0 = rng.uniform(3.0, 30.0, n)
    close_all = pd.DataFrame(px0 * np.exp(np.cumsum(rets, axis=0)), index=dates, columns=codes)
    score = pd.DataFrame(
        np.cumsum(rng.normal(0.0, 0.2, (len(dates), n)), axis=0), index=dates, columns=codes
    )
    ohlcv = {
        c: pd.DataFrame(
            {k: s.to_numpy() for k in ("open", "high", "low", "close")}
            | {"volume": 1e7, "factor": 1.0},
            index=pd.DatetimeIndex(s.index).tz_localize("UTC"),
        )
        for c, s in close_all.items()
    }
    return {
        "close_all": close_all,
        "raw_close": close_all.copy(),
        "at_limit": pd.DataFrame(False, index=dates, columns=codes),
        "members": pd.DataFrame(True, index=dates, columns=codes),
        "score": score,
        "ohlcv": ohlcv,
    }


def _bars_frame(close: pd.Series) -> pd.DataFrame:
    c = close.dropna()
    v = c.to_numpy()
    ts = pd.DatetimeIndex(c.index)
    ts = ts.tz_localize("UTC") if ts.tz is None else ts  # audit_bars wants tz-aware ts
    return pd.DataFrame(
        {"ts": ts, "open": v, "high": v, "low": v, "close": v, "volume": np.ones(len(c))}
    )


# ---------------------------------------------------------------------------------------- main ---
def _cheap_basket(raw_close: pd.DataFrame, live: pd.DataFrame, n: int) -> pd.DataFrame:
    """podI2 A1: per bar, the ``n`` live names with the lowest UNADJUSTED close."""
    rank = raw_close.where(live).rank(axis=1, method="first")
    return (rank <= n) & live


def _prepare(
    data: dict[str, Any],
) -> tuple[pd.DataFrame, dict[str, pd.DataFrame], pd.Timestamp]:
    """The PIT-member panel + bundle + OOS start shared by ``evaluate`` and ``supplement``."""
    close_all: pd.DataFrame = data["close_all"]
    members = data["members"].reindex_like(close_all).fillna(False).astype(bool)
    close = close_all.where(members).dropna(how="all", axis=1)
    score = data["score"].reindex(index=close.index, columns=close.columns).where(close.notna())
    start = score.notna().any(axis=1).idxmax()
    close, score = close.loc[start:], score.loc[start:]
    raw_close = data["raw_close"].reindex_like(close).where(close.notna())
    at_limit = data["at_limit"].reindex_like(close).fillna(False).astype(bool)
    bundle = {"close": close, "at_limit": at_limit, "score": score, "raw_close": raw_close}
    idx = pd.DatetimeIndex(close.index)
    return close, bundle, pd.Timestamp(idx[len(idx) // 2])


def _fills_anatomy(
    w_in: pd.DataFrame, w_out: pd.DataFrame, fills: pd.DataFrame, raw_close: pd.DataFrame
) -> dict[str, Any]:
    """Where the Nautilus fills come from: size in board lots, and whether the band had KEPT the
    name on that day (pre-band target non-zero, banded target = drifted weight != target)."""
    if not len(fills):
        return {"fills": 0}
    lots = (fills["qty"].abs() / LOT).round().to_numpy()
    ts = pd.DatetimeIndex(pd.to_datetime(fills["ts"]))
    day = (ts.tz_convert(None) if ts.tz is not None else ts).normalize()
    kept = (w_out - w_in).abs().gt(1e-12) & w_in.abs().gt(0.0)
    kept_np = kept.to_numpy()
    rows = kept.index.get_indexer(day)
    cols = kept.columns.get_indexer(fills["code"].astype(str))
    ok = (rows >= 0) & (cols >= 0)
    is_kept = np.zeros(len(fills), dtype=bool)
    is_kept[ok] = kept_np[rows[ok], cols[ok]]
    prow = raw_close.index.get_indexer(day)
    pcol = raw_close.columns.get_indexer(fills["code"].astype(str))
    pok = (prow >= 0) & (pcol >= 0)
    unit = np.full(len(fills), np.nan)
    unit[pok] = raw_close.to_numpy(dtype=float)[prow[pok], pcol[pok]]
    return {
        "fills": len(fills),
        "share_1_lot": float((lots <= 1).mean()),
        "share_le_2_lots": float((lots <= 2).mean()),
        "median_lots": float(np.median(lots)),
        "share_on_band_kept_names": float(is_kept.mean()),
        "median_lots_on_kept_names": float(np.median(lots[is_kept])) if is_kept.any() else None,
        "median_raw_px_cny": float(np.nanmedian(unit)) if np.isfinite(unit).any() else None,
    }


def supplement(data: dict[str, Any], label: str, *, capital: float) -> dict[str, Any]:
    """POST-HOC (added after the zz1000 run, before any re-decision; the verdict is unchanged):
    (1) per-fold OOS Sharpe + worst fold of every sleeve arm's research gate (central rerun —
    deterministic re-evaluation, written to a throwaway ledger so the promoted rows are not
    duplicated); (2) the same arms at 2x central cost (re-evaluations of counted configs, no new
    trials; rows land in the pod scratch ledger for the PM to promote, podP pattern);
    (3) the fill anatomy of the Nautilus run for sleeve/B25 and cheap500/B0+B25 — is the
    surviving drag one-lot residual orders on names the band kept?"""
    import tempfile

    close, bundle, oos_start = _prepare(data)

    def sleeve(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return sleeve_weights(
            b["score"], b["raw_close"], None,
            frac=FRAC, gross=GROSS, hold=HOLD, capital=capital, lot=LOT,
        )  # fmt: skip

    def cheap(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        live = b["close"].notna()
        return _hold(
            _equal_weight(_cheap_basket(b["raw_close"], live, N_CHEAP)), b["close"], monthly=True
        )

    scratch = Path(tempfile.mkdtemp(prefix="podS_rerun_"))
    gate: dict[str, Any] = {}
    for arm, band in BANDS.items():
        rec: dict[str, Any] = {}
        for tag, kw, root in (
            ("central", {"cost_scenario": COST_SCENARIO}, scratch),
            ("2x", {"cost_scenario": None, "fee_bps": 2 * PROP_BPS}, LEDGER),
        ):
            sfx = "" if tag == "central" else "_2x"
            print(f"[supplement] sleeve/{arm} research gate {tag}", flush=True)
            res = run_experiment(
                sleeve,
                bundle,
                family=FAMILY,
                stack="alpha",
                lookback=HOLD,
                holding=HOLD,
                n_trials=N_TRIALS,
                n_folds=N_FOLDS,
                periods_per_year=PPY,
                market=MARKET,
                construct=[limit_aware_construct(MARKET), no_trade_band(band)],
                ledger_root=root,
                exp_id=f"podS_sleeve_{arm}{sfx}_{label}",
                use_ledger_trials=False,
                **kw,
            )
            folds = res.detail["folds"]
            rec[tag] = {
                "verdict": res.verdict,
                "oos_sharpe": float(res.sharpe),
                "per_fold_sharpe": [float(s) for s in folds.sharpes],
                "fold_spans": [[str(a.date()), str(b.date())] for a, b in folds.spans],
                "worst_fold": {
                    "fold": int(folds.worst_idx),
                    "sharpe": float(folds.sharpes[folds.worst_idx]),
                },
                "failed_gates": [g.name for g in res.gates if g.severity.value == "fail"],
            }
        gate[arm] = rec

    anatomy: dict[str, Any] = {}
    for book, fn, arms in (("sleeve", sleeve, ("B25",)), ("cheap500", cheap, ("B0", "B25"))):
        from quant.experiment.book_e2e import book_e2e_check

        target = fn(bundle)
        lac = limit_aware_construct(MARKET)(target, bundle)
        active = [c for c in target.columns if (target.loc[oos_start:, c].abs() > 0).any()]
        bars = _e2e_bars(data["ohlcv"], active, pd.Timestamp(oos_start).tz_localize("UTC"))
        for arm in arms:
            w_out = compose_constructs(limit_aware_construct(MARKET), no_trade_band(BANDS[arm]))(
                target, bundle
            ).loc[oos_start:]
            cols = [c for c in w_out.columns if c in bars and (w_out[c].abs() > 0).any()]
            print(f"[supplement] {book}/{arm} nautilus fill anatomy", flush=True)
            res_e2e = book_e2e_check(
                w_out[cols],
                {c: bars[c] for c in cols},
                market=MARKET,
                fee_bps=PROP_BPS,
                starting_balance=capital,
                periods_per_year=PPY,
            )
            anatomy[f"{book}/{arm}"] = _fills_anatomy(
                lac.loc[oos_start:, cols], w_out[cols], res_e2e.book.fills, bundle["raw_close"]
            )
            print(f"  {anatomy[f'{book}/{arm}']}", flush=True)

    sample = [c for c in close.columns if close[c].notna().sum() > 30][:5]
    audits = {c: audit_bars(_bars_frame(close[c])).to_dict() for c in sample}
    return {"research_gate": gate, "fill_anatomy": anatomy, "audit_bars_sample": audits}


def evaluate(data: dict[str, Any], label: str, *, n_cheap: int, capital: float) -> dict[str, Any]:
    close_all: pd.DataFrame = data["close_all"]
    members = data["members"].reindex_like(close_all).fillna(False).astype(bool)
    close = close_all.where(members).dropna(how="all", axis=1)
    score = data["score"].reindex(index=close.index, columns=close.columns).where(close.notna())
    start = score.notna().any(axis=1).idxmax()
    close, score = close.loc[start:], score.loc[start:]
    raw_close = data["raw_close"].reindex_like(close).where(close.notna())
    at_limit = data["at_limit"].reindex_like(close).fillna(False).astype(bool)
    bundle = {"close": close, "at_limit": at_limit, "score": score, "raw_close": raw_close}
    idx = pd.DatetimeIndex(close.index)
    oos_start = idx[len(idx) // 2]
    print(f"panel {close.shape} {idx[0].date()}->{idx[-1].date()} OOS from {oos_start.date()}")

    def sleeve(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return sleeve_weights(
            b["score"], b["raw_close"], None,
            frac=FRAC, gross=GROSS, hold=HOLD, capital=capital, lot=LOT,
        )  # fmt: skip

    def cheap(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        live = b["close"].notna()
        return _hold(
            _equal_weight(_cheap_basket(b["raw_close"], live, n_cheap)), b["close"], monthly=True
        )

    books: dict[str, Callable[[dict[str, pd.DataFrame]], pd.DataFrame]] = {
        "sleeve": sleeve,
        "cheap500": cheap,
    }
    sample = [c for c in close.columns if close[c].notna().sum() > 30][:40]
    audits = {c: audit_bars(_bars_frame(close[c])).to_dict() for c in sample[:5]}
    _, uni_checks = audit_universe({f"cn.stock.{c}": _bars_frame(close[c]) for c in sample})

    out: dict[str, Any] = {}
    for book, fn in books.items():
        target = fn(bundle)
        active = [c for c in target.columns if (target.loc[oos_start:, c].abs() > 0).any()]
        bars = _e2e_bars(data["ohlcv"], active, pd.Timestamp(oos_start).tz_localize("UTC"))
        arms: dict[str, dict[str, Any]] = {}
        for arm, band in BANDS.items():
            hook = compose_constructs(limit_aware_construct(MARKET), no_trade_band(band))
            w = hook(target, bundle).loc[oos_start:]
            print(f"[{book}/{arm}] vector views", flush=True)
            rec: dict[str, Any] = {
                "band": band,
                **vector_views(w, close.loc[oos_start:], capital=capital),
            }
            print(f"[{book}/{arm}] nautilus ({len(bars)} instruments)", flush=True)
            rec["nautilus"] = nautilus_view(w, bars, capital=capital)
            if book == HEADLINE_BOOK:
                print(f"[{book}/{arm}] research gate", flush=True)
                rec["research_gate"] = research_gate(fn, bundle, band, f"podS_{book}_{arm}_{label}")
            n = rec["nautilus"]
            print(
                f"  {book}/{arm}: fills={n['fills']} median={n['median_ticket_cny']:.0f} "
                f"below={n['share_below_floor']:.3f} drag={n['min_fee_drag_bps_yr']:.1f}bps/yr "
                f"netCAGR={n['e2e_cagr_net_min_fee']:+.4%} ({n['seconds']}s)",
                flush=True,
            )
            arms[arm] = rec
        base_r = arms["B0"]["nautilus"]["_net_returns"]
        for rec in arms.values():
            r = rec["nautilus"].pop("_net_returns")
            d = (r - base_r.reindex(r.index)).dropna()
            rec["nautilus"]["te_vs_B0"] = float(d.std() * np.sqrt(PPY)) if len(d) > 2 else 0.0
        out[book] = {"n_instruments_e2e": len(bars), "arms": arms, "judgement": judge_book(arms)}
    out["_diagnostics"] = {
        "panel_shape": list(close.shape),
        "span": [str(idx[0].date()), str(idx[-1].date())],
        "oos_window": [str(oos_start.date()), str(idx[-1].date())],
        "audit_bars_sample": audits,
        "universe_checks": [
            {"name": c.name, "severity": c.severity.value, "message": c.message} for c in uni_checks
        ],
    }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="offline random-walk smoke")
    ap.add_argument(
        "--supplement",
        action="store_true",
        help="post-hoc: per-fold/worst-fold + 2x-cost research gate and Nautilus fill anatomy",
    )
    args = ap.parse_args()
    if args.supplement:
        data = _synthetic() if args.synthetic else _load_fornax()
        label = "synthetic" if args.synthetic else "zz1000"
        cap = 7_200.0 * 60 if args.synthetic else CAPITAL_CNY
        sup = supplement(data, label, capital=cap)
        out = HERE / f"supplement_{label}.json"
        out.write_text(json.dumps(sup, indent=2, default=str))
        print(f"wrote {out}")
        return
    if args.synthetic:
        data, label, n_cheap = _synthetic(), "synthetic", 60
        capital = 7_200.0 * n_cheap  # keep podI2's per-name ticket on the small synthetic book
    else:
        data, label, n_cheap, capital = _load_fornax(), "zz1000", N_CHEAP, CAPITAL_CNY
    res = evaluate(data, label, n_cheap=n_cheap, capital=capital)
    head = res[HEADLINE_BOOK]["judgement"]
    result: dict[str, Any] = {
        "pod": "podS_mincomm_band",
        "ticket": "qs-2ytu.9",
        "family": FAMILY,
        "market": MARKET,
        "label": label,
        "verdict": head["verdict"],
        "adopted_band": head["adopted_band"],
        "death_cause": head["death_cause"],
        "n_trials": N_TRIALS,
        "n_trials_inherited": N_TRIALS_INHERITED,
        "n_trials_new": N_TRIALS_NEW,
        "trial_accounting": (
            f"family {FAMILY}: inherited k={N_TRIALS_INHERITED} (podP) + {N_TRIALS_NEW} band widths "
            f"(B10/B25/B50) = {N_TRIALS}, use_ledger_trials=False; B0 is the family's existing "
            "long_only sleeve (re-evaluation); cheap500 is execution-side only (no ledger rows)"
        ),
        "capital_cny": capital,
        "cost": {
            "scenario": COST_SCENARIO,
            "proportional_one_way_bps": PROP_BPS,
            "fee_bps": SCEN.fee_bps,
            "min_fee_cny": SCEN.min_fee,
            "floor_binds_below_cny": SCEN.min_fee / (SCEN.fee_bps / 1e4),
        },
        "step1_engine_min_fee_parity": (
            "identical: neither VectorEngine nor BookNautilusEngine charges the per-order min_fee; "
            "VectorEngine is capital-agnostic (only a caller-supplied resolve_fee_bps(notional=) "
            "scalar floors it), BookNautilusEngine charges commission_bps per fill only — "
            "probe tests/probes/test_qs_qhxw.py, bug qs-qhxw"
        ),
        "books": {k: v for k, v in res.items() if not k.startswith("_")},
        "diagnostics": res["_diagnostics"],
    }
    out = HERE / ("results_synthetic.json" if args.synthetic else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps({k: result[k] for k in ("verdict", "adopted_band", "death_cause")}, indent=2))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
