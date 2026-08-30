"""Pod O — re-adjudicating ``overnight_anom_ts_etf``, the ledger's ONLY c0-promoted PASS.

Mechanism: US broad-market ETFs earn essentially their whole risk premium **overnight**
(close→open) while the intraday session is flat-to-negative (Kelly-Clark 2011,
Lou-Polk-Skouras 2019). The promoted book holds SPY/QQQ/IWM/DIA overnight, flat all day,
gated on trailing 40d overnight momentum. Gross of cost it works. The whole question is
whether any **execution shape** keeps it alive once both legs are charged the same cost.

Two halves, both mandatory:

**(A) Honest re-adjudication.** ``research/ledger/overnight_anom_ts_etf_w40_c0.parquet`` is
the family's single PASS (Sharpe +1.17) and its exp_id ends in ``_c0``: it was gated at
**zero cost**, and it was the max of a 12-config (4 windows x 3 cost levels) sweep in which
every 5bps and 10bps variant printed Sharpe -1.2 to -3.6. Arm ``recheck_full_cost`` re-runs
that exact configuration with the live leg's real cost, on the honest cumulative trial
budget (prior family charge 144 + this pod's 30 = 174).

**(B) Execution rescue.** The gross edge is not in doubt; two round trips a day is what
kills it. So we test the shapes that trade less or trade better:
  * ``liquid_core``  — a names x net-Sharpe frontier (K = 2..16 most liquid ETFs): does
    dropping the wide-spread tail help, or is the tail carrying the edge?
  * ``conditional_hold`` — (i) **carry**: when tonight's hold follows last night's, do
    nothing at the open — stay long through the day. Turnover collapses from per-day to
    per-episode. (ii) **quantile gate**: only the strongest momentum nights.
  * ``overnight_minus_intraday`` — long overnight / short the day session, same ETF. Nets
    beta; costs four sides a day.
  * ``breakeven_scan`` — not a strategy: the cost-sensitivity curve, 0 → 20 bps a side,
    and the **breakeven one-way cost** for every shape. The one number worth having.

Cost discipline. The pod charges ONE number to both legs: ``HEADLINE_ONE_WAY_BPS`` = the
``us.stock`` *aggressive* profile (0.6 bp = 0 fee + 0.5 spread + 0.1 impact — SPY-class,
propshop clips) **plus** the 0.5 bp ``PaperBroker.slippage_bps`` the live replay applies,
i.e. exactly what ``papertrack`` charges the live leg today (1.1 bp). Cost is baked into
the synthetic price series per name (``quant.alpha.overnight_execution.shape_book``) and
``fee_bps=0.0`` is passed to the harness, so there is no second, different fee anywhere.

Data. Overnight returns are lethal to get wrong: an **unadjusted open** against an
**adjusted close** manufactures the adjustment factor itself as fake overnight P&L (a 4:1
split prints +300 %/day). Every loader here goes through
:func:`~quant.alpha.overnight_execution.adjustment_audit`, which aborts the run on a
mixed-basis panel. Three sources, in preference order:

* ``--source raw`` (fornax) — ``~/workspace/zc/data_lake/raw/eodhd/eod/US/*.parquet`` via
  ``quant.data.raw.raw_bars(basis="adjusted")``, which rescales open/high/low by that
  row's ``adjusted_close/close`` factor. Authoritative, back to 1993.
* ``--source git-baseline`` (local, offline, default) — the retired git-committed
  ``market_data/`` baseline (fully-adjusted OHLC, 2004-01-02 → 2026-06-26) read straight
  out of git at the commit before its retirement. This is **the exact panel the +1.17
  verdict was computed on**, which is what makes the re-adjudication apples-to-apples.
* ``--synthetic`` — offline pipeline smoke, every branch exercised.

Run (fornax, authoritative)::

    scripts/fornax 'QUANT_RAW_ROOT=~/workspace/zc/data_lake PYTHONPATH=src \
        python research/pods/podO_overnight_recheck/eval.py --source raw'

Run (local, re-adjudicate the promoted panel — no network)::

    uv run python research/pods/podO_overnight_recheck/eval.py --source git-baseline

Local synthetic smoke::

    uv run python research/pods/podO_overnight_recheck/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from io import StringIO
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from overnight_execution import (
    SHAPES,
    ExecutionShape,
    adjustment_audit,
    annualized_turnover,
    breakeven_one_way_bps,
    hold_state,
    session_returns,
    shape_book,
)

from quant.backtest.metrics import compute_metrics
from quant.core.clock import daily_periods_per_year
from quant.core.cost_model import cost_bps
from quant.data.quality import audit_bars
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger"  # pod-local — never pollutes research/ledger/
FAMILY = "overnight_anom_ts_etf"  # weak-lead re-adjudication: SAME family, trials accumulate
MARKET = "us.stock"

# Raw location is the data layer's business, not this script's: ``quant.data.raw.raw_root``
# already resolves QUANT_RAW_ROOT with the same fornax default, so we pass no root at all and
# keep the layer boundary (and its raw-marker lint) intact.
# the commit that retired the git-committed bars baseline; ``^`` is the last commit holding it
BASELINE_COMMIT = "7043cc5f^"
BASELINE_PATH = "market_data/us/stock/{code}/1d/bars.csv"

# --- universe -------------------------------------------------------------------------------
# the promoted book's four names, then the sector/asset ETFs, ordered so the liquidity
# frontier has something to walk. Actual ordering is re-derived from median dollar volume.
PROMOTED_UNIVERSE = ("SPY", "QQQ", "IWM", "DIA")
ETF_UNIVERSE = (
    "SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLE", "XLV",
    "XLI", "XLY", "XLP", "XLU", "XLB", "TLT", "GLD", "DBC",
)  # fmt: skip

# --- pre-registered configuration ------------------------------------------------------------
HEADLINE_WINDOW = 40  # the promoted overnight-momentum window
WINDOW_GRID = (20, 40, 60)  # stability neighbourhood (arm 1)
K_GRID = (2, 3, 4, 6, 8, 12, 16)  # liquidity frontier (arm 2); headline K = 4 = promoted
HEADLINE_K = 4
# (shape, quantile, momentum source). "total" is the FALSIFICATION CONTROL: the same carry
# execution gated on plain close-to-close momentum instead of overnight momentum. If it scores
# the same, the overnight session contributes nothing and the book is a trend-follower.
COND_GRID: tuple[tuple[str, float, str], ...] = (
    ("plain", 0.0, "overnight"),
    ("plain", 0.5, "overnight"),
    ("carry", 0.0, "overnight"),  # pre-registered headline for arm 3
    ("carry", 0.5, "overnight"),
    ("carry", 0.0, "total"),  # control
)
GROSS = 0.95  # the promoted book's gross exposure (BookSpec.overnight_etf_book)

# Cost: ONE number for both legs. aggressive us.stock profile + PaperBroker slippage — what
# ``papertrack.run_track`` actually debits the live leg today (see README root-cause section).
PAPER_SLIPPAGE_BPS = 0.5  # BookSpec.overnight_etf_book.slippage_bps
COST_SCENARIO = "aggressive"
BREAKEVEN_GRID = tuple(float(x) for x in np.round(np.arange(0.0, 20.01, 0.25), 4))

# Honest cumulative trial accounting. The main ledger's max ``n_trials_effective`` for this
# family is 144 (12 configs x escalating cumulative charge). A re-adjudication does NOT reset
# it. This pod adds 32 harness configs (see ``POD_TRIALS`` breakdown below), all charged.
PRIOR_FAMILY_TRIALS = 144
POD_TRIALS = (
    len(WINDOW_GRID) * 2  # arm 1: 3 windows x {1x, 2x} cost
    + len(K_GRID) * 2  # arm 2: 7 K values x {1x, 2x} cost
    + len(COND_GRID) * 2  # arm 3: 5 (shape, quantile, mom-source) x {1x, 2x} cost
    + 1 * 2  # arm 4: 1 config x {1x, 2x} cost
)  # = 32
N_TRIALS = PRIOR_FAMILY_TRIALS + POD_TRIALS


def headline_one_way_bps() -> float:
    """The single cost both legs are charged: measured aggressive profile + paper slippage."""
    return cost_bps(MARKET, COST_SCENARIO) + PAPER_SLIPPAGE_BPS


# ============================================================================== data loaders ==
def _git_baseline_frame(code: str) -> pd.DataFrame | None:
    """One symbol's OHLCV out of the retired git-committed baseline (offline, deterministic)."""
    try:
        blob = subprocess.run(
            ["git", "show", f"{BASELINE_COMMIT}:{BASELINE_PATH.format(code=code)}"],
            check=True,
            capture_output=True,
            text=True,
            cwd=str(HERE.parents[2]),
        ).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    df = pd.read_csv(StringIO(blob), parse_dates=["ts"])
    return df if not df.empty else None


