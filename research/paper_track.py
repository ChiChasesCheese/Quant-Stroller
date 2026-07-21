"""PaperTrack — us_diversified: a committed, reproducible, forward-extending track record.

Thin wrapper over the reusable framework (``quant.papertrack``): the book itself is
:func:`quant.papertrack.books.us_diversified_book` (equal blend of two low-correlation
long-only sleeves — 60d low-vol + 12-1 momentum — monthly, on the committed baseline
replica), and :func:`quant.papertrack.run_track` does the whole job: replays it through
the FULL live path (``LiveEngine.tick`` → ``BrokerRouter`` → ``RiskManager`` →
``PaperBroker``), reconciles that realized stream against the vectorized expected stream,
and persists the track three-piece set (``equity.csv`` / ``target_<date>.csv`` /
``reconcile.txt``) under ``research/paper_track/us_diversified/``.

The replay is DETERMINISTIC from START to END, so re-running it every real trading day
regenerates the past identically and appends the new day. Data comes from the gitignored
baseline replica only (zero network — refresh it with ``ensure_remote_baseline()`` /
``uv run pytest -m baseline_data``, then bump END to extend the track forward).

    uv run --extra dev --extra backtest python research/paper_track.py
"""

from __future__ import annotations

from datetime import UTC, datetime

from quant.data.storage.csv_store import CsvBarStore
from quant.execution.protections import default_live_protections
from quant.papertrack import run_track
from quant.papertrack.books import us_diversified_book

START = datetime(2010, 1, 1, tzinfo=UTC)
# END sits inside the provisioned baseline replica so the replay never needs a fetch.
# Refreshing the replica + bumping this date is what extends the track forward.
END = datetime(2026, 6, 25, tzinfo=UTC)


def main() -> None:
    spec = us_diversified_book()
    # qs-jl1: this script IS the production entrypoint for this book (no separate
    # flow wrapper) — inject the same drawdown protection daily_flow's book path
    # now gets by default.
    res = run_track(spec, START, END, store=CsvBarStore(), manager=default_live_protections())

    m, rc = res.metrics, res.reconcile
    print(f"\n=== paper-track: {spec.name} (LiveEngine execution path) ===")
    print(
        f"  Sharpe {m.sharpe:.2f}  CAGR {m.cagr:+.2%}  MaxDD {m.max_drawdown:.2%}  "
        f"final ${res.equity.iloc[-1]:,.0f}"
    )
    print("\n=== reconcile: live execution path vs promoted backtest ===")
    print(f"  correlation     {rc.correlation:+.3f}")
    print(f"  tracking error  {rc.tracking_error:.2%} / yr")
    print(f"  mean drift      {rc.mean_drift:+.2%} / yr  (negative = execution path earns less)")
    print(
        f"  paper Sharpe    {rc.paper_sharpe:.2f}   live Sharpe {rc.live_sharpe:.2f}   "
        f"decay {rc.sharpe_decay:+.2f}"
    )
    print(f"  hit rate        {rc.hit_rate:.1%}")
    print(f"\nwrote the three-piece track set under {res.out_dir}")


if __name__ == "__main__":
    main()
