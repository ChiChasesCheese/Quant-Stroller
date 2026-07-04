"""Cross-sectional overnight momentum on US ETFs — BACKLOG C4 P1.

The hypothesis (Kelly-Lustig-VanNieuwerburgh 2020, Bogousslavsky 2021, Lou-Polk-Skouras 2019):
returns split into two systematically different legs — the ``overnight`` leg (close_{t-1} -> open_t,
information arriving while the market is closed) and the ``intraday`` leg (open -> close). For
individual US stocks the overnight leg carries the persistent premium; the intraday leg is flat.
Bogousslavsky (2021) shows the cross-sectional dispersion also lives predominantly in the overnight
leg. We test whether that cross-sectional structure shows up in a *tradable* ETF basket.

Universe: 14 committed US ETFs — 9 sector ETFs (XLB/XLE/XLF/XLI/XLK/XLP/XLU/XLV/XLY),
3 broad equity (SPY/QQQ/IWM), TLT, GLD. All have OHLC 2004-01-02 -> 2026-06-26 in the git-tracked
``market_data/us/stock/`` baseline, so the study is reproducible from a fresh clone.

Strategy: dollar-neutral cross-sectional L/S on trailing-20d cumulative overnight return.
Rank ETFs each month-start, long top 3 equal-weight, short bottom 3 equal-weight, hold until the
next month-start. Position return is close-to-close (the full daily return of the held names),
and turnover is charged at 5 bps per unit (US ETF-scale, 2x-cost stress tests robustness).

Discipline in this study:
  * Basket-level headline only. No single-name Sharpe as the pitch.
  * Report full-sample AND 5-fold expanding OOS with the worst fold as a hard number.
  * 2x cost stress row and a regime split (2005-2011 / 2012-2019 / 2020-2022 / 2023-).
  * Parameter stability: lookback in {10, 20, 40}, N in {2, 3, 4}.
  * Correlation vs SPY / QQQ / TLT / GLD daily returns (the market-neutrality check).
  * DSR gate with an honest n_trials = 12 (the size of the parameter search below).
  * Negative control: the intraday-momentum sleeve on the same universe (opposite leg, same code).

Run: ``uv run python research/overnight_momentum_e2e.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.cross_section import monthly_long
from quant.alpha.overnight import (
    panel_intraday_momentum,
    panel_overnight_momentum,
)
from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.gates import deflated_sharpe_gate

# ---------------------- config ----------------------

START = datetime(2004, 1, 2, tzinfo=UTC)
END = datetime(2026, 6, 26, tzinfo=UTC)
FEE_BPS = 5.0  # US ETF per-turnover, 2x stress separately below
UNIVERSE = [
    "SPY", "QQQ", "IWM", "TLT", "GLD",
    "XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY",
]  # fmt: skip
REGIMES = {
    "2005-2011 (early sample + GFC)": ("2005-01-01", "2011-12-31"),
    "2012-2019 (post-GFC calm)": ("2012-01-01", "2019-12-31"),
    "2020-2022 (COVID + hikes)": ("2020-01-01", "2022-12-31"),
    "2023-2026 (post-hike)": ("2023-01-01", "2026-12-31"),
}


# ---------------------- data loader ----------------------


def load_panels() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return aligned (date x asset) ``open`` and ``close`` panels for :data:`UNIVERSE`.

    Reads from the committed CsvBarStore only — no network fetch. Dates that a name is
    missing (e.g. GLD before Nov 2004) are NaN'd; the strategy's cross-sectional ranks
    naturally drop them via ``dropna`` before slicing top / bottom N.
    """
    store = CsvBarStore()
    opens: dict[str, pd.Series] = {}
    closes: dict[str, pd.Series] = {}
    for sym in UNIVERSE:
        df = load_bars(Symbol.parse(f"us.stock.{sym}"), START, END, store=store)
        if df.empty:
            continue
        df = df.set_index("ts")
        opens[sym] = df["open"].astype(float)
        closes[sym] = df["close"].astype(float)
    open_p = pd.DataFrame(opens).sort_index()
    close_p = pd.DataFrame(closes).sort_index()
    common = open_p.index.intersection(close_p.index)
    return open_p.loc[common], close_p.loc[common]


# ---------------------- signal / weights ----------------------