def _raw_frame(code: str) -> pd.DataFrame | None:
    """One symbol's basis-consistent adjusted OHLCV from the fornax raw store."""
    from quant.data.raw import raw_bars

    bars = raw_bars("US", code, basis="adjusted")
    return bars if not bars.empty else None


def panels_for(
    frames: dict[str, pd.DataFrame], codes: list[str] | tuple[str, ...]
) -> dict[str, pd.DataFrame]:
    """{open, close, volume} panels for ``codes``, on **that subset's own** trading days.

    Intersecting all 16 ETFs would truncate the promoted 4-ETF book's history to DBC's
    2006 inception — the re-adjudication has to run on the same 2004→2026 span the +1.17
    verdict used, so every subset gets its own alignment.
    """
    fields = ("open", "close", "volume")
    keep = [c for c in codes if c in frames]
    out = {
        field: pd.DataFrame(
            {code: frames[code].set_index("ts")[field].astype(float) for code in keep}
        ).sort_index()
        for field in fields
    }
    common = out["open"].dropna(how="any").index
    for field in fields:
        common = common.intersection(out[field].dropna(how="any").index)
    return {field: panel.loc[common] for field, panel in out.items()}


def load_frames(source: str) -> tuple[dict[str, pd.DataFrame], str]:
    """Per-symbol OHLCV frames for the ETF universe + the label of the source used."""
    loaders = {"raw": _raw_frame, "git-baseline": _git_baseline_frame}
    order = [source] if source != "auto" else ["raw", "git-baseline"]
    for name in order:
        loader = loaders[name]
        frames: dict[str, pd.DataFrame] = {}
        for code in ETF_UNIVERSE:
            try:
                got = loader(code)
            except Exception as exc:
                print(f"[data] {name} unavailable ({exc.__class__.__name__}: {exc})")
                frames = {}
                break
            if got is not None:
                frames[code] = got
        if len(frames) >= 4:
            print(f"[data] source={name}: {len(frames)}/{len(ETF_UNIVERSE)} ETFs")
            return frames, name
    raise RuntimeError(
        "no offline ETF panel available (tried "
        f"{order}) — run on fornax with QUANT_RAW_ROOT set, or use --synthetic"
    )


def synthetic_frames(seed: int = 7) -> dict[str, pd.DataFrame]:
    """Correlated ETF opens/closes with a REAL overnight premium and a flat intraday session.

    Built so every branch has something to bite: a common factor, per-name idio vol, a
    liquidity spread across names (so the ``liquid_core`` frontier is not degenerate), and
    an overnight drift of ~3 bp/day — the magnitude actually measured on SPY/QQQ/IWM/DIA.
    """
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2006-01-03", periods=4000, freq="B", tz="UTC")
    codes = list(ETF_UNIVERSE)
    mkt_on = rng.normal(0.00030, 0.0055, len(dates))  # overnight carries the premium
    mkt_id = rng.normal(0.00002, 0.0080, len(dates))  # intraday ~ flat, more volatile
    opens: dict[str, pd.Series] = {}
    closes: dict[str, pd.Series] = {}
    volumes: dict[str, pd.Series] = {}
    for i, code in enumerate(codes):
        beta = 0.7 + 0.5 * (i % 4) / 3.0
        on = beta * mkt_on + rng.normal(0.0, 0.0030, len(dates))
        # persistence: yesterday's overnight nudges today's (Lou-Polk-Skouras)
        on[1:] += 0.05 * on[:-1]
        intra = beta * mkt_id + rng.normal(0.0, 0.0045, len(dates))
        close = np.empty(len(dates))
        open_ = np.empty(len(dates))
        px = 50.0 + 5.0 * i
        for t in range(len(dates)):
            open_[t] = px * (1.0 + on[t])
            px = open_[t] * (1.0 + intra[t])
            close[t] = px
        opens[code] = pd.Series(open_, index=dates)
        closes[code] = pd.Series(close, index=dates)
        volumes[code] = pd.Series(1e9 / (i + 1), index=dates)  # deterministic liquidity ladder
    return {
        code: pd.DataFrame(
            {
                "ts": dates,
                "open": opens[code].to_numpy(),
                "close": closes[code].to_numpy(),
                "volume": volumes[code].to_numpy(),
            }
        )
        for code in codes
    }


