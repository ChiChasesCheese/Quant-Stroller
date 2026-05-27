"""Reproducible evidence for the 2026-05-27 equity stat-arb meta note.

Runs the two market-neutral directions that were evaluated on the reachable
US large-cap universe (see ``equity_universe.py``) and prints the numbers quoted
in ``research/meta/2026-05-27-equity-statarb-universe-bottleneck.md``:

  1. Cross-sectional short-horizon reversal (Lehmann/Jegadeesh 1990),
     dollar-neutral tercile long-short, parameter grid.
  2. Pairs / cointegration (Engle-Granger): ADF screen + half-life on the
     in-sample window, then a fixed-parameter IS/OOS spread-reversion backtest.

Both are reported net of 5 bps/side US costs, annualized at 252.

Run: ``uv run python research/equity_statarb_screen.py``  (uses cached parquets;
fetches from raw.githubusercontent.com on first run).
"""

from __future__ import annotations

from itertools import combinations

import numpy as np
import pandas as pd
from equity_universe import UNIVERSE, load_panel

PPY = 252
COST = 5.0 / 1e4  # 5 bps per side, US equity
IS_END = pd.Timestamp("2023-01-01", tz="UTC")


def perf(r: pd.Series) -> tuple[float, float, float]:
    """(annualized Sharpe, max drawdown %, CAGR %) of a daily return series."""
    r = r.dropna()
    if len(r) < 50 or r.std() == 0:
        return (float("nan"), float("nan"), float("nan"))
    sharpe = r.mean() / r.std() * np.sqrt(PPY)
    eq = (1 + r).cumprod()
    dd = (eq / eq.cummax() - 1).min()
    cagr = eq.iloc[-1] ** (PPY / len(r)) - 1
    return (round(sharpe, 2), round(dd * 100, 1), round(cagr * 100, 1))


# ----------------------------------------------------------------------------
# Direction 1: cross-sectional short-horizon reversal (dollar-neutral terciles)
# ----------------------------------------------------------------------------
def reversal_returns(
    close: pd.DataFrame, lookback: int, hold: int, frac: float = 0.33
) -> pd.Series:
    sig = close.pct_change(lookback, fill_method=None)
    n = close.shape[1]
    k = max(1, round(n * frac))
    ranks = sig.rank(axis=1, method="first")  # 1 = biggest loser
    longs = (ranks <= k).astype(float)  # buy recent losers
    shorts = (ranks >= n - k + 1).astype(float)  # sell recent winners
    w = (
        longs.div(longs.sum(axis=1), axis=0).fillna(0.0) * 0.5
        - shorts.div(shorts.sum(axis=1), axis=0).fillna(0.0) * 0.5
    )
    gate = np.arange(len(w)) % hold == 0
    w = w.where(pd.Series(gate, index=w.index), other=np.nan).ffill().fillna(0.0)
    w_exec = w.shift(1).fillna(0.0)  # decide at t-1, trade at t
    daily = close.pct_change(fill_method=None)
    gross = (w_exec * daily).sum(axis=1)
    turn = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    return (gross - turn * COST).dropna()


# ----------------------------------------------------------------------------
# Direction 2: Engle-Granger cointegration + spread-reversion pairs
# ----------------------------------------------------------------------------
def adf_tstat(x: np.ndarray, maxlag: int = 1) -> float:
    """t-stat on the lagged-level coefficient in an ADF regression with constant.

    More negative => stronger evidence of stationarity (mean reversion).
    """
    x = np.asarray(x, float)
    dx = np.diff(x)
    lvl = x[maxlag:-1]
    cols = [lvl, np.ones_like(lvl)]
    for i in range(1, maxlag + 1):
        cols.append(dx[maxlag - i : len(dx) - i])
    xm = np.column_stack(cols)
    yv = dx[maxlag:]
    beta, *_ = np.linalg.lstsq(xm, yv, rcond=None)
    resid = yv - xm @ beta
    s2 = resid @ resid / (len(yv) - xm.shape[1])
    se = np.sqrt(s2 * np.linalg.inv(xm.T @ xm)[0, 0])
    return float(beta[0] / se)


