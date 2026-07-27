"""sellvol_forward — the crypto sell-vol pod's paper-forward loop (qs-y1na, cob5-adjacent).

Why paper-forward and not a backtest: the tradable structure (short ATM straddle + delta
hedge, :mod:`quant.strategy.sell_vol`) is NOT the variance carry that was gated, and closing
that gap needs option-chain HISTORY we do not have — Deribit publishes only the current
chain, so ``scripts/deribit_chain_archive.py`` accumulates snapshots forward (cron, twice
daily). At ~4 snapshots/day it takes months to reach backtestable depth. Rather than wait
idle, this runs the real structure through the real paper broker from day one, so the
execution record — fills against actual quoted spreads, margin actually consumed, expiry
actually settled — starts accruing now. That record is what will eventually let the pod be
judged on what it *did*, not on what a variance proxy suggested it might do.

**Deterministic replay, not incremental state.** Every run rebuilds the book from the whole
accumulated snapshot set; there is no mutable position file to drift or corrupt. That is the
same write-model/read-model split the ledger uses (ADR-0004): the snapshots are the immutable
event log, this track is a derived projection, and re-running must reproduce it byte for
byte. The cost is re-simulating from the start each time, which at this data size is free.

Honest about what this is NOT: paper fills assume the quoted size is available at the quoted
price (no queue model — the snapshots carry no per-level depth), and the delta-hedge leg's
funding is not modelled (:class:`~quant.broker.paper_options.PaperOptionsBroker` documents
the same gap). So this measures *structure and spread cost*, not the full P&L of a live book.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import final

import pandas as pd

from quant.broker.paper_options import PaperOptionsBroker
from quant.core.symbols import Symbol
from quant.data.options.deribit_chain import DeribitOptionChainStore
from quant.strategy.sell_vol import select_straddle, straddle_orders


@final
@dataclass(frozen=True, slots=True)
class ForwardDay:
    """One replayed snapshot: what the book looked like and what it did."""

    day: str
    ts: datetime
    equity: float
    margin_used: float
    n_positions: int
    action: str  # "opened" | "held" | "no-trade: <reason>"
    settled: int = 0


@final
@dataclass(slots=True)
class ForwardTrack:
    """The derived paper-forward record. ``days`` is ordered; re-running rebuilds it."""

    currency: str
    days: list[ForwardDay] = field(default_factory=list)

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame([asdict(d) for d in self.days])

    @property
    def equity_curve(self) -> pd.Series:
        f = self.to_frame()
        if f.empty:
            return pd.Series(dtype=float)
        return pd.Series(f["equity"].to_numpy(), index=pd.DatetimeIndex(f["ts"]), name="equity")


def _quote_chain(broker: PaperOptionsBroker, chain: pd.DataFrame, ts: datetime) -> None:
    """Publish every quoted contract in the snapshot to the broker."""
    underlying = float(pd.to_numeric(chain["underlying_price"], errors="coerce").median())
    for _, row in chain.iterrows():
        bid, ask = float(row["bid"]), float(row["ask"])
        if bid <= 0 or ask <= 0:
            continue  # an unquoted contract is not tradable; do not invent a price
        broker.set_quote(
            Symbol.parse(f"crypto.option.{row['instrument']}"),
            bid=bid,
            ask=ask,
            underlying=underlying,
            ts=ts,
        )


def replay_forward(
    *,
    currency: str = "BTC",
    root: Path | str | None = None,
    cash: float = 100_000.0,
    target_dte: float = 7.0,
    contracts: float = 1.0,
    max_half_spread_pct: float = 0.10,
) -> ForwardTrack:
    """Replay every accumulated chain snapshot through the paper options broker.

    One straddle at a time: when the book is flat, open the nearest-ATM straddle at the target
    expiry; otherwise hold and let expiry settle it. Days where nothing is tradable are
    recorded with the REASON rather than skipped — a track that silently omits its no-trade
    days would read as continuous participation."""
    store = DeribitOptionChainStore(root=root)
    track = ForwardTrack(currency=currency)
    if not store.available(currency):
        return track

    broker = PaperOptionsBroker(initial_cash=cash)
    for day in store.days(currency):
        chain = store.read_day(currency, day)
        if chain.empty:
            track.days.append(
                ForwardDay(
                    day,
                    datetime.fromisoformat(day).replace(tzinfo=UTC),
                    cash,
                    0.0,
                    0,
                    "no-trade: empty snapshot",
                )
            )
            continue
        ts = pd.to_datetime(chain["ts"].iloc[0], utc=True).to_pydatetime()

        settlements = broker.set_time(ts)  # expiry settles before anything else acts
        _quote_chain(broker, chain, ts)

        positions = broker.positions()
        if positions:
            action = "held"
        else:
            sel = select_straddle(
                chain,
                now=ts,
                target_dte=target_dte,
                contracts=contracts,
                max_half_spread_pct=max_half_spread_pct,
            )
            if sel is None:
                action = "no-trade: nothing tradable at target expiry"
            else:
                for order in straddle_orders(sel, client_prefix=f"sv-{day}"):
                    if order.symbol.kind != "option":
                        continue  # the perp hedge leg is routed elsewhere (not this broker)
                    broker.submit(order)
                action = f"opened {sel.call.strike:.0f} {sel.dte:.1f}d"
                positions = broker.positions()

        account = broker.account()
        track.days.append(
            ForwardDay(
                day=day,
                ts=ts,
                equity=float(account.equity),
                margin_used=float(broker.margin_used()),
                n_positions=len(positions),
                action=action,
                settled=len(settlements),
            )
        )
    return track


#: Where the forward track lives. Outside any git worktree, same reasoning as the canonical
#: ledger (ADR-0009): one record per machine, shared by every worktree, and `git clean` on a
#: CI checkout cannot delete it. Override with ``$QUANT_PAPERTRACK``.
TRACK_ENV = "QUANT_PAPERTRACK"
DEFAULT_TRACK_ROOT = Path.home() / ".quant" / "papertrack"


def track_root(root: Path | str | None = None) -> Path:
    """Resolve the forward-track store: explicit arg, else ``$QUANT_PAPERTRACK``, else default."""
    if root is not None:
        return Path(root)
    env = os.environ.get(TRACK_ENV)
    return Path(env).expanduser() if env else DEFAULT_TRACK_ROOT


def persist_track(track: ForwardTrack, *, root: Path | str | None = None, name: str) -> Path:
    """Write the track as one parquet, atomically. Returns the file path.

    Rewriting is the point, not a hazard: the track is a DERIVED projection of the immutable
    snapshot log, so a re-run reproduces every earlier row and appends the new ones. The
    atomic replace means a reader (a dashboard, the next cron tick) never sees a half file —
    the same discipline the ledger's per-run writes use."""
    out_dir = track_root(root)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{name}.parquet"
    frame = track.to_frame()
    if frame.empty:
        return path
    tmp = out_dir / f".{name}.{os.getpid()}.tmp"
    frame.to_parquet(tmp, index=False)
    os.replace(tmp, path)
    return path


def load_track(name: str, *, root: Path | str | None = None) -> pd.DataFrame:
    """Read a persisted forward track; empty frame when it does not exist yet."""
    path = track_root(root) / f"{name}.parquet"
    return pd.read_parquet(path) if path.exists() else pd.DataFrame()