# ==================================================================================== helpers ==
def _sharpe(rets: pd.Series, ppy: int) -> float:
    r = rets.dropna()
    if len(r) < 3 or not np.isfinite(r.std()) or r.std() == 0:
        return float("nan")
    return float(compute_metrics((1.0 + r).cumprod(), periods_per_year=ppy).sharpe)


def _ann_return(rets: pd.Series, ppy: int) -> float:
    r = rets.dropna()
    return float((1.0 + r.mean()) ** ppy - 1.0) if len(r) else float("nan")


def _max_dd(rets: pd.Series) -> float:
    eq = (1.0 + rets.dropna()).cumprod()
    return float((eq / eq.cummax() - 1.0).min()) if len(eq) else float("nan")


def _per_fold_sharpe(oos: pd.Series, index: pd.Index, n_folds: int, embargo: int, ppy: int):
    out: list[float] = []
    for _train, test in purged_embargo_split(
        pd.DatetimeIndex(index), n_folds=n_folds, embargo=embargo
    ):
        out.append(_sharpe(oos.reindex(test), ppy))
    return out


def _regime_sharpe(oos: pd.Series, ppy: int) -> dict[str, float | None]:
    spans = {
        "pre_gfc_2004_2007": ("2004-01-01", "2007-12-31"),
        "gfc_2008_2009": ("2008-01-01", "2009-12-31"),
        "qe_2010_2019": ("2010-01-01", "2019-12-31"),
        "covid_2020_2021": ("2020-01-01", "2021-12-31"),
        "hikes_2022": ("2022-01-01", "2022-12-31"),
        "post_2023": ("2023-01-01", "2026-12-31"),
    }
    out: dict[str, float | None] = {}
    for name, (a, b) in spans.items():
        seg = oos.loc[
            (oos.index >= pd.Timestamp(a, tz="UTC")) & (oos.index <= pd.Timestamp(b, tz="UTC"))
        ].dropna()
        out[name] = _sharpe(seg, ppy) if len(seg) > 40 else None
    return out


def _liquidity_rank(volume: pd.DataFrame, close: pd.DataFrame) -> list[str]:
    """ETF codes ordered by median dollar volume, most liquid first (the spread proxy)."""
    dollar = (close * volume).median()
    return [str(c) for c in dollar.sort_values(ascending=False).index]


def _make_signal(window: int, quantile: float, shape: ExecutionShape, scale: float):
    """Signal fn recomputed INSIDE the harness fold from raw overnight returns (causal).

    Reading a precomputed state panel would make the truncation-invariance gate vacuous;
    recomputing the rolling gate from ``bundle['overnight']`` keeps it meaningful.
    """

    def signal_fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        on = bundle["overnight"]
        s = hold_state(on, window=window, quantile=quantile)
        active = (
            pd.DataFrame(
                np.maximum(s.to_numpy(), s.shift(1).fillna(0.0).to_numpy()),
                index=s.index,
                columns=s.columns,
            )
            if shape.short_intraday
            else s
        )
        close = bundle["close"]
        return (active * scale).reindex(index=close.index, columns=close.columns).fillna(0.0)

    return signal_fn


def _run_gate(
    book,
    overnight: pd.DataFrame,
    *,
    window: int,
    quantile: float,
    shape: ExecutionShape,
    scale: float,
    exp_id: str,
):
    """One ``run_experiment`` call on a costed shaped book (cost baked → ``fee_bps=0.0``)."""
    bundle = {"close": book.synth_close, "overnight": overnight.fillna(0.0)}
    return run_experiment(
        _make_signal(window, quantile, shape, scale),
        bundle,
        family=FAMILY,
        stack="alpha",
        lookback=window,
        holding=1,
        n_trials=N_TRIALS,
        n_folds=5,
        fee_bps=0.0,  # cost is baked per-name into synth_close — one number, both legs
        market=MARKET,
        ledger_root=LEDGER,
        exp_id=exp_id,
        use_ledger_trials=False,  # N_TRIALS already IS the cumulative charge; don't double-count
    )