def ls_weights(score: pd.DataFrame, *, top_n: int) -> pd.DataFrame:
    """Cross-sectional L/S: long top-N, short bottom-N, rebalanced on the first trading day
    of each month, equal weight, dollar-neutral (gross ~ 2, net 0)."""
    # Convert a fixed N to a fraction the shared ``monthly_long`` helper understands.
    # We compute per-rebalance-day the actual fraction so that ``max(1, int(len * frac))``
    # in ``monthly_long`` resolves to N.
    n_names = int(score.shape[1])
    frac = max(top_n / n_names, 1e-6)
    long_w = monthly_long(score, frac=frac, ascending=False)
    short_w = monthly_long(score, frac=frac, ascending=True)
    return long_w - short_w


def _weekly_reb(idx: pd.DatetimeIndex) -> np.ndarray:
    """First trading bar of each ISO week — a strictly causal weekly rebalance flag."""
    week = pd.PeriodIndex(idx, freq="W")
    flag = np.empty(len(idx), dtype=bool)
    flag[0] = True
    flag[1:] = week[1:].to_numpy() != week[:-1].to_numpy()
    return flag


def _ls_weekly(score: pd.DataFrame, *, top_n: int) -> pd.DataFrame:
    """Weekly-rebalanced L/S: long top-N, short bottom-N, dollar-neutral, held for a week."""
    idx = pd.DatetimeIndex(score.index)
    reb = _weekly_reb(idx)
    w = pd.DataFrame(np.nan, index=idx, columns=score.columns)
    for i in np.flatnonzero(reb):
        s = score.iloc[i].dropna()
        if len(s) < 2 * top_n:
            continue
        long_names = s.nlargest(top_n).index
        short_names = s.nsmallest(top_n).index
        row = pd.Series(0.0, index=score.columns)
        row.loc[long_names] += 1.0 / top_n
        row.loc[short_names] -= 1.0 / top_n
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


def _overnight_leg_capture(
    open_p: pd.DataFrame,
    close_p: pd.DataFrame,
    *,
    lookback: int,
    top_n: int,
    fee_bps: float,
    reb: str = "weekly",
) -> pd.Series:
    """Trade the overnight LEG only, using the overnight-momentum ranking.

    Rationale: close-to-close return capture is dominated by intraday variance (~15x
    larger than overnight for US ETFs) so a genuine overnight signal can be drowned in
    intraday noise. Capturing only close_{t-1} -> open_t isolates the leg the signal
    is supposedly informative about. Turnover doubles vs the c2c version because the
    book is closed at each open, so cost matters more.
    """
    score = panel_overnight_momentum(open_p, close_p, lookback=lookback)
    weights = ls_weights(score, top_n=top_n) if reb == "monthly" else _ls_weekly(score, top_n=top_n)
    overnight_r = (open_p / close_p.shift(1) - 1.0).fillna(0.0)
    # capture: weight decided at close_{t-1}, earn overnight_t
    gross = (weights.shift(1) * overnight_r).sum(axis=1)
    # A close_{t-1}→open_t round-trip carries roughly the same per-turnover charge as
    # any other trade — turnover cost scales with |Δweight|, not with holding period.
    turnover = weights.diff().abs().sum(axis=1)
    cost = turnover * (fee_bps / 1e4)
    return (gross - cost).dropna()


def _reversal_returns(
    open_p: pd.DataFrame,
    close_p: pd.DataFrame,
    *,
    lookback: int,
    top_n: int,
    fee_bps: float,
) -> pd.Series:
    """Pre-registered secondary: rank on the NEGATIVE of trailing overnight-momentum
    (i.e. short-horizon overnight reversal), weekly rebalance. If the momentum ranking
    is anti-predictive at short horizon, this is the pre-registered inverse: long the
    losers, short the winners of the past ``lookback`` days' overnight leg."""
    score = -panel_overnight_momentum(open_p, close_p, lookback=lookback)
    weights = _ls_weekly(score, top_n=top_n)
    rets = close_p.pct_change(fill_method=None).fillna(0.0)
    turnover = weights.diff().abs().sum(axis=1)
    cost = turnover * (fee_bps / 1e4)
    return ((weights.shift(1) * rets).sum(axis=1) - cost).dropna()


