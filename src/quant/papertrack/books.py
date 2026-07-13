"""The books on the paper track, as :class:`BookSpec` factories.

Each factory captures ONE promoted/committed configuration — the research
scripts under ``research/paper_track*.py`` are thin ``main()`` wrappers around
these. Keeping the weight logic here (not in the scripts) makes the causal
weight math testable on synthetic panels.
"""

from __future__ import annotations

from collections.abc import Mapping

import pandas as pd

from quant.papertrack.spec import BookSpec, Schedule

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
    for code in lowvol:
        blend[code] = blend.get(code, 0.0) + 0.5 / len(lowvol)
    for code in winners:
        blend[code] = blend.get(code, 0.0) + 0.5 / len(winners)
    s = sum(blend.values())
    return {c: _GROSS * w / s for c, w in blend.items()}


# --- overnight_etf: the ledger's one PASS alpha (overnight_anom_ts_etf_w40) ---
#
# Buy at every close, sell at the next open, gated per-name on trailing
# ``window``-day overnight momentum (Lou-Polk-Skouras persistence). Promoted as
# exp_id ``overnight_anom_ts_etf_w40_c0`` (Sharpe +1.17, the only PASS in the
# family); the c0 in the exp_id is why the honest paper track exists — the
# expected stream here charges the measured *aggressive* scenario (mega-liquid
# ETFs, tiny propshop clips) and the live path pays broker slippage on top, so
# the reconcile drift IS the cost-wall the promotion couldn't see.

OVERNIGHT_ETF_SYMS = ("SPY", "QQQ", "IWM", "DIA")


def overnight_etf_book(
    universe: tuple[str, ...] = OVERNIGHT_ETF_SYMS,
    window: int = 40,
    gross: float = 0.95,
) -> BookSpec:
    """The promoted overnight-anomaly ETF book: close→open holds, per-name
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

    return BookSpec(
        name="overnight_etf",
        market="us.stock",
        universe=universe,
        target_weights=weights,
        schedule=Schedule.daily(fields=("open", "close")),
        mark_fields=("open", "close"),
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
    return BookSpec(
        name="us_diversified",
        market="us.stock",
        universe=universe,
        target_weights=_lowvol_momentum_blend,
        schedule=Schedule.monthly(),
        initial_cash=1_000_000.0,
        max_position_pct=0.25,
        max_gross_exposure=0.95,
        slippage_bps=2.0,
        min_trade_notional=500.0,
        cost_scenario="central",
    )
