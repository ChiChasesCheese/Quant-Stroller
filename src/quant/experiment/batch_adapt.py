"""batch_adapt — screen_pool survivors → dual-gate Candidates for run_batch (qs-7mm6).

Deepens the seam between the research-only funnel (:func:`~quant.experiment.screen.screen_pool`)
and the dual-gate harness (:func:`~quant.experiment.battery.run_batch`). Callers cross one small
interface; ``charge_batch`` / ``promote`` / ``Confirmed`` stay behind it.

Glossary: ``confirmed`` (both gates) ≠ ``deployable`` (+ incubation). No ``DryRunReady`` seal.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

import pandas as pd

from quant.backtest.engine import SignalFn
from quant.experiment.battery import BatchReport, HonestTrials, run_batch
from quant.experiment.ledger import STACKS
from quant.experiment.promotion import BookCandidate, Candidate
from quant.experiment.screen import ScreenReport, ScreenResult
from quant.strategy.base import Signal, Strategy


class _HoldOpen(Strategy):
    """Minimal execution-gate placeholder: enter once, never exit.

    Dual-gate research uses ``signal_fn`` / weights; Nautilus still needs a ``Strategy``.
    Callers may replace this via ``strategy=`` when they have a real entry/exit model.
    """

    name = "hold_open"

    def signals(self, bars: pd.DataFrame) -> Signal:
        entries = pd.Series(False, index=bars.index)
        if len(entries) > 1:
            entries.iloc[1] = True
        return Signal(long_entries=entries, long_exits=pd.Series(False, index=bars.index))


def candidate_content_id(*, family: str, name: str, stack: str = "alpha") -> str:
    """Stable id for an adapted survivor — same inputs always yield the same string.

    Mirrors :meth:`quant.alpha.spec.AlphaDef.content_id` so re-adapting a screen report
    (or re-running the dual-gate leg) is ledger-idempotent under the same family/name/stack.
    ``promote`` stamps ``exp_id = {family}_{name}_research``; this helper is the adapter's
    explicit content key for callers that want a hash-stable id before promote.
    """
    if stack not in STACKS:
        raise ValueError(f"stack must be one of {STACKS}, got {stack!r}")
    slug = re.sub(r"[^a-z0-9]+", "_", family.lower()).strip("_")[:24] or "fam"
    payload = f"{family}|{name}|{stack}"
    digest = hashlib.sha1(payload.encode()).hexdigest()[:8]
    return f"bat_{slug}_{digest}"


def _weight_signal(weights: pd.DataFrame) -> SignalFn:
    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        w = weights
        if isinstance(w.index, pd.DatetimeIndex) and isinstance(close.index, pd.DatetimeIndex):
            if w.index.tz is None and close.index.tz is not None:
                w = w.tz_localize(close.index.tz)
            elif w.index.tz is not None and close.index.tz is None:
                w = w.tz_localize(None)
        return w.reindex(index=close.index, columns=close.columns).fillna(0.0)

    return signal


def _bars_from_close(close: pd.DataFrame, code: str) -> pd.DataFrame:
    s = close[code]
    return pd.DataFrame(
        {
            "ts": s.index,
            "open": s.to_numpy(),
            "high": s.to_numpy(),
            "low": s.to_numpy(),
            "close": s.to_numpy(),
            "volume": 1e6,
        }
    )


def _require_weights(
    passed: list[ScreenResult], weights_by_name: dict[str, pd.DataFrame] | None
) -> dict[str, pd.DataFrame]:
    if weights_by_name is None:
        raise ValueError(
            "weights_by_name is required when ScreenReport has PASS survivors "
            "(map survivor name → weight panel for the dual-gate signal_fn)"
        )
    missing = [r.name for r in passed if r.name not in weights_by_name]
    if missing:
        raise KeyError(f"weights_by_name missing survivors: {missing}")
    return weights_by_name


def survivors_to_candidates(
    report: ScreenReport,
    *,
    family: str,
    stack: str = "alpha",
    weights_by_name: dict[str, pd.DataFrame] | None = None,
    bundle: dict[str, pd.DataFrame] | None = None,
    bars: pd.DataFrame | None = None,
    bars_by_code: dict[str, pd.DataFrame] | None = None,
    symbol: str | None = None,
    market: str | None = None,
    strategy: Strategy | None = None,
) -> list[Candidate]:
    """Map ``screen_pool`` PASS survivors to promote :class:`Candidate`s (dual-gate entry).

    Empty ``report.passed`` → ``[]`` (no material required). Non-empty requires
    ``weights_by_name`` + ``bundle`` so each survivor carries the same idea the research
    gate already cleared. ``stack="book"`` yields :class:`BookCandidate`; otherwise a
    single-symbol :class:`Candidate`.
    """
    if stack not in STACKS:
        raise ValueError(f"stack must be one of {STACKS}, got {stack!r}")

    passed = report.passed
    if not passed:
        return []

    weights_by_name = _require_weights(passed, weights_by_name)
    if bundle is None or "close" not in bundle:
        raise ValueError("bundle with 'close' is required when adapting PASS survivors")

    close = bundle["close"]
    strat = strategy if strategy is not None else _HoldOpen()
    mkt = market if market is not None else report.market
    out: list[Candidate] = []

    for row in passed:
        w = weights_by_name[row.name]
        sig = _weight_signal(w)

        if stack == "book":
            bbc = bars_by_code
            if bbc is None:
                bbc = {str(c): _bars_from_close(close, str(c)) for c in close.columns}
            first = next(iter(bbc))
            out.append(
                BookCandidate(
                    name=row.name,
                    signal_fn=sig,
                    strategy=strat,
                    bundle=bundle,
                    bars=bbc[first],
                    symbol=symbol or f"{mkt}.{first}",
                    weights=w.reindex(index=close.index, columns=close.columns).fillna(0.0),
                    bars_by_code=bbc,
                    market=mkt,
                )
            )
        else:
            code = symbol.split(".")[-1] if symbol and "." in symbol else str(close.columns[0])
            if code not in close.columns:
                code = str(close.columns[0])
            single_bars = bars if bars is not None else _bars_from_close(close, code)
            out.append(
                Candidate(
                    name=row.name,
                    signal_fn=sig,
                    strategy=strat,
                    bundle=bundle,
                    bars=single_bars,
                    symbol=symbol or f"{mkt}.{code}",
                )
            )
    return out


def screen_then_batch(
    report: ScreenReport,
    *,
    family: str,
    ledger_root: Path,
    stack: str = "alpha",
    weights_by_name: dict[str, pd.DataFrame] | None = None,
    bundle: dict[str, pd.DataFrame] | None = None,
    bars: pd.DataFrame | None = None,
    bars_by_code: dict[str, pd.DataFrame] | None = None,
    symbol: str | None = None,
    market: str | None = None,
    strategy: Strategy | None = None,
    direction_search: bool = False,
    **promote_kwargs: Any,
) -> BatchReport:
    """Thin consumer: ``survivors_to_candidates`` → :func:`run_batch`.

    No survivors → empty :class:`BatchReport` with ``honest_trials=0`` (nothing to charge;
    does not call ``run_batch`` / ``charge_batch``). Non-empty survivors pay the honest
    batch DSR derived from ``len(candidates)``.
    """
    candidates = survivors_to_candidates(
        report,
        family=family,
        stack=stack,
        weights_by_name=weights_by_name,
        bundle=bundle,
        bars=bars,
        bars_by_code=bars_by_code,
        symbol=symbol,
        market=market,
        strategy=strategy,
    )
    if not candidates:
        return BatchReport(
            family=family,
            honest_trials=HonestTrials(0),
            scoreboard=(),
            confirmed=(),
        )
    return run_batch(
        candidates,
        family=family,
        ledger_root=ledger_root,
        direction_search=direction_search,
        **promote_kwargs,
    )