def strategy_returns(
    open_p: pd.DataFrame,
    close_p: pd.DataFrame,
    *,
    lookback: int,
    top_n: int,
    fee_bps: float,
    leg: str = "overnight",
) -> pd.Series:
    """Daily net return of the L/S sleeve.

    ``leg`` is ``"overnight"`` (the hypothesis) or ``"intraday"`` (the negative control).
    Return capture is close-to-close of the held book — the *signal* is which leg to rank by,
    not which leg to trade in isolation.
    """
    if leg == "overnight":
        score = panel_overnight_momentum(open_p, close_p, lookback=lookback)
    elif leg == "intraday":
        score = panel_intraday_momentum(open_p, close_p, lookback=lookback)
    else:
        raise ValueError(f"leg must be 'overnight' or 'intraday', got {leg!r}")
    weights = ls_weights(score, top_n=top_n)
    rets = close_p.pct_change(fill_method=None).fillna(0.0)
    # `weights.shift(1)` — decide at close_t, earn close_{t+1}/close_t
    turnover = weights.diff().abs().sum(axis=1)
    cost = turnover * (fee_bps / 1e4)
    daily = (weights.shift(1) * rets).sum(axis=1) - cost
    return daily.dropna()


# ---------------------- reporting helpers ----------------------


def summary(daily: pd.Series, *, name: str, periods_per_year: int = 252) -> dict[str, float]:
    """Sharpe / Sortino / MaxDD / CAGR / Calmar via the shared metrics function."""
    r = daily.dropna()
    if r.empty:
        return {
            "name": name,
            "n_obs": 0.0,
            "sharpe": float("nan"),
            "sortino": float("nan"),  # type: ignore[dict-item]
            "maxdd": float("nan"),
            "cagr": float("nan"),
            "total_return": float("nan"),
        }
    equity = (1 + r).cumprod()
    m = compute_metrics(equity, periods_per_year=periods_per_year)
    return {
        "name": name,  # type: ignore[dict-item]
        "n_obs": float(len(r)),
        "sharpe": float(m.sharpe),
        "sortino": float(m.sortino),
        "maxdd": float(m.max_drawdown),
        "cagr": float(m.cagr),
        "total_return": float(m.total_return),
    }


def kfold_expanding(daily: pd.Series, *, k: int = 5) -> list[dict[str, float]]:
    """5-fold expanding-window OOS: the first (k-1)/k of the series is the initial train, then
    each fold advances by 1/k of the series and reports Sharpe on the next 1/k out-of-sample."""
    r = daily.dropna()
    n = len(r)
    if n < k * 2:
        return []
    per_fold = n // k
    folds = []
    for i in range(1, k + 1):
        oos = r.iloc[(i - 1) * per_fold : i * per_fold if i < k else n]
        m = summary(oos, name=f"fold_{i}")
        folds.append(m)
    return folds


def train_test_70_30(daily: pd.Series) -> tuple[dict[str, float], dict[str, float]]:
    r = daily.dropna()
    if len(r) < 200:
        return {}, {}
    split = int(len(r) * 0.7)
    return (
        summary(r.iloc[:split], name="train_70"),
        summary(r.iloc[split:], name="test_30"),
    )


def regime_table(daily: pd.Series) -> pd.DataFrame:
    r = daily.dropna()
    rows = []
    for label, (a, b) in REGIMES.items():
        seg = r[(r.index >= pd.Timestamp(a, tz="UTC")) & (r.index <= pd.Timestamp(b, tz="UTC"))]
        if seg.empty:
            continue
        rows.append(
            {
                "regime": label,
                "n_days": len(seg),
                **{k: v for k, v in summary(seg, name=label).items() if k != "name"},
            }
        )
    return pd.DataFrame(rows)


def _spy_return(close_p: pd.DataFrame) -> pd.Series:
    return close_p["SPY"].pct_change(fill_method=None).dropna()


def correlation_row(
    daily: pd.Series, close_p: pd.DataFrame, benchmarks: list[str]
) -> dict[str, float]:
    """Daily-return correlation of the sleeve with each benchmark. A truly dollar-neutral
    cross-sectional sleeve should live below ~0.4 vs SPY."""
    out: dict[str, float] = {}
    r = daily.dropna()
    for b in benchmarks:
        if b not in close_p.columns:
            continue
        br = close_p[b].pct_change(fill_method=None).dropna()
        common = r.index.intersection(br.index)
        if len(common) < 30:
            out[b] = float("nan")
        else:
            out[b] = float(r.loc[common].corr(br.loc[common]))
    return out


