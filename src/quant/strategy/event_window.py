"""event_window — drive a batch strategy bar-by-bar, and PROVE the two paths agree (qs-lve.13).

The v0.6 event-driven rewrite rests on one promise: **the strategy that trades live is the
strategy that was gated**. Breaking it is silent — nothing errors, the backtest simply stops
describing the book that is trading.

The obvious adapter is to keep a rolling window of recent bars and re-run the wrapped
strategy's own ``signals()`` on each new bar. That is exactly what :class:`EventWindowStrategy`
does, and it is correct **only for a strategy whose output depends on no more than ``window``
bars of history**. Many real strategies are not: ``BBReversion`` carries a long/flat state
forward with ``ffill`` and counts held bars for its ``max_hold`` time-stop, so its answer at
bar *k* can depend on an entry 80 bars earlier. A 50-bar window cannot reproduce that, and the
live path would quietly trade something else.

So this module does **not** promise parity — it lets you *prove or disprove* it for a specific
(strategy, window) pair on real bars, before anything goes live: :func:`verify_parity` replays
both paths and reports the first bar where they disagree. A strategy that fails verification
is not "broken"; it is telling you it needs a larger window or a genuine incremental
``on_bar``. Converting a silent production divergence into a loud pre-deployment failure is
the entire point.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import final

import pandas as pd

from quant.strategy.base import Signal, Strategy


class EventWindowStrategy(Strategy):
    """Drive a batch :class:`Strategy` one bar at a time over a bounded rolling window.

    Until ``window`` bars have arrived, :meth:`on_bar` returns ``None`` — **no answer is
    honest, a wrong answer is not**, and a live engine that receives ``None`` does not trade
    that bar. Parity with the batch path holds only if the wrapped strategy's output depends
    on at most ``window`` bars; run :func:`verify_parity` to find out rather than assume."""

    def __init__(self, inner: Strategy, *, window: int) -> None:
        if window < 1:
            raise ValueError(f"window must be >= 1, got {window}")
        self.inner = inner
        self.window = int(window)
        self.name = getattr(inner, "name", inner.__class__.__name__)
        self._buf: deque[pd.Series] = deque(maxlen=self.window)

    @property
    def buffer(self) -> deque[pd.Series]:
        """The bounded ring of recent bars — bounded because a live process runs for months."""
        return self._buf

    def signals(self, bars: pd.DataFrame) -> Signal:
        """The batch path is the wrapped strategy's, untouched — that is the point."""
        return self.inner.signals(bars)

    def on_bar(self, bar: pd.Series) -> Signal | None:
        self._buf.append(bar)
        if len(self._buf) < self.window:
            return None
        out = self.inner.signals(pd.DataFrame(list(self._buf)))
        return Signal(
            long_entries=out.long_entries.iloc[-1:],
            long_exits=out.long_exits.iloc[-1:],
            short_entries=(out.short_entries.iloc[-1:] if out.short_entries is not None else None),
            short_exits=(out.short_exits.iloc[-1:] if out.short_exits is not None else None),
        )


@final
@dataclass(frozen=True, slots=True)
class ParityReport:
    """Whether the event path reproduces the batch path, and where it first does not."""

    agreed: bool
    n_compared: int
    n_signals: int  # how many TRUE entries/exits the batch path fired — a run with none
    #: proves nothing, so this is reported rather than left for the reader to assume
    first_divergence: int | None = None
    detail: str = ""

    @property
    def informative(self) -> bool:
        """True when the batch path actually fired something, so agreement means something."""
        return self.n_signals > 0


def verify_parity(inner: Strategy, bars: pd.DataFrame, *, window: int) -> ParityReport:
    """Replay ``bars`` through both paths and report whether they agree, and where not.

    Run this before a strategy goes live. Disagreement is not a bug in this function — it is
    the strategy telling you that its memory is longer than ``window``, which in production
    would have shown up as a book that silently drifts from its backtest."""
    batch = inner.signals(bars)
    n_signals = int(batch.long_entries.sum()) + int(batch.long_exits.sum())
    live = EventWindowStrategy(inner.__class__(**getattr(inner, "params", {})), window=window)
    compared = 0
    for k in range(len(bars)):
        emitted = live.on_bar(bars.iloc[k])
        if emitted is None:
            continue
        compared += 1
        for field in ("long_entries", "long_exits"):
            got = bool(getattr(emitted, field).iloc[-1])
            want = bool(getattr(batch, field).iloc[k])
            if got != want:
                return ParityReport(
                    agreed=False,
                    n_compared=compared,
                    n_signals=n_signals,
                    first_divergence=k,
                    detail=(
                        f"{field} diverged at bar {k}: event={got} batch={want}. The strategy's "
                        f"memory exceeds window={window} (path-dependent state such as a "
                        f"carried position or a hold-timer), so the live path cannot reproduce "
                        f"the gated one. Widen the window or implement a real incremental "
                        f"on_bar."
                    ),
                )
    return ParityReport(agreed=True, n_compared=compared, n_signals=n_signals)
