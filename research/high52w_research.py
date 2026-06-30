"""Does the 52-week-high momentum anomaly (George & Hwang 2004) survive honest validation?

Mechanism (an anchoring bias): a stock's *proximity to its 52-week high* — close / trailing
252-day max close, in [0, 1] — predicts the cross-section of returns better than ordinary past
return. Stocks sitting near their high keep winning. We build the long-short proximity book on
the committed ``market_data/`` US-equity baseline (no network), put it through the framework's
honest-validation battery, and compare it head-to-head against plain 12-1 momentum.

    uv run python -m research.high52w_research

Strictly causal: every signal is formed through t-1 and earns return t (``.shift(1)``).
An honest REJECT is a valid outcome — we do not tune toward a PASS.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.splits import combinatorial_purged_split, reconstruct_cpcv_paths
from quant.experiment.stats import HonestyReport, honesty_report

START = pd.Timestamp("2008-01-01", tz="UTC")
END = pd.Timestamp("2022-12-31", tz="UTC")
PPY = 252  # US daily trading calendar
N_TRIALS = 10  # multiple-testing count for the Harvey-Liu haircut

# ~25 liquid large-caps committed under market_data/us/stock/
UNIVERSE = [
    "AAPL", "ABT", "ACN", "ADBE", "AMGN", "AXP", "BA", "BAC", "BLK", "C",
    "CAT", "CL", "CMCSA", "COP", "COST", "CSCO", "CVX", "DE", "DHR", "DIS",
    "GILD", "GS", "HD", "IBM", "JNJ", "MCD", "MSFT", "ORCL", "PG", "TXN",
]


def _close_panel(symbols: list[str]) -> pd.DataFrame:
    """Mirror research/citadel_book_e2e.py: cache-first committed closes, UTC-indexed."""
    store = CsvBarStore()
    cols: dict[str, pd.Series] = {}
    for s in symbols:
        df = store.read_bars(Symbol.parse(f"us.stock.{s}"), "1d", START, END)
        if not df.empty:
            cols[s] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index().dropna(how="all")


def _tercile_long_short(score: pd.DataFrame, rets: pd.DataFrame) -> pd.Series:
    """Cross-sectional dollar-neutral book: long top tercile of ``score``, short bottom.

    Weights are demeaned and scaled to gross 1 each day, then lagged one day (signal formed
    through t-1 earns t). Days with too few names to form terciles contribute nothing.
    """
    ranks = score.rank(axis=1, pct=True)
    n = score.notna().sum(axis=1)
    longs = (ranks >= 2.0 / 3.0).astype(float)
    shorts = (ranks <= 1.0 / 3.0).astype(float)
    w = longs - shorts
    w = w.where(n >= 3, other=np.nan)  # need >=3 names for a real tercile split
    w = w.sub(w.mean(axis=1), axis=0)  # demean -> dollar neutral
    gross = w.abs().sum(axis=1)
    w = w.div(gross.where(gross > 0), axis=0).fillna(0.0)
    return (w.shift(1) * rets).sum(axis=1, min_count=1)


def high52w_signal(close: pd.DataFrame) -> pd.DataFrame:
    """Proximity to the trailing 252-day high, in (0, 1]. Higher = nearer the 52w high."""
    high = close.rolling(252, min_periods=252).max()
    return close / high


def momentum_signal(close: pd.DataFrame) -> pd.DataFrame:
    """Ordinary 12-1 momentum: trailing 12-month return, skipping the most recent month."""
    rets = close.pct_change(fill_method=None)
    cum = (1.0 + rets).rolling(231, min_periods=231).apply(lambda x: x.prod() - 1.0, raw=True)
    return cum.shift(21)  # skip the most recent ~month


def _sharpe(r: pd.Series) -> float:
    r = r.dropna()
    sd = float(r.std(ddof=1))
    if len(r) < 2 or sd <= 0.0:
        return float("nan")
    return float(r.mean()) / sd * np.sqrt(PPY)


def _print_honesty(name: str, rep: HonestyReport) -> None:
    print(f"\n[{name}] honest-validation battery (n_trials={N_TRIALS})")
    print(f"  observations        : {rep.n_obs} days ({rep.observed_years:.1f}y)")
    print(f"  naive Sharpe        : {rep.naive_sharpe:+.3f}")
    print(f"  Lo Sharpe (autocorr): {rep.lo_sharpe:+.3f}")
    print(f"  PSR  P(SR>0)        : {rep.psr:.3f}   (bar 0.95)")
    print(f"  MinTRL required     : {rep.required_years:6.1f}y  vs observed {rep.observed_years:.1f}y")
    print(f"  Harvey-Liu haircut  : {rep.haircut_ratio:.1%} cut -> surviving SR {rep.surviving_sharpe:+.3f}")
    print(f"  significant?        : {rep.significant}")


def _cpcv_path_sharpes(strat: pd.Series) -> dict[str, float]:
    """CPCV OOS-Sharpe distribution for a causal strategy return stream.

    The book is formed causally (no fit), so each split's OOS piece is just the strategy's
    return over that split's purged test dates. ``reconstruct_cpcv_paths`` stitches the
    C(N-1,k-1) full-timeline paths — but for a causal book every path covers the same dates
    with the same per-day returns, so the *reconstructed-path* Sharpe spread is ~0 by
    construction (there is no fit to overfit). The honest source of OOS variation is the
    per-test-block Sharpe: each of the C(6,2)=15 purged test windows is a different sub-period,
    so its Sharpe spread is the real "does the edge hold out of sample, in every regime?"
    distribution. We report both.
    """
    idx = pd.DatetimeIndex(strat.dropna().index)
    splits = combinatorial_purged_split(idx, n_groups=6, n_test_groups=2, embargo=10)
    oos_by_split = [strat.reindex(s.test) for s in splits]

    paths = reconstruct_cpcv_paths(idx, splits, oos_by_split)
    psr = np.array([_sharpe(p) for p in paths], dtype=float)
    psr = psr[~np.isnan(psr)]

    block = np.array([_sharpe(o) for o in oos_by_split], dtype=float)
    block = block[~np.isnan(block)]

    return {
        "n_paths": float(len(psr)),
        "path_mean": float(np.mean(psr)),
        "path_std": float(np.std(psr, ddof=1)) if len(psr) > 1 else 0.0,
        "path_min": float(np.min(psr)),
        "n_blocks": float(len(block)),
        "mean": float(np.mean(block)),
        "std": float(np.std(block, ddof=1)) if len(block) > 1 else 0.0,
        "min": float(np.min(block)),
        "max": float(np.max(block)),
    }


def main() -> None:
    close = _close_panel(UNIVERSE)
    print(
        f"loaded {close.shape[1]} symbols, {close.shape[0]} days "
        f"({close.index[0].date()} -> {close.index[-1].date()})"
    )
    rets = close.pct_change(fill_method=None)

    books = {
        "52w-high": _tercile_long_short(high52w_signal(close), rets),
        "momentum-12-1": _tercile_long_short(momentum_signal(close), rets),
    }

    reports = {}
    cpcv = {}
    for name, r in books.items():
        rep = honesty_report(r, n_trials=N_TRIALS, periods_per_year=PPY)
        reports[name] = rep
        _print_honesty(name, rep)
        c = _cpcv_path_sharpes(r)
        cpcv[name] = c
        print(
            f"  CPCV reconstructed paths ({int(c['n_paths'])}): Sharpe mean {c['path_mean']:+.3f}  "
            f"std {c['path_std']:.3f} (~0: causal book, nothing to overfit)"
        )
        print(
            f"  CPCV test-block OOS ({int(c['n_blocks'])} windows): Sharpe mean {c['mean']:+.3f}  "
            f"std {c['std']:.3f}  min {c['min']:+.3f}  max {c['max']:+.3f}"
        )

    h, m = reports["52w-high"], reports["momentum-12-1"]
    print("\n" + "=" * 70)
    print("HEAD-TO-HEAD  52w-high  vs  plain 12-1 momentum")
    print(f"  naive Sharpe      : {h.naive_sharpe:+.3f}   vs {m.naive_sharpe:+.3f}")
    print(f"  Lo Sharpe         : {h.lo_sharpe:+.3f}   vs {m.lo_sharpe:+.3f}")
    print(f"  PSR               : {h.psr:.3f}   vs {m.psr:.3f}")
    print(f"  surviving SR      : {h.surviving_sharpe:+.3f}   vs {m.surviving_sharpe:+.3f}")
    print(f"  CPCV OOS-SR mean  : {cpcv['52w-high']['mean']:+.3f}   vs {cpcv['momentum-12-1']['mean']:+.3f}")
    beats = h.naive_sharpe > m.naive_sharpe
    print(f"  -> 52w-high beats plain momentum? {beats}")

    print("\n" + "=" * 70)
    verdict = "PASS" if h.significant else "REJECT"
    print(f"VERDICT (52-week-high anomaly): {verdict}")
    if h.significant:
        print("  Clears PSR>=0.95 AND survives the Harvey-Liu haircut at 10 trials.")
    else:
        why = []
        if h.psr < 0.95:
            why.append(f"PSR {h.psr:.2f} < 0.95")
        if h.surviving_sharpe <= 0.0:
            why.append("Sharpe fully haircut at 10 trials")
        if h.required_years > h.observed_years:
            why.append(f"MinTRL {h.required_years:.0f}y > observed {h.observed_years:.0f}y")
        print("  Fails honest validation: " + "; ".join(why) + ".")
        print("  An honest REJECT — the anomaly is not robust on this committed baseline.")


if __name__ == "__main__":
    main()