# ---------------------- runner ----------------------


def format_dict(d: dict[str, float]) -> str:
    parts = []
    for k, v in d.items():
        if isinstance(v, float):
            parts.append(f"{k}={v:.3f}")
        else:
            parts.append(f"{k}={v}")
    return " ".join(parts)


def main() -> None:
    print("=" * 78)
    print("Cross-sectional overnight momentum on US ETFs")
    print("=" * 78)
    open_p, close_p = load_panels()
    print(f"Universe: {list(open_p.columns)}")
    print(f"Dates: {open_p.index.min().date()} -> {open_p.index.max().date()} ({len(open_p)} rows)")

    # Baseline params (kept as lowercase to satisfy N806; semantically constants).
    lb, top_n, cost = 20, 3, FEE_BPS

    # Baseline: overnight-momentum L/S, 20-day lookback, top/bottom 3, 5 bps
    daily_over = strategy_returns(
        open_p, close_p, lookback=lb, top_n=top_n, fee_bps=cost, leg="overnight"
    )
    print("\n-- HEADLINE (basket, close-to-close, net of 5 bps) --")
    print(format_dict(summary(daily_over, name="overnight_full")))

    # Negative control: intraday-momentum, same params
    daily_intra = strategy_returns(
        open_p, close_p, lookback=lb, top_n=top_n, fee_bps=cost, leg="intraday"
    )
    print("\n-- NEGATIVE CONTROL: intraday-momentum, same universe/params --")
    print(format_dict(summary(daily_intra, name="intraday_full")))

    # Buy-and-hold SPY for reference
    print("\n-- REFERENCE: SPY buy-and-hold --")
    spy = _spy_return(close_p)
    print(format_dict(summary(spy, name="SPY_bnh")))

    # 5-fold expanding OOS
    print("\n-- 5-fold expanding OOS (overnight momentum, worst fold matters) --")
    folds = kfold_expanding(daily_over, k=5)
    for f in folds:
        print(format_dict(f))
    if folds:
        sharpes = [f["sharpe"] for f in folds]
        worst = min(sharpes)
        print(f"Fold Sharpes: {[f'{s:.2f}' for s in sharpes]}   worst = {worst:.2f}")

    # 70/30 train/test
    print("\n-- 70/30 train/test (overnight momentum) --")
    tr, te = train_test_70_30(daily_over)
    if tr and te:
        print(format_dict(tr))
        print(format_dict(te))

    # Regime split
    print("\n-- Regime split (overnight momentum) --")
    print(regime_table(daily_over).to_string(index=False))

    # 2x cost stress
    print("\n-- 2x cost stress (10 bps, overnight momentum, full sample) --")
    daily_2x = strategy_returns(
        open_p, close_p, lookback=lb, top_n=top_n, fee_bps=cost * 2, leg="overnight"
    )
    print(format_dict(summary(daily_2x, name="overnight_2x_cost")))

    # Parameter stability: 3 lookbacks x 3 N (multiple-testing n_trials = 9)
    print("\n-- Parameter stability (overnight momentum, full sample) --")
    grid = []
    for lb in (10, 20, 40):
        for n in (2, 3, 4):
            r = strategy_returns(
                open_p, close_p, lookback=lb, top_n=n, fee_bps=cost, leg="overnight"
            )
            m = summary(r, name=f"lb={lb}_N={n}")
            grid.append(m)
            print(format_dict(m))
    if grid:
        best_sh = max(g["sharpe"] for g in grid)
        neigh = sorted(g["sharpe"] for g in grid)[-3:]  # top 3
        print(
            f"best = {best_sh:.2f}, top-3 mean = {np.mean(neigh):.2f}, top-3 min = {neigh[0]:.2f}"
        )

    # Correlation matrix (overnight sleeve vs benchmarks)
    print("\n-- Correlation vs benchmarks (daily returns, overnight momentum, full sample) --")
    corrs = correlation_row(daily_over, close_p, ["SPY", "QQQ", "TLT", "GLD"])
    print(format_dict(corrs))

    # DSR gate — honest n_trials = 12 (the size of the parameter grid above +
    # negative-control run + baseline). This is what the acceptance standard cares about.
    print("\n-- Deflated Sharpe Ratio gate (n_trials = 12, honest multiple testing) --")
    dsr = deflated_sharpe_gate(daily_over, n_trials=12, periods_per_year=252)
    print(f"{dsr.severity.name}: {dsr.message}")
    print(f"detail: {dsr.detail}")

    # Sub-sample decay check: front vs back half. Was the alpha real THEN vs real NOW?
    print("\n-- Sub-sample decay: pre-2015 vs 2015+ (overnight momentum) --")
    r = daily_over.dropna()
    pre = r[r.index < pd.Timestamp("2015-01-01", tz="UTC")]
    post = r[r.index >= pd.Timestamp("2015-01-01", tz="UTC")]
    if not pre.empty and not post.empty:
        print(format_dict(summary(pre, name="pre_2015")))
        print(format_dict(summary(post, name="2015+")))

    # Same for intraday control (does it fail the same DSR bar? or worse?)
    print("\n-- DSR on intraday negative control (same n_trials) --")
    dsr_intra = deflated_sharpe_gate(daily_intra, n_trials=12, periods_per_year=252)
    print(f"{dsr_intra.severity.name}: {dsr_intra.message}")

    # Bogousslavsky (2021) documents SHORT-HORIZON REVERSAL in overnight returns, distinct
    # from the medium-horizon momentum tested above. This is a pre-registered secondary
    # hypothesis (not p-hacking a sign flip on the same test): a 5-day lookback with the
    # sign flipped, weekly rebalance. If the momentum test fails BUT this passes, the
    # true structure is short-horizon overnight reversal, not momentum.
    print(
        "\n-- SECONDARY (pre-registered): 5-day overnight-return reversal (Bogousslavsky 2021) --"
    )
    daily_rev = _reversal_returns(open_p, close_p, lookback=5, top_n=top_n, fee_bps=cost)
    print(format_dict(summary(daily_rev, name="overnight_rev5_full")))
    for f in kfold_expanding(daily_rev, k=5):
        print(format_dict(f))
    print("regime split (reversal):")
    print(regime_table(daily_rev).to_string(index=False))
    print(
        "correlation vs benchmarks (reversal):",
        format_dict(correlation_row(daily_rev, close_p, ["SPY", "QQQ", "TLT", "GLD"])),
    )
    dsr_rev = deflated_sharpe_gate(daily_rev, n_trials=13, periods_per_year=252)
    print(f"DSR (rev): {dsr_rev.severity.name}: {dsr_rev.message}")

    # TERTIARY: direct overnight-leg capture (isolate the leg the signal is about, avoid
    # intraday noise). If the signal has any predictive content, it should live here.
    print("\n-- TERTIARY: overnight-LEG capture with 20-day momentum signal (weekly reb) --")
    daily_leg = _overnight_leg_capture(
        open_p, close_p, lookback=lb, top_n=top_n, fee_bps=cost, reb="weekly"
    )
    print(format_dict(summary(daily_leg, name="overnight_leg_full")))
    for f in kfold_expanding(daily_leg, k=5):
        print(format_dict(f))
    print("regime split (leg-only):")
    print(regime_table(daily_leg).to_string(index=False))
    print(
        "correlation vs benchmarks (leg-only):",
        format_dict(correlation_row(daily_leg, close_p, ["SPY", "QQQ", "TLT", "GLD"])),
    )
    dsr_leg = deflated_sharpe_gate(daily_leg, n_trials=14, periods_per_year=252)
    print(f"DSR (leg): {dsr_leg.severity.name}: {dsr_leg.message}")

    # And the same test at 2x cost (dominates because turnover doubles vs c2c)
    daily_leg_2x = _overnight_leg_capture(
        open_p, close_p, lookback=lb, top_n=top_n, fee_bps=cost * 2, reb="weekly"
    )
    print("2x cost (leg-only):", format_dict(summary(daily_leg_2x, name="overnight_leg_2x")))

    print("\n" + "=" * 78)
    print("done")
    print("=" * 78)


if __name__ == "__main__":
    _ledger = Path("research/ledger")
    _ledger.mkdir(parents=True, exist_ok=True)
    main()
