"""The books on the paper track, as :class:`BookSpec` factories.

Each factory captures ONE promoted/committed configuration — the research
scripts under ``research/paper_track*.py`` are thin ``main()`` wrappers around
these. Keeping the weight logic here (not in the scripts) makes the causal
weight math testable on synthetic panels.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import pandas as pd

from quant.papertrack.spec import BookSpec, Schedule
from quant.strategy.contract import ENTRY_INSET, EXIT_INSET, SessionAnchor, session_moment

# --- us_diversified: the US-tradeable core (equal blend of two long-only sleeves) ---

US_DIVERSIFIED_SYMS = (
    "SPY",
    "QQQ",
    "IWM",
    "DIA",
    "XLB",
    "XLE",
    "XLF",
    "XLI",
    "XLK",
    "XLP",
    "XLU",
    "XLV",
    "XLY",
    "AAPL",
    "MSFT",
    "JPM",
    "NVDA",
    "GOOGL",
    "AMZN",
    "META",
    "XOM",
    "JNJ",
    "V",
    "TLT",
    "GLD",
)
_GROSS = 0.90
_FRAC = 0.30  # top fraction each sleeve holds
_VOL_LB = 60  # low-vol lookback (days)
_MOM_LB, _MOM_SKIP = 220, 20  # 12-1 momentum


def _lowvol_momentum_blend(
    panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str
) -> dict[str, float] | None:
    """Equal blend of two long-only sleeves, causal (only data <= asof), gross=_GROSS."""
    hist = panel["close"].loc[:asof].dropna(axis=1, how="any")
    if len(hist) <= _MOM_LB + _MOM_SKIP:
        return None  # warm-up: keep current targets
    # low-vol sleeve: lowest trailing 60d vol
    vol = hist.pct_change().rolling(_VOL_LB).std().iloc[-1]
    lowvol = set(vol.nsmallest(max(1, int(len(vol) * _FRAC))).index)
    # momentum sleeve: highest 12-1 return
    mom = hist.iloc[-_MOM_SKIP - 1] / hist.iloc[-(_MOM_LB + _MOM_SKIP) - 1] - 1.0
    winners = set(mom.nlargest(max(1, int(len(mom) * _FRAC))).index)
    blend: dict[str, float] = {}
    # sorted(), not the raw set: a plain `set` iterates in an order that depends on
    # PYTHONHASHSEED (randomized per process by default), which changes the accumulation
    # order of the float sum below by up to ~1e-17 per weight across two otherwise-identical
    # runs. Immaterial financially, but it broke the "same spec + same panel -> byte-identical
    # replay" invariant paper_track.py's docstring promises — caught by qs-x8s7's decision-
    # sequence golden test comparing two separate process launches, which a same-process rerun
    # (e.g. run_track called twice in one test) can never see since PYTHONHASHSEED is constant
    # within a process.
    for code in sorted(lowvol):
        blend[code] = blend.get(code, 0.0) + 0.5 / len(lowvol)
    for code in sorted(winners):
        blend[code] = blend.get(code, 0.0) + 0.5 / len(winners)
    s = sum(blend.values())
    return {c: _GROSS * w / s for c, w in blend.items()}


# --- overnight_etf: demoted (qs-z2m8) — was the sole c0 PASS, fails true cost ---
#
# Buy at every close, sell at the next open, gated per-name on trailing
# ``window``-day overnight momentum (Lou-Polk-Skouras persistence). Historically
# ``overnight_anom_ts_etf_w40_c0`` PASSed at zero cost (Sharpe +1.17); qs-z2m8
# re-adjudicated under cost_profile (aggressive 0.6 / central 2.8 bps one-way):
# research REJECT (DSR, n_eff≈146) and live paper-track Sharpe ≈0.40 / mean_drift
# ~-2.1%/yr. Kept as a paper-track specimen of the cost wall — not confirmed.

OVERNIGHT_ETF_SYMS = ("SPY", "QQQ", "IWM", "DIA")


def overnight_etf_book(
    universe: tuple[str, ...] = OVERNIGHT_ETF_SYMS,
    window: int = 40,
    gross: float = 0.95,
) -> BookSpec:
    """Overnight-anomaly ETF book (demoted qs-z2m8): close→open holds, per-name
    ``window``-day overnight-momentum gate, equal ``gross/N`` slots."""
    n = len(universe)

    def weights(
        panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str
    ) -> dict[str, float] | None:
        if field == "open":
            return {}  # sell at the open — never hold the intraday session
        o = panel["open"].loc[:asof]
        c = panel["close"].loc[:asof]
        overnight = (o / c.shift(1) - 1.0).dropna(how="all")
        if len(overnight) < window:
            return None  # warm-up: keep current targets
        mom = overnight.iloc[-window:].sum()
        return {code: gross / n for code in universe if mom.get(code, 0.0) > 0.0}

    market = "us.stock"
    return BookSpec(
        name="overnight_etf",
        market=market,
        universe=universe,
        target_weights=weights,
        schedule=Schedule.daily(fields=("open", "close")),
        # ADR-0011 decision 1 (qs-ohjv): inset is THIS book's own declaration, not inherited
        # from a hidden anchor->inset table — overnight_etf EXITS at the open (1min inset, let
        # the opening auction clear first) and ENTERS at the close (5min inset, leave room to
        # fill before the session ends). Explicit here so a future book with the OPPOSITE
        # direction (enter at open, exit at close) cannot silently inherit these values by
        # sharing the same anchor -- see contract.py's module docstring for the bug this fixes.
        moments=(
            session_moment(market, SessionAnchor.OPEN, inset=EXIT_INSET),
            session_moment(market, SessionAnchor.CLOSE, inset=ENTRY_INSET),
        ),
        initial_cash=400_000.0,  # propshop scale (AUM < $0.5M)
        max_position_pct=0.30,
        max_gross_exposure=1.0,
        slippage_bps=0.5,  # mega-liquid ETF half-spread at propshop clips
        min_trade_notional=500.0,
        cost_scenario="aggressive",  # SPY-class floor — the honest scenario for this book
    )


def us_diversified_book(universe: tuple[str, ...] = US_DIVERSIFIED_SYMS) -> BookSpec:
    """The first paper-track instance: 60d low-vol + 12-1 momentum blend, monthly,
    on the committed US baseline (see ``research/paper_track.py``)."""
    market = "us.stock"
    return BookSpec(
        name="us_diversified",
        market=market,
        universe=universe,
        target_weights=_lowvol_momentum_blend,
        schedule=Schedule.monthly(),
        # A close-only book (ADR-0011 decision 1/3, qs-ohjv): declared explicitly rather than
        # left at moments=None so this book's live schedule is never one implicit default away
        # from silently drifting — the same reasoning overnight_etf's two moments are explicit.
        moments=(session_moment(market, SessionAnchor.CLOSE),),
        initial_cash=1_000_000.0,
        max_position_pct=0.25,
        max_gross_exposure=0.95,
        slippage_bps=2.0,
        min_trade_notional=500.0,
        cost_scenario="central",
    )


#: Every book that exists, by name. A registry is what makes the book/live contract
#: ENFORCEABLE rather than exemplary: ``tests/strategy/test_contract_is_universal.py``
#: enumerates it, so a book added tomorrow either satisfies the contract or fails CI. Without
#: it a contract can only be tested against a hand-written list, and the next book is covered
#: by nothing -- which is exactly how a live strategy diverged from its measured book (the
#: strategy was new, so no test knew to look at it).
#:
#: Register a book here when it is meant to be TRADED. A research sweep that never reaches an
#: execution path does not belong -- the registry is the set of things allowed near a broker,
#: not a catalogue of everything ever backtested.
BOOK_REGISTRY: dict[str, Callable[[], BookSpec]] = {
    "overnight_etf": overnight_etf_book,
    "us_diversified": us_diversified_book,
}


def certify_book(spec: BookSpec) -> Any:
    """Certify ``spec`` against the book/live contract using THIS registry.

    The thin wrapper exists because ownership splits cleanly: ``quant.strategy.contract`` knows
    what the checks are, papertrack knows who is sanctioned. Keeping the registry out of the
    contract module is also what keeps the module graph acyclic."""
    from quant.strategy.contract import certify_tradable

    return certify_tradable(spec, sanctioned=BOOK_REGISTRY)
