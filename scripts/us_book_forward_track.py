#!/usr/bin/env python
"""Forward paper track for the ``us_diversified`` book, fed by Interactive Brokers.

**Forward, not a replay.** Tonight's dry-run work validated the chain by replaying history;
this accumulates genuinely new days. Each run pulls bars up to today, merges them into a
persisted panel, replays the whole book on it and writes the track. The replay is deterministic
given the panel, so re-running a day is idempotent -- the forward-ness comes from the panel
growing, not from the replay being incremental.

Two constraints this script has to respect rather than paper over:

* **IBKR allows one session per username.** The gateway is started before the pull and stopped
  after, so a scheduled run holds the account for minutes rather than owning it all day. If you
  are logged into IBKR elsewhere when this fires, ``EXISTING_SESSION_DETECTED_ACTION=primary``
  means this run takes the session -- that is deliberate, and the window is short.
* **IB paces historical requests** (~60 / 10 min) and stops answering rather than erroring past
  the limit. ``IBSource`` spaces its own requests and raises ``IBPacingSuspectedError`` on a run
  of empty responses, so a throttled pull fails loudly instead of writing a hole into the panel.

Usage::

    scripts/us_book_forward_track.py                    # pull, replay, persist
    scripts/us_book_forward_track.py --no-gateway       # gateway already running
    scripts/us_book_forward_track.py --lookback-days 5  # incremental pull only
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
DEFAULT_PANEL = Path.home() / ".quant" / "papertrack" / "us_diversified_panel.parquet"
DEFAULT_TRACK = Path.home() / ".quant" / "papertrack"
#: Enough history for the book's 12-1 momentum (252+21 bars) plus slack, on a first run.
FIRST_PULL_DAYS = 900


def _gateway(action: str) -> None:
    subprocess.run([str(REPO / "scripts" / "ib_gateway.sh"), action, "paper"], check=action == "up")


def _pull(universe: tuple[str, ...], start: datetime, end: datetime) -> pd.DataFrame:
    """Daily closes for the whole universe in ONE IB request.

    ``request_bars`` takes a list of instrument ids, so a universe is one call -- which is both
    the documented shape and what keeps IB's pacing limit (~60 requests / 10 min) out of reach.
    Per-symbol looping is how a pull earns a violation, and IB answers a violation with silence
    rather than an error."""
    from quant.data.sources.ib_source import fetch_ib_close_panel

    panel = fetch_ib_close_panel(universe, start=start, end=end)
    if panel.empty:
        print("  IB returned nothing for the whole universe", file=sys.stderr)
    else:
        print(
            f"  {len(panel.columns)}/{len(universe)} syms · {len(panel)} bars · "
            f"{panel.index.min().date()} -> {panel.index.max().date()}"
        )
    return panel


def _merge(panel_path: Path, fresh: pd.DataFrame) -> pd.DataFrame:
    """New bars win on overlap: a late correction from IB should replace what we stored, and
    an unchanged bar is a no-op either way."""
    if panel_path.exists():
        old = pd.read_parquet(panel_path)
        merged = fresh.combine_first(old) if not fresh.empty else old
        merged = merged.loc[~merged.index.duplicated(keep="last")].sort_index()
    else:
        merged = fresh
    panel_path.parent.mkdir(parents=True, exist_ok=True)
    merged.to_parquet(panel_path)
    return merged


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", type=Path, default=DEFAULT_PANEL)
    ap.add_argument("--track-root", type=Path, default=DEFAULT_TRACK)
    ap.add_argument("--lookback-days", type=int, default=0, help="0 = auto (900 on first run)")
    ap.add_argument("--no-gateway", action="store_true", help="assume the gateway is up")
    args = ap.parse_args()

    from quant.papertrack import run_track
    from quant.papertrack.books import US_DIVERSIFIED_SYMS, us_diversified_book

    end = datetime.now(UTC)
    days = args.lookback_days or (30 if args.panel.exists() else FIRST_PULL_DAYS)
    start = end - timedelta(days=days)
    print(f"pull {len(US_DIVERSIFIED_SYMS)} syms · {start.date()} -> {end.date()}")

    if not args.no_gateway:
        _gateway("up")
    try:
        fresh = _pull(US_DIVERSIFIED_SYMS, start, end)
    finally:
        if not args.no_gateway:
            _gateway("down")

    panel = _merge(args.panel, fresh)
    if panel.empty:
        print("panel empty — nothing to replay", file=sys.stderr)
        return 1
    # A name IB gave us nothing for must not silently become a zero-weight hole in the book.
    have = tuple(c for c in US_DIVERSIFIED_SYMS if c in panel.columns)
    if len(have) < len(US_DIVERSIFIED_SYMS):
        print(f"WARN missing {sorted(set(US_DIVERSIFIED_SYMS) - set(have))}", file=sys.stderr)

    spec = us_diversified_book(universe=have)
    res = run_track(spec, panel={"close": panel[list(have)]}, out_root=args.track_root)

    d = res.drift
    print(f"\n{spec.name}: {len(panel)} bars · {panel.index[0].date()} -> {panel.index[-1].date()}")
    print(
        f"  equity {res.equity.iloc[-1]:,.2f}  Sharpe {res.metrics.sharpe:+.3f}  "
        f"CAGR {res.metrics.cagr:+.2%}  MaxDD {res.metrics.max_drawdown:.2%}"
    )
    print(
        f"  gap(live-paper) {res.reconcile.mean_drift:+.5f}  "
        f"tracking-err {res.reconcile.tracking_error:.5f}"
    )
    if d is not None:
        print(
            f"  归因 delay={d.delay:+.5f} trading={d.trading:+.5f} "
            f"unfilled={d.unfilled:+.5f} residual={d.residual:+.5f} → {d.dominant_cause}"
        )
    print(f"  written: {res.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