# ======================================================================================= arms ==
def _evaluate_arm(
    name: str,
    *,
    overnight: pd.DataFrame,
    intraday: pd.DataFrame,
    codes: list[str],
    window: int,
    quantile: float,
    shape: ExecutionShape,
    one_way_bps: float,
    ppy: int,
    benchmark: pd.Series,
    label: str,
    mom_panel: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """One (shape, window, quantile, universe) config, gated and costed.

    ``mom_panel`` is the panel the hold gate is computed from — overnight returns by
    default. Passing close-to-close returns instead is the **falsification control**: if a
    shape scores the same on plain time-series momentum, the *overnight* session is doing
    no work and the book is a trend-follower wearing an anomaly's name.
    """
    on = overnight[codes]
    intra = intraday[codes]
    mom = (mom_panel[codes] if mom_panel is not None else on).fillna(0.0)
    scale = GROSS / len(codes)
    state = hold_state(mom, window=window, quantile=quantile)
    book = shape_book(on, intra, state, shape, one_way_bps=one_way_bps)
    book2x = shape_book(on, intra, state, shape, one_way_bps=2.0 * one_way_bps)

    res = _run_gate(
        book,
        mom,
        window=window,
        quantile=quantile,
        shape=shape,
        scale=scale,
        exp_id=f"podO_{name}_{label}",
    )
    res2x = _run_gate(
        book2x,
        mom,
        window=window,
        quantile=quantile,
        shape=shape,
        scale=scale,
        exp_id=f"podO_{name}_2x_{label}",
    )
    oos = res.detail["oos_returns"]
    embargo = max(window, 1)
    folds = _per_fold_sharpe(oos, book.synth_close.index, 5, embargo, ppy)
    finite = [f for f in folds if np.isfinite(f)]

    # 70/30 holdout, untouched by any sweep
    idx = oos.dropna().index
    cut = idx[int(len(idx) * 0.7)] if len(idx) > 20 else None
    holdout = _sharpe(oos.loc[oos.index > cut], ppy) if cut is not None else float("nan")

    # beta netting: is this arm more than a timed version of buy-and-hold?
    common = oos.index.intersection(benchmark.index)
    corr = beta = alpha_ann = excess_sharpe = float("nan")
    if len(common) > 30:
        book_r = oos.reindex(common).dropna()
        bench_r = benchmark.reindex(book_r.index).fillna(0.0)
        corr = float(book_r.corr(bench_r))
        var = float(bench_r.var())
        beta = float(book_r.cov(bench_r) / var) if var > 0 else float("nan")
        if np.isfinite(beta):
            alpha_ann = _ann_return(book_r - beta * bench_r, ppy)
        # deployable beta-netted alpha: book minus the same gross of plain buy-and-hold
        excess_sharpe = _sharpe(book_r - GROSS * bench_r, ppy)
    # full-sample (non-OOS) book stream — for turnover / breakeven / mean-drift reporting
    full_net = (book.unit_net[codes] * scale).sum(axis=1)
    full_gross = (book.gross_unit_net[codes] * scale).sum(axis=1)
    return {
        "name": name,
        "shape": shape.name,
        "window": window,
        "quantile": quantile,
        "n_names": len(codes),
        "codes": codes,
        "one_way_bps": one_way_bps,
        "sharpe_5f_oos": float(res.sharpe),
        "worst_fold": float(min(finite)) if finite else float("nan"),
        "per_fold_oos_sharpe": folds,
        "sharpe_2x_cost": float(res2x.sharpe),
        "corr_vs_benchmark": corr,
        "beta_vs_benchmark": beta,
        "alpha_ann_vs_benchmark": alpha_ann,
        "excess_over_benchmark_sharpe": excess_sharpe,
        "max_dd": float(res.detail.get("max_dd", float("nan"))),
        "turnover_sides_per_year": annualized_turnover(book.sides[codes], periods_per_year=ppy),
        "n_obs": int(oos.dropna().shape[0]),
        "holdout_70_30_sharpe": holdout,
        "mean_drift_ann": _ann_return(full_net, ppy),
        "gross_ann_return": _ann_return(full_gross, ppy),
        "breakeven_one_way_bps": breakeven_one_way_bps(
            book.gross_unit_net[codes], book.sides[codes]
        ),
        "regime_sharpe": _regime_sharpe(oos, ppy),
        "verdict": res.verdict,
        "gates": [{"name": g.name, "severity": g.severity.value} for g in res.gates],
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
    }


def _breakeven_scan(
    overnight: pd.DataFrame,
    intraday: pd.DataFrame,
    codes: list[str],
    *,
    window: int,
    ppy: int,
) -> dict[str, Any]:
    """Cost sensitivity 0 → 20 bps a side for every shape. NOT a strategy arm: no new trials.

    The configs scanned here are already charged in ``N_TRIALS`` (arms 1/3/4); the cost axis
    is a reported sensitivity of a fixed config, not a tuned parameter.
    """
    state = hold_state(overnight[codes], window=window, quantile=0.0)
    scale = GROSS / len(codes)
    curves: dict[str, list[dict[str, float]]] = {}
    summary: dict[str, dict[str, float]] = {}
    for shape_name, shape in SHAPES.items():
        rows: list[dict[str, float]] = []
        for c in BREAKEVEN_GRID:
            bk = shape_book(overnight[codes], intraday[codes], state, shape, one_way_bps=c)
            net = (bk.unit_net[codes] * scale).sum(axis=1)
            rows.append(
                {
                    "one_way_bps": c,
                    "sharpe": _sharpe(net, ppy),
                    "ann_return": _ann_return(net, ppy),
                }
            )
        curves[shape_name] = rows
        zero_bk = shape_book(overnight[codes], intraday[codes], state, shape, one_way_bps=0.0)
        # fold-robust breakeven band: the same statistic on each purged/embargo OOS fold, so
        # the headline number comes with a range instead of a single point estimate.
        fold_be: list[float] = []
        for _train, test in purged_embargo_split(
            pd.DatetimeIndex(zero_bk.synth_close.index), n_folds=5, embargo=window
        ):
            if len(test) < 40:
                continue
            be = breakeven_one_way_bps(
                zero_bk.gross_unit_net.loc[test, codes], zero_bk.sides.loc[test, codes]
            )
            if np.isfinite(be):
                fold_be.append(float(be))
        summary[shape_name] = {
            "breakeven_one_way_bps": breakeven_one_way_bps(
                zero_bk.gross_unit_net[codes], zero_bk.sides[codes]
            ),
            "breakeven_per_fold": fold_be,
            "breakeven_fold_min": float(min(fold_be)) if fold_be else float("nan"),
            "breakeven_fold_median": float(np.median(fold_be)) if fold_be else float("nan"),
            "breakeven_fold_max": float(max(fold_be)) if fold_be else float("nan"),
            "turnover_sides_per_year": annualized_turnover(
                zero_bk.sides[codes], periods_per_year=ppy
            ),
            "gross_sharpe": rows[0]["sharpe"],
            "gross_ann_return": rows[0]["ann_return"],
            "sharpe_at_1_bps": next(r["sharpe"] for r in rows if r["one_way_bps"] == 1.0),
            "sharpe_at_headline": _interp(rows, headline_one_way_bps(), "sharpe"),
            "sharpe_at_central": _interp(rows, cost_bps(MARKET, "central"), "sharpe"),
            "sharpe_at_conservative": _interp(rows, cost_bps(MARKET, "conservative"), "sharpe"),
            "cost_where_sharpe_crosses_1": _crossing(rows, "sharpe", 1.0),
            "cost_where_sharpe_crosses_0": _crossing(rows, "sharpe", 0.0),
        }
    return {"curves": curves, "summary": summary}


def _interp(rows: list[dict[str, float]], x: float, key: str) -> float:
    xs = [r["one_way_bps"] for r in rows]
    ys = [r[key] for r in rows]
    return float(np.interp(x, xs, ys))


def _crossing(rows: list[dict[str, float]], key: str, level: float) -> float:
    """First one-way cost at which ``key`` falls below ``level`` (linear interp); nan if never."""
    for a, b in pairwise(rows):
        ya, yb = a[key], b[key]
        if not (np.isfinite(ya) and np.isfinite(yb)):
            continue
        if ya >= level > yb:
            frac = (ya - level) / (ya - yb)
            return float(a["one_way_bps"] + frac * (b["one_way_bps"] - a["one_way_bps"]))
    return float("nan")


def _cost_basis_diagnostics(ppy: int, headline_turnover: float) -> dict[str, Any]:
    """Where the vector twin and the live leg disagreed — the technical core of this pod."""
    agg = cost_bps(MARKET, COST_SCENARIO)
    live = agg + PAPER_SLIPPAGE_BPS
    # observed papertrack drift, research/paper_track/overnight_etf/reconcile.txt (as_of 07-13)
    observed_drift = -0.0210
    predicted = -(PAPER_SLIPPAGE_BPS / 1e4) * headline_turnover
    return {
        "promoted_exp_id": "overnight_anom_ts_etf_w40_c0",
        "promoted_gate_cost_bps": 0.0,
        "promoted_gate_sharpe": 1.167121,
        "note_promoted": (
            "the family's ONLY PASS; exp_id suffix c0 = the gate was run at ZERO cost. Every "
            "5bps/10bps sibling in the same 12-config sweep printed Sharpe -1.17..-3.60."
        ),
        "vector_twin_cost_bps": agg,
        "vector_twin_source": "papertrack._expected_returns -> cost_bps('us.stock','aggressive')",
        "live_leg_cost_bps": live,
        "live_leg_source": (
            "LiveEngine._charge_fill_cost -> resolve_fee_bps(aggressive)=0.6 PLUS "
            "PaperBroker._fill_market moving the fill price by slippage_bps=0.5"
        ),
        "double_counted_component_bps": PAPER_SLIPPAGE_BPS,
        "double_count_explanation": (
            "cost_profile('us.stock').aggressive is fee 0.0 + spread 0.5 + impact 0.1; "
            "PaperBroker.slippage_bps=0.5 is ALSO a half-spread. The live leg therefore "
            "crosses the spread twice while the vector twin crosses it once."
        ),
        "pod_unified_cost_bps": headline_one_way_bps(),
        "predicted_mean_drift_from_gap": predicted,
        "observed_mean_drift_papertrack": observed_drift,
        "drift_reconciles": bool(abs(predicted - observed_drift) < 0.006),
        "us_stock_profile_bps": {
            s: cost_bps(MARKET, s) for s in ("aggressive", "central", "conservative")
        },
        "promoted_data_path_provenance": {
            "loader_used_by_promoted_run": (
                "research/overnight_anomaly_e2e.py -> CsvBarStore(root=resolve_baseline_root()), i.e. the "
                "git-committed bars baseline retired in commit 7043cc5f (#195)"
            ),
            "basis_consistent": True,
            "evidence": (
                "measured on the retired baseline read back out of git at 7043cc5f^: "
                "log(open/close) drift SPY -0.006%/yr, QQQ -0.014%/yr, IWM -0.010%/yr, "
                "DIA -0.004%/yr (a mixed basis would drift by the dividend yield and jump on "
                "splits); overnight means SPY +2.59, QQQ +4.42, IWM +4.43, DIA +2.07 bp/day, "
                "matching the independent 2005-2026 EODHD-raw measurement (+3.37/+4.55/+4.76/"
                "+2.96 bp/day); NVDA's largest 'overnight' prints land on real earnings gaps "
                "(2023-05-25 +26.1%), not on split dates"
            ),
            "conclusion": (
                "the +1.17 PASS did NOT come from the EODHDEODSource adjusted-open bug — the "
                "committed baseline it used carried fully-adjusted OHLC. That PASS is invalid "
                "for a different and simpler reason: it was gated at ZERO cost (exp_id ..._c0) "
                "and was the maximum of a 12-config sweep whose every non-zero-cost sibling "
                "printed Sharpe -1.17..-3.60."
            ),
            "note_for_new_runs": (
                "the CURRENT default baseline (.baseline_cache via provision -> "
                "EODHDEODSource(adjusted=True)) IS mixed-basis and must never be used for "
                "session decomposition; use quant.data.raw.raw_bars(basis='adjusted')."
            ),
        },
    }


# ================================================================================== evaluate ==
def evaluate(frames: dict[str, pd.DataFrame], *, label: str, strict: bool) -> dict[str, Any]:
    ppy = daily_periods_per_year("XNYS")
    one_way = headline_one_way_bps()

    # liquidity ordering is derived on the full universe's shared span (fair comparison),
    # but every arm then runs on ITS OWN subset span so the promoted book keeps its history.
    wide = panels_for(frames, ETF_UNIVERSE)
    ranked = _liquidity_rank(wide["volume"], wide["close"])
    promoted = [c for c in PROMOTED_UNIVERSE if c in frames] or ranked[:4]

    panels = panels_for(frames, promoted)
    open_px, close_px, volume = panels["open"], panels["close"], panels["volume"]

    # abort gate: >50 bp/day mean overnight is structurally impossible on broad ETFs and is the
    # signature of a mixed adjustment basis (the EODHDEODSource adjusted-open bug prints ~2100).
    audit = adjustment_audit(
        wide["open"], wide["close"], max_abs_mean_overnight=0.005, raise_on_fail=strict
    )
    sr = session_returns(open_px, close_px)
    overnight, intraday = sr.overnight, sr.intraday

    # benchmark: equal-weight buy-and-hold of the promoted basket (the beta this must beat)
    benchmark = sr.total[promoted].mean(axis=1)

    bar_audits = {
        c: audit_bars(
            pd.DataFrame(
                {
                    "ts": close_px.index,
                    "open": open_px[c].to_numpy(),
                    "high": np.maximum(open_px[c], close_px[c]).to_numpy(),
                    "low": np.minimum(open_px[c], close_px[c]).to_numpy(),
                    "close": close_px[c].to_numpy(),
                    "volume": volume[c].to_numpy(),
                }
            )
        ).to_dict()
        for c in promoted
    }

    arms: dict[str, Any] = {}

    # --- arm 1: recheck_full_cost (HEADLINE A) — the promoted config, honest cost ------------
    grid1: dict[str, float] = {}
    for w in WINDOW_GRID:
        a = _evaluate_arm(
            f"recheck_full_cost_w{w}",
            overnight=overnight,
            intraday=intraday,
            codes=promoted,
            window=w,
            quantile=0.0,
            shape=SHAPES["plain"],
            one_way_bps=one_way,
            ppy=ppy,
            benchmark=benchmark,
            label=label,
        )
        grid1[f"window={w}"] = a["sharpe_5f_oos"]
        if w == HEADLINE_WINDOW:
            arms["recheck_full_cost"] = a
    arms["recheck_full_cost"]["param_stability"] = grid1

    # --- arm 2: liquid_core — the names x net-Sharpe frontier --------------------------------
    frontier: list[dict[str, Any]] = []
    for k in K_GRID:
        codes = ranked[:k]
        if len(codes) < 2:
            continue
        # each K runs on its own subset's shared span (a late-listing ETF must not silently
        # truncate the whole frontier), and is benchmarked against that span's own EW hold.
        sub = panels_for(frames, codes)
        sub_sr = session_returns(sub["open"], sub["close"])
        a = _evaluate_arm(
            f"liquid_core_k{k}",
            overnight=sub_sr.overnight,
            intraday=sub_sr.intraday,
            codes=codes,
            window=HEADLINE_WINDOW,
            quantile=0.0,
            shape=SHAPES["plain"],
            one_way_bps=one_way,
            ppy=ppy,
            benchmark=sub_sr.total[codes].mean(axis=1),
            label=label,
        )
        frontier.append(
            {
                "k": k,
                "codes": codes,
                "span": [
                    str(sub["close"].index.min().date()),
                    str(sub["close"].index.max().date()),
                ],
                "sharpe_5f_oos": a["sharpe_5f_oos"],
                "excess_over_benchmark_sharpe": a["excess_over_benchmark_sharpe"],
                "mean_drift_ann": a["mean_drift_ann"],
                "breakeven_one_way_bps": a["breakeven_one_way_bps"],
                "verdict": a["verdict"],
            }
        )
        if k == HEADLINE_K:
            arms["liquid_core"] = a
    if "liquid_core" not in arms and frontier:
        arms["liquid_core"] = _evaluate_arm(
            "liquid_core_fallback",
            overnight=overnight,
            intraday=intraday,
            codes=ranked[: K_GRID[0]],
            window=HEADLINE_WINDOW,
            quantile=0.0,
            shape=SHAPES["plain"],
            one_way_bps=one_way,
            ppy=ppy,
            benchmark=benchmark,
            label=label,
        )
    arms["liquid_core"]["frontier"] = frontier

    # --- arm 3: conditional_hold — carry-through + quantile gate (turnover killers) ----------
    cond: list[dict[str, Any]] = []
    for shape_name, q, src in COND_GRID:
        a = _evaluate_arm(
            f"conditional_hold_{shape_name}_q{q}_{src}",
            overnight=overnight,
            intraday=intraday,
            codes=promoted,
            window=HEADLINE_WINDOW,
            quantile=q,
            shape=SHAPES[shape_name],
            one_way_bps=one_way,
            ppy=ppy,
            benchmark=benchmark,
            label=label,
            mom_panel=(sr.total if src == "total" else None),
        )
        cond.append(
            {
                "shape": shape_name,
                "quantile": q,
                "momentum_source": src,
                "sharpe_5f_oos": a["sharpe_5f_oos"],
                "excess_over_benchmark_sharpe": a["excess_over_benchmark_sharpe"],
                "alpha_ann_vs_benchmark": a["alpha_ann_vs_benchmark"],
                "turnover_sides_per_year": a["turnover_sides_per_year"],
                "mean_drift_ann": a["mean_drift_ann"],
                "corr_vs_benchmark": a["corr_vs_benchmark"],
                "breakeven_one_way_bps": a["breakeven_one_way_bps"],
                "verdict": a["verdict"],
            }
        )
        if (shape_name, q, src) == ("carry", 0.0, "overnight"):
            arms["conditional_hold"] = a
    arms["conditional_hold"]["variants"] = cond
    # falsification verdict: does the overnight gate beat a plain close-to-close gate?
    by_key = {(c["shape"], c["quantile"], c["momentum_source"]): c for c in cond}
    treat = by_key.get(("carry", 0.0, "overnight"))
    ctrl = by_key.get(("carry", 0.0, "total"))
    if treat and ctrl:
        delta = treat["sharpe_5f_oos"] - ctrl["sharpe_5f_oos"]
        arms["conditional_hold"]["overnight_signal_control"] = {
            "carry_overnight_momentum_sharpe": treat["sharpe_5f_oos"],
            "carry_total_momentum_sharpe": ctrl["sharpe_5f_oos"],
            "delta_sharpe": delta,
            "verdict": (
                "the overnight gate adds nothing — this is plain time-series momentum wearing "
                "the anomaly's name"
                if delta <= 0.15
                else "the overnight gate carries incremental information over close-to-close"
            ),
        }

    # --- arm 4: overnight_minus_intraday — long night / short day ----------------------------
    arms["overnight_minus_intraday"] = _evaluate_arm(
        "overnight_minus_intraday",
        overnight=overnight,
        intraday=intraday,
        codes=promoted,
        window=HEADLINE_WINDOW,
        quantile=0.0,
        shape=SHAPES["short_intraday"],
        one_way_bps=one_way,
        ppy=ppy,
        benchmark=benchmark,
        label=label,
    )

    # --- arm 5: breakeven_scan (sensitivity, not a strategy) ---------------------------------
    scan = _breakeven_scan(overnight, intraday, promoted, window=HEADLINE_WINDOW, ppy=ppy)

    diagnostics = _cost_basis_diagnostics(
        ppy, arms["recheck_full_cost"]["turnover_sides_per_year"] * GROSS
    )
    diagnostics.update(
        {
            "adjustment_audit": audit,
            "audit_bars_promoted": bar_audits,
            "liquidity_rank": ranked,
            "promoted_universe": promoted,
            "benchmark": "equal-weight buy-and-hold of the promoted 4-ETF basket",
            "benchmark_sharpe": _sharpe(benchmark, ppy),
            "benchmark_ann_return": _ann_return(benchmark, ppy),
            "session_decomposition": {
                "overnight": {
                    "sharpe": _sharpe(overnight[promoted].mean(axis=1), ppy),
                    "ann_return": _ann_return(overnight[promoted].mean(axis=1), ppy),
                    "mean_bps_per_day": float(overnight[promoted].mean(axis=1).mean() * 1e4),
                },
                "intraday": {
                    "sharpe": _sharpe(intraday[promoted].mean(axis=1), ppy),
                    "ann_return": _ann_return(intraday[promoted].mean(axis=1), ppy),
                    "mean_bps_per_day": float(intraday[promoted].mean(axis=1).mean() * 1e4),
                },
            },
            "n_trials_accounting": {
                "prior_family_trials": PRIOR_FAMILY_TRIALS,
                "pod_trials": POD_TRIALS,
                "total": N_TRIALS,
                "note": (
                    "re-adjudication protocol: the family's cumulative trial charge does NOT "
                    "reset. use_ledger_trials=False because N_TRIALS already IS the cumulative "
                    "number (a pod-local ledger would otherwise re-accumulate it per call)."
                ),
            },
            "short_leg_disclosure": (
                "overnight_minus_intraday's short leg lives inside the synthetic asset return, "
                "not the weight panel, so trade_mode_gate sees a long-only book. us.stock "
                "allows shorting so nothing is hidden, but the gate is not the check here."
            ),
        }
    )

    return {
        "label": label,
        "span": [str(close_px.index.min().date()), str(close_px.index.max().date())],
        "n_bars": len(close_px),
        "n_etfs": int(close_px.shape[1]),
        "periods_per_year": ppy,
        "headline_one_way_bps": one_way,
        "arms": arms,
        "breakeven_scan": scan,
        "diagnostics": diagnostics,
    }


# ================================================================================ adjudication ==
def self_judge(r: dict[str, Any]) -> dict[str, Any]:
    """(A) does the promoted config still clear the bar? (B) does any rescue shape clear it?

    Gate floor (routine (I)): 5f-OOS Sharpe >= 1.0, worst fold >= 0, |corr vs buy-and-hold|
    < 0.4, 2x-cost Sharpe > 0, and the harness verdict itself PASS.
    """
    arms = r["arms"]
    head = arms["recheck_full_cost"]

    def clears(a: dict[str, Any]) -> tuple[bool, list[str]]:
        why: list[str] = []
        if not (np.isfinite(a["sharpe_5f_oos"]) and a["sharpe_5f_oos"] >= 1.0):
            why.append(f"5f-OOS Sharpe {a['sharpe_5f_oos']:.2f} < 1.0")
        if not (np.isfinite(a["worst_fold"]) and a["worst_fold"] >= 0.0):
            why.append(f"worst fold {a['worst_fold']:.2f} < 0")
        if not (np.isfinite(a["corr_vs_benchmark"]) and abs(a["corr_vs_benchmark"]) < 0.4):
            why.append(
                f"corr vs buy-and-hold {a['corr_vs_benchmark']:.2f} >= 0.4 (disguised beta; "
                f"beta {a['beta_vs_benchmark']:.2f}, excess-over-hold Sharpe "
                f"{a['excess_over_benchmark_sharpe']:.2f})"
            )
        if not a["sharpe_2x_cost"] > 0:
            why.append(f"dies at 2x cost ({a['sharpe_2x_cost']:.2f})")
        if a["verdict"] != "PASS":
            failed = ",".join(g["name"] for g in a["gates"] if g["severity"] == "fail")
            why.append(f"harness verdict {a['verdict']} (failed: {failed or 'n/a'})")
        return (not why), why

    head_ok, head_why = clears(head)
    rescue: list[dict[str, Any]] = []
    for name in ("liquid_core", "conditional_hold", "overnight_minus_intraday"):
        a = arms[name]
        ok, why = clears(a)
        rescue.append(
            {
                "arm": name,
                "passes": ok,
                "sharpe_5f_oos": a["sharpe_5f_oos"],
                "excess_over_benchmark_sharpe": a["excess_over_benchmark_sharpe"],
                "turnover_sides_per_year": a["turnover_sides_per_year"],
                "breakeven_one_way_bps": a["breakeven_one_way_bps"],
                "reasons": why,
            }
        )
    any_rescue = any(x["passes"] for x in rescue)
    scan = r["breakeven_scan"]["summary"]
    best_breakeven = max(
        (
            v["breakeven_one_way_bps"]
            for v in scan.values()
            if np.isfinite(v["breakeven_one_way_bps"])
        ),
        default=float("nan"),
    )
    return {
        "verdict": "PASS" if (head_ok or any_rescue) else "REJECT",
        "blocked_by": "; ".join(head_why) if not head_ok else "",
        "A_recheck_passes": head_ok,
        "A_reasons": head_why,
        "A_recommendation": (
            "KEEP promoted" if head_ok else "DEMOTE — the c0 PASS does not survive honest cost"
        ),
        "B_any_rescue_shape_passes": any_rescue,
        "B_rescue_detail": rescue,
        "best_breakeven_one_way_bps": best_breakeven,
        "user_cost_band_bps": {
            "aggressive_profile": cost_bps(MARKET, "aggressive"),
            "aggressive_plus_paper_slippage": headline_one_way_bps(),
            "central_profile": cost_bps(MARKET, "central"),
            "conservative_profile": cost_bps(MARKET, "conservative"),
        },
    }


def _print_report(r: dict[str, Any]) -> None:
    d, sj = r["diagnostics"], r["self_judgement"]
    sess = d["session_decomposition"]
    print(
        f"\n=== podO_overnight_recheck [{r['label']}] {r['span'][0]} -> {r['span'][1]} "
        f"({r['n_bars']} bars, {r['n_etfs']} ETFs) ==="
    )
    print(
        f"[adjustment audit] ok={d['adjustment_audit']['ok']} "
        f"failures={len(d['adjustment_audit']['failures'])}"
    )
    print(
        f"[sessions] overnight {sess['overnight']['mean_bps_per_day']:+.2f} bp/day "
        f"(Sharpe {sess['overnight']['sharpe']:+.2f}, {sess['overnight']['ann_return']:+.2%}/yr) | "
        f"intraday {sess['intraday']['mean_bps_per_day']:+.2f} bp/day "
        f"(Sharpe {sess['intraday']['sharpe']:+.2f})"
    )
    print(
        f"[cost basis] promoted gate {d['promoted_gate_cost_bps']:.1f} bp -> vector twin "
        f"{d['vector_twin_cost_bps']:.1f} bp -> live leg {d['live_leg_cost_bps']:.1f} bp "
        f"(double-counted spread {d['double_counted_component_bps']:.1f} bp); "
        f"predicted drift {d['predicted_mean_drift_from_gap']:+.2%}/yr vs observed "
        f"{d['observed_mean_drift_papertrack']:+.2%}/yr -> reconciles={d['drift_reconciles']}"
    )
    print(
        f"\n{'arm':26s} {'Sharpe':>7s} {'worst':>7s} {'2xcost':>7s} {'corrBH':>7s} {'beta':>6s} "
        f"{'exBH':>6s} {'sides/yr':>9s} {'drift':>8s} {'BE bps':>7s}  verdict"
    )
    for name, a in r["arms"].items():
        print(
            f"{name:26s} {a['sharpe_5f_oos']:+7.2f} {a['worst_fold']:+7.2f} "
            f"{a['sharpe_2x_cost']:+7.2f} {a['corr_vs_benchmark']:+7.2f} "
            f"{a['beta_vs_benchmark']:+6.2f} {a['excess_over_benchmark_sharpe']:+6.2f} "
            f"{a['turnover_sides_per_year']:9.1f} {a['mean_drift_ann']:+8.2%} "
            f"{a['breakeven_one_way_bps']:7.2f}  {a['verdict']}"
        )
    print("\n[breakeven scan] one-way bps at which each shape dies:")
    for shape, v in r["breakeven_scan"]["summary"].items():
        print(
            f"  {shape:16s} gross Sharpe {v['gross_sharpe']:+.2f}  sides/yr "
            f"{v['turnover_sides_per_year']:6.1f}  BREAKEVEN {v['breakeven_one_way_bps']:6.2f} bp  "
            f"Sharpe>=1 up to {v['cost_where_sharpe_crosses_1']:.2f} bp  "
            f"@headline {v['sharpe_at_headline']:+.2f}  @central {v['sharpe_at_central']:+.2f}"
        )
    print(f"\n[verdict] {sj['verdict']}  (A) {sj['A_recommendation']}")
    for w in sj["A_reasons"]:
        print(f"    A-blocker: {w}")
    print(f"  (B) any rescue shape passes: {sj['B_any_rescue_shape_passes']}")
    for x in sj["B_rescue_detail"]:
        print(
            f"    {x['arm']:26s} pass={x['passes']!s:5s} BE={x['breakeven_one_way_bps']:.2f} bp "
            f"sides/yr={x['turnover_sides_per_year']:.0f} "
            f"exBH={x['excess_over_benchmark_sharpe']:+.2f}  {'; '.join(x['reasons'][:2])}"
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="offline synthetic pipeline smoke")
    ap.add_argument(
        "--source",
        default="auto",
        choices=("auto", "raw", "git-baseline"),
        help="real-data loader (auto = raw if on fornax, else the retired git baseline)",
    )
    args = ap.parse_args()

    if args.synthetic:
        frames, label, strict = synthetic_frames(), "synthetic", False
    else:
        frames, src = load_frames(args.source)
        label, strict = f"us_etf_{src}", True

    result = evaluate(frames, label=label, strict=strict)
    result.update(
        {
            "pod": "podO_overnight_recheck",
            "family": FAMILY,
            "market": MARKET,
            "n_trials": N_TRIALS,
            "generated_at": datetime.now(UTC).isoformat(),
        }
    )
    result["self_judgement"] = sj = self_judge(result)
    result["verdict"] = sj["verdict"]
    result["blocked_by"] = sj["blocked_by"]
    result["notes"] = (
        "机制:美股 ETF 隔夜溢价(close→open)真实存在(gross 层面),日内近乎为零。死因不是信号,"
        "是执行形态——朴素形态每天两次换手 ≈504 sides/yr,把 gross edge 按 bp 一刀刀削光。"
        "盈亏平衡单边成本见 breakeven_scan。原 PASS(+1.17)是 c0(零成本)且是 12 组配置里的最大值,"
        "本 pod 用向量闸与实盘腿一致的成本口径重裁。"
    )
    # results.json arm list in the fleet's fixed schema
    result["arms_summary"] = [
        {
            "name": k,
            "sharpe_5f_oos": v["sharpe_5f_oos"],
            "worst_fold": v["worst_fold"],
            "sharpe_2x_cost": v["sharpe_2x_cost"],
            "corr_vs_benchmark": v["corr_vs_benchmark"],
            "max_dd": v["max_dd"],
            "turnover": v["turnover_sides_per_year"],
            "n_obs": v["n_obs"],
            "verdict": v["verdict"],
        }
        for k, v in result["arms"].items()
    ]
    result["headline"] = result["arms"]["recheck_full_cost"]

    out = HERE / ("results_synthetic.json" if args.synthetic else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))
    _print_report(result)
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