def half_life(spread: pd.Series) -> float:
    s = spread.dropna().to_numpy()
    ds = np.diff(s)
    lvl = s[:-1]
    b, *_ = np.linalg.lstsq(np.column_stack([lvl, np.ones_like(lvl)]), ds, rcond=None)
    k = -b[0]
    return float(np.log(2) / k) if k > 1e-6 else float("inf")


def coint_screen(logpx: dict[str, pd.Series]) -> list[tuple[str, str, float, float]]:
    out = []
    for a, b in combinations(UNIVERSE, 2):
        df = pd.concat([logpx[a], logpx[b]], axis=1, keys=["a", "b"]).dropna()
        df = df[df.index < IS_END]
        if len(df) < 300:
            continue
        beta, *_ = np.linalg.lstsq(
            np.column_stack([df["b"], np.ones(len(df))]), df["a"], rcond=None
        )
        resid = df["a"] - (beta[0] * df["b"] + beta[1])
        out.append((a, b, round(adf_tstat(resid.to_numpy()), 2), round(half_life(resid), 1)))
    out.sort(key=lambda r: r[2])
    return out


def pairs_returns(
    logpx: dict[str, pd.Series],
    a: str,
    b: str,
    win: int = 60,
    entry: float = 2.0,
    exit_z: float = 0.5,
) -> pd.Series:
    df = pd.concat([logpx[a], logpx[b]], axis=1, keys=["a", "b"]).dropna()
    cov = df["a"].rolling(win).cov(df["b"])
    var = df["b"].rolling(win).var()
    beta = cov / var
    spread = df["a"] - beta * df["b"]
    z = ((spread - spread.rolling(win).mean()) / spread.rolling(win).std()).shift(1)
    pos = pd.Series(np.nan, index=df.index)
    pos[z > entry] = -1.0  # spread rich -> short spread
    pos[z < -entry] = 1.0  # spread cheap -> long spread
    pos[z.abs() < exit_z] = 0.0
    pos = pos.ffill().fillna(0.0)
    wa, wb = pos * 0.5, -pos * 0.5
    gross = wa * df["a"].diff() + wb * df["b"].diff()
    turn = (wa.diff().abs() + wb.diff().abs()).fillna(0.0)
    return (gross - turn * COST).dropna()


def main() -> None:
    close = load_panel(start="2018-01-01")
    print(
        f"universe: {close.shape[1]} names, {close.shape[0]} bars, "
        f"{close.index.min().date()} -> {close.index.max().date()}\n"
    )

    print("== Direction 1: dollar-neutral cross-sectional short-horizon reversal ==")
    print("  (Sharpe, MaxDD%, CAGR%) net of 5bps/side")
    for lb in (3, 5, 10, 21):
        cells = "  ".join(f"h={h}:{perf(reversal_returns(close, lb, h))}" for h in (3, 5, 10))
        print(f"  lookback={lb:2d}  {cells}")

    print("\n== Direction 2: Engle-Granger cointegration screen (IS 2018-2022) ==")
    print("  ADF t (5% cointegration crit ~ -3.34; more negative=better), half-life days")
    logpx = {t: np.log(close[t]) for t in UNIVERSE}
    screen = coint_screen(logpx)
    for a, b, t, hl in screen[:8]:
        print(f"  {a:4s}/{b:4s}  ADF_t={t:6}  half_life={hl}")

    print("\n== Direction 2: fixed-param IS/OOS pairs (win=60, entry=2.0, exit=0.5) ==")
    econ = [("MSFT", "CRM"), ("ACN", "CRM"), ("AAPL", "MSFT"), ("ACN", "AAPL")]
    top = [(a, b) for a, b, *_ in screen[:4]]
    for a, b in dict.fromkeys(econ + top):  # de-dup, keep order
        r = pairs_returns(logpx, a, b)
        is_r = r[r.index < IS_END]
        oos_r = r[r.index >= IS_END]
        print(f"  {a:4s}/{b:4s}  IS={perf(is_r)}   OOS={perf(oos_r)}")


if __name__ == "__main__":
    main()
