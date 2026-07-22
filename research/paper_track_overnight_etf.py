"""PaperTrack — overnight_etf: the ledger's one PASS alpha, on the real execution loop.

The promoted configuration is ``overnight_anom_ts_etf_w40_c0`` (Sharpe +1.17, the only
PASS in the family): hold SPY/QQQ/IWM/DIA overnight (buy at close, sell at the next
open), gated per-name on trailing 40d overnight momentum. The ``c0`` in the exp_id is
the point of this track — the anomaly only PASSed at zero cost, so the honest question
is exactly what the execution loop charges for the close→open round trip. The framework
runs TWO mark points per bar (open + close are first-class ticks), pays PaperBroker
slippage on every fill, and reconciles against the vectorized stream at the measured
*aggressive* cost scenario (mega-liquid ETFs, propshop-size clips).

Data note (the reason this script has its own loader): the baseline replica stores
``close := adjusted_close`` but keeps ``open`` as the raw as-traded print (repo-wide
convention — only the close basis is adjusted). Mixing bases inside a close→open return
fabricates the cumulative dividend factor as fake overnight P&L (QQQ 2004: raw open
36.66 vs adjusted close 30.69 ⇒ a phantom +19%/night). So this book derives a
basis-consistent adjusted open per bar, ``open * adjusted_close / close`` (both closes
from EODHD), and caches the resulting mark panel under ``research/data_cache/`` —
after the one-time provision the replay is offline and deterministic; delete or extend
the cache to refresh, then bump END to extend the track forward.

    uv run --extra dev --extra backtest python research/paper_track_overnight_etf.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.sources.eodhd_eod_src import EODHDEODSource
from quant.execution.protections import default_live_protections
from quant.papertrack import run_track
from quant.papertrack.books import OVERNIGHT_ETF_SYMS, overnight_etf_book

START = datetime(2004, 1, 1, tzinfo=UTC)
# END sits inside the provisioned marks cache (bump + refresh to extend the track).
END = datetime(2026, 7, 13, tzinfo=UTC)
MARKS_CACHE = Path("research/data_cache/overnight_etf_marks.csv")


def overnight_marks_panel() -> dict[str, pd.DataFrame]:
    """(open, close) mark panels on ONE adjusted basis, cache-first.

    Cache hit = zero network. On a miss (or a cache that ends before END) both close
    bases are fetched from EODHD and the adjusted open is derived per bar; an empty
    key fails loud rather than silently mixing bases."""
    if MARKS_CACHE.exists():
        cached = pd.read_csv(MARKS_CACHE, parse_dates=["ts"])
        if cached["ts"].max() >= pd.Timestamp(END):
            return _pivot(cached)

    raw_src = EODHDEODSource(adjusted=False)
    adj_src = EODHDEODSource(adjusted=True)
    frames: list[pd.DataFrame] = []
    for code in OVERNIGHT_ETF_SYMS:
        sym = Symbol.parse(f"us.stock.{code}")
        raw = raw_src.fetch_bars(sym, START, END)
        adj = adj_src.fetch_bars(sym, START, END)
        if raw.empty or adj.empty:
            raise RuntimeError(
                f"no EODHD bars for {sym} — provisioning the overnight marks cache "
                "needs EODHD_API_KEY (one-time; afterwards the replay is offline)"
            )
        m = raw.merge(adj[["ts", "close"]].rename(columns={"close": "close_adj"}), on="ts")
        frames.append(
            pd.DataFrame(
                {
                    "ts": m["ts"],
                    "symbol": code,
                    # re-anchor the raw open onto the adjusted-close basis
                    "open": m["open"] * m["close_adj"] / m["close"],
                    "close": m["close_adj"],
                }
            )
        )
    long = pd.concat(frames, ignore_index=True).sort_values(["ts", "symbol"])
    MARKS_CACHE.parent.mkdir(parents=True, exist_ok=True)
    long.to_csv(MARKS_CACHE, index=False)
    # read back through the same CSV path: read_csv's float parser is 1-ulp lossy,
    # so this makes the provisioning run byte-identical to every later cached run
    return _pivot(pd.read_csv(MARKS_CACHE, parse_dates=["ts"]))


def _pivot(long: pd.DataFrame) -> dict[str, pd.DataFrame]:
    long = long[(long["ts"] >= pd.Timestamp(START)) & (long["ts"] <= pd.Timestamp(END))]
    out = {
        field: long.pivot(index="ts", columns="symbol", values=field).sort_index()
        for field in ("open", "close")
    }
    # a bar is usable only when every name has both marks (basket accounting)
    common = out["open"].dropna().index.intersection(out["close"].dropna().index)
    return {field: df.loc[common] for field, df in out.items()}


def main() -> None:
    spec = overnight_etf_book()  # promoted: window=40 overnight momentum, gross 0.95
    # qs-jl1: production entrypoint (no separate flow wrapper) — same protection
    # default daily_flow's book path now injects.
    res = run_track(spec, panel=overnight_marks_panel(), manager=default_live_protections())

    m, rc = res.metrics, res.reconcile
    print(f"\n=== paper-track: {spec.name} (close→open holds, {res.periods_per_year} marks/yr) ===")
    print(
        f"  Sharpe {m.sharpe:.2f}  CAGR {m.cagr:+.2%}  MaxDD {m.max_drawdown:.2%}  "
        f"final ${res.equity.iloc[-1]:,.0f}"
    )
    print("\n=== reconcile: live execution path vs promoted (aggressive-cost) stream ===")
    print(f"  correlation     {rc.correlation:+.3f}")
    print(f"  tracking error  {rc.tracking_error:.2%} / yr")
    print(f"  mean drift      {rc.mean_drift:+.2%} / yr  (the cost the c0 promotion never saw)")
    print(
        f"  paper Sharpe    {rc.paper_sharpe:.2f}   live Sharpe {rc.live_sharpe:.2f}   "
        f"decay {rc.sharpe_decay:+.2f}"
    )
    print(f"  hit rate        {rc.hit_rate:.1%}")
    print(f"\nwrote the three-piece track set under {res.out_dir}")


if __name__ == "__main__":
    main()
