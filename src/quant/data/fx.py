"""Tradeable FX universe — the primitive that keeps synthetic crosses out of research.

**Why this module exists.** The EODHD ``FOREX`` archive holds 994 "pairs", but only a
few dozen are instruments a desk can actually trade. The rest are one of three things,
all of which look like price series and none of which are markets:

1. **Synthetic crosses** (657 of 994; ``AEDPKR``, ``INRTHB``, …) — a quotient of two USD
   legs. Nobody quotes them, so their "prices" inherit the stale-quote/bid-ask bounce of
   *both* legs. Measured lag-1 return autocorrelation: median **-0.061** (vs ≈-0.02 for
   real majors). A mean-reversion model trained on these learns to fade a bounce that
   cannot be captured, and reports a spectacular Sharpe for it.
2. **Reciprocal duplicates** (``USDEUR`` next to ``EURUSD``, ``JPYUSD`` next to
   ``USDJPY``) — the archive stores *both* directions, and they are **not** consistent
   reciprocals: they have different start dates, different quoting calendars, and
   different quantization. ``JPYUSD`` is the pathological case — quoting 1/150 at the
   same decimal precision as 150 leaves **63% of its daily closes unchanged** and a
   lag-1 autocorrelation of **-0.224**, pure rounding noise. Treating both directions as
   two names doubles apparent breadth with perfectly redundant (indeed, sign-flipped)
   series.
3. **Pre-existence / pre-float history** — the archive happily serves ``USDEUR`` back to
   1979 and ``NZDUSD`` back to 1971. The euro did not exist before 1999-01-04 and the
   New Zealand dollar was pegged until 1985-03-04. Those rows are backfilled or
   administered levels, not a market you could have traded.

This module is the single place those three facts live, so that no future FX experiment
has to rediscover them. Everything here is *reference data about currencies*, not a view
about any strategy.

Provenance for the numbers quoted above: ``research/fx_replay/`` truth table over all 994
archive pairs (see ``docs/research-log.md``, 2026-08-01).

Usage::

    from quant.data.fx import fx_tradeable_universe, tradeable_start

    pairs = fx_tradeable_universe("g10_major")      # 9 canonical, deduplicated
    start = tradeable_start("EURUSD")               # Timestamp('1999-01-04', tz='UTC')
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Final, Literal

import pandas as pd

__all__ = [
    "CURRENCY_INCEPTION",
    "EODHD_FX_SNAPSHOT_HOUR_UTC",
    "FREE_FLOAT_START",
    "G10",
    "FxPairClass",
    "canonical_pair",
    "classify_pair",
    "foreign_currency",
    "fx_tradeable_universe",
    "is_reciprocal_duplicate",
    "snapshot_hours",
    "split_pair",
    "tradeable_start",
    "usd_per_unit",
    "usd_per_unit_panel",
]

FxPairClass = Literal[
    "g10_major",  # a G10 currency against USD — the genuinely liquid core
    "g10_cross",  # two G10 currencies, no USD (EURJPY) — real market, wider spread
    "em_direct",  # a liquid EM/secondary currency against USD (USDMXN) — real market
    "usd_exotic",  # USD against a thin/pegged currency — quoted, but stale in practice
    "synthetic_cross",  # neither leg USD and at least one thin — a quotient, not a market
    "degenerate",  # XXXXXX
    "unknown",  # unparseable
]

#: The G10 — the currencies with deep, continuously quoted spot markets against USD.
G10: Final[frozenset[str]] = frozenset(
    {"USD", "EUR", "JPY", "GBP", "CHF", "AUD", "NZD", "CAD", "SEK", "NOK"}
)

#: Currencies with a genuine interbank spot market against USD beyond the G10. These are
#: tradeable, but at materially wider spreads and with real capital controls in places —
#: ``em_direct``, never silently folded into a "majors" basket.
EM_LIQUID: Final[frozenset[str]] = frozenset(
    {
        "CNH", "CNY", "HKD", "SGD", "KRW", "TWD", "INR", "THB", "MYR", "IDR", "PHP",
        "MXN", "BRL", "CLP", "COP", "PEN", "ZAR", "TRY", "RUB", "PLN", "CZK", "HUF",
        "ILS", "DKK", "RON",
    }
)  # fmt: skip

#: Market quoting convention: which currency is the BASE when paired with another. FX is
#: quoted by convention, not alphabetically — EUR/GBP/AUD/NZD are quoted as XXXUSD ("cable"
#: style), everything else as USDXXX. Higher rank wins the base slot. Getting this wrong is
#: how a universe ends up holding both ``EURUSD`` and ``USDEUR`` as if they were two bets.
_BASE_PRECEDENCE: Final[dict[str, int]] = {
    "EUR": 100, "GBP": 90, "AUD": 80, "NZD": 70, "USD": 60, "CAD": 50,
    "CHF": 40, "NOK": 30, "SEK": 20, "JPY": 10,
}  # fmt: skip

#: Currencies that did not exist before a date. A price series for these before inception
#: is a backfilled proxy (ECU/DEM basket for EUR), NOT a quote anyone could have dealt on.
CURRENCY_INCEPTION: Final[dict[str, pd.Timestamp]] = {
    "EUR": pd.Timestamp("1999-01-04", tz="UTC"),  # euro launch (ECU/DEM before ≠ EUR)
    "CNH": pd.Timestamp("2010-07-19", tz="UTC"),  # offshore renminbi
    "PLN": pd.Timestamp("1995-01-01", tz="UTC"),  # redenomination
    "TRY": pd.Timestamp("2005-01-01", tz="UTC"),  # redenomination
    "RON": pd.Timestamp("2005-07-01", tz="UTC"),  # redenomination
}

#: When a currency began floating freely against USD. Before this, the "price" is an
#: administered peg — flat, then discretely devalued. Backtesting a peg produces a
#: risk-free carry with occasional catastrophes, i.e. exactly the wrong tail.
#: 1973-03-19 = the collapse of the Smithsonian Agreement, when the majors floated.
_GENERALIZED_FLOAT: Final[pd.Timestamp] = pd.Timestamp("1973-03-19", tz="UTC")
FREE_FLOAT_START: Final[dict[str, pd.Timestamp]] = {
    "AUD": pd.Timestamp("1983-12-12", tz="UTC"),  # RBA floated the AUD
    "NZD": pd.Timestamp("1985-03-04", tz="UTC"),  # RBNZ floated the NZD
    "KRW": pd.Timestamp("1997-12-16", tz="UTC"),  # free-float after the Asian crisis
    "BRL": pd.Timestamp("1999-01-15", tz="UTC"),  # real floated
    "CLP": pd.Timestamp("1999-09-02", tz="UTC"),
    "PLN": pd.Timestamp("2000-04-12", tz="UTC"),
    "MXN": pd.Timestamp("1994-12-22", tz="UTC"),  # tequila-crisis float
    "TRY": pd.Timestamp("2001-02-22", tz="UTC"),
    "RUB": pd.Timestamp("2014-11-10", tz="UTC"),  # CBR abandoned the corridor
    "CNY": pd.Timestamp("2005-07-21", tz="UTC"),  # managed float — still not free
}


#: **Measured** snapshot hour (UTC) of each pair's daily close in the EODHD ``FOREX`` archive.
#:
#: Determined empirically (2026-08-02) by cutting our own daily bars from HistData quote ticks
#: at all 24 UTC hours and taking the hour whose daily returns best match the archive's. At the
#: right hour the match is 0.94-0.99; at the wrong one it falls to 0.12-0.30.
#:
#: The archive is not one feed. ``EURUSD``/``GBPUSD`` are snapped two hours earlier than the
#: other majors, and they sit in the same directory with the same schema and the same date
#: column. Nothing about the files says so. The consequence is specific and severe: a
#: cross-sectional rank over these nine pairs compares a 22:00-to-22:00 return against a
#: 00:00-to-00:00 return, and the two hours in between contain the New York close — the
#: thinnest, most jumps-per-minute window of the FX day. That mismatch manufactures dispersion
#: out of nothing, and dispersion is exactly what a reversal signal monetizes. Measured effect:
#: the 21-day cross-sectional reversal reads +0.60 Sharpe on the archive and +0.30 on bars cut
#: from quotes at one consistent hour. Half the "premium" was the clock.
#:
#: ``AUDUSD`` is listed as ``None`` deliberately: its correlation profile has no peak (0.42-0.73,
#: flat across all 24 hours), so no single snapshot hour describes it. That is a stronger
#: statement than "we don't know" — it means the series is not a consistent daily snapshot of
#: anything, and it should not carry weight in a book.
EODHD_FX_SNAPSHOT_HOUR_UTC: Final[dict[str, int | None]] = {
    "EURUSD": 22,
    "GBPUSD": 22,
    "USDJPY": 0,
    "USDCHF": 0,
    "USDCAD": 0,
    "NZDUSD": 0,
    "USDNOK": 0,
    "USDSEK": 0,
    "AUDUSD": None,  # no consistent snapshot hour exists — max corr 0.73, profile flat
}


def snapshot_hours(pairs: Iterable[str]) -> dict[int | None, list[str]]:
    """Group pairs by their archive snapshot hour — more than one group is a defect.

    Call this before building any cross-sectional FX panel from the EODHD archive. A panel
    whose members were sampled at different instants is not a cross-section; it is a mixture,
    and every rank computed on it is partly a rank of the clock."""
    groups: dict[int | None, list[str]] = {}
    for p in pairs:
        hour = EODHD_FX_SNAPSHOT_HOUR_UTC.get(canonical_pair(p), None)
        groups.setdefault(hour, []).append(canonical_pair(p))
    return groups


def split_pair(symbol: str) -> tuple[str, str]:
    """``"EURUSD"`` → ``("EUR", "USD")``. Accepts ``EUR/USD`` and ``fx.spot.EURUSD``."""
    s = symbol.strip().upper()
    if s.startswith("FX.SPOT."):
        s = s[len("FX.SPOT.") :]
    s = s.replace("/", "").replace("-", "").replace("_", "")
    if len(s) != 6:
        raise ValueError(f"not a 6-letter FX pair: {symbol!r}")
    return s[:3], s[3:]


def classify_pair(symbol: str) -> FxPairClass:
    """Classify a pair by whether — and how — it is actually quoted in the market."""
    try:
        base, quote = split_pair(symbol)
    except ValueError:
        return "unknown"
    if base == quote:
        return "degenerate"
    legs = {base, quote}
    has_usd = "USD" in legs
    if has_usd and legs <= G10:
        return "g10_major"
    if legs <= G10:
        return "g10_cross"
    if has_usd and (legs - {"USD"}) <= EM_LIQUID:
        return "em_direct"
    if has_usd:
        return "usd_exotic"
    return "synthetic_cross"


def canonical_pair(symbol: str) -> str:
    """Return the pair in market-convention direction (``USDEUR`` → ``EURUSD``).

    The ranked table covers the G10. Everything else — every EM and secondary currency — is
    quoted with **USD as the base** (``USDMXN``, ``USDZAR``, ``USDPLN``), which is the actual
    market convention and not a fallback: the dollar leads against all but the four
    "cable-style" majors. So an unranked currency is treated as ranking below USD.

    (Found by using this module rather than by writing it: the first version returned
    ``MXNUSD`` unchanged, which is not a symbol any venue quotes, and the panel loader duly
    found no data for it. A convention table that silently passes through the currencies it
    does not know is worse than one that raises.)

    Two unranked currencies against each other have no convention to appeal to and are
    returned unchanged — they are not tradeable as a pair anyway."""
    base, quote = split_pair(symbol)
    rb = _BASE_PRECEDENCE.get(base)
    rq = _BASE_PRECEDENCE.get(quote)
    if rb is None and rq is None:
        return f"{base}{quote}"
    # An unranked leg sits below USD: the dollar is the base against it.
    rb = _BASE_PRECEDENCE["USD"] - 1 if rb is None else rb
    rq = _BASE_PRECEDENCE["USD"] - 1 if rq is None else rq
    return f"{quote}{base}" if rq > rb else f"{base}{quote}"


def is_reciprocal_duplicate(symbol: str) -> bool:
    """True when ``symbol`` is the non-convention direction of a pair (``JPYUSD``).

    These must never enter a universe alongside their canonical twin: they are not
    independent bets, and in this archive they are also systematically dirtier (the
    inverted series is quantized at the *quote* currency's precision, which for JPYUSD
    flattens 63% of its daily closes)."""
    return canonical_pair(symbol) != f"{split_pair(symbol)[0]}{split_pair(symbol)[1]}"


def tradeable_start(symbol: str) -> pd.Timestamp:
    """Earliest date at which BOTH legs existed and floated — the honest sample start.

    Any archive history before this is backfilled proxy or administered peg. Slicing to
    this date is not conservatism, it is a correctness requirement: a pegged series has
    near-zero variance and a fat left tail, which flatters every risk-adjusted metric."""
    base, quote = split_pair(symbol)
    starts = [_GENERALIZED_FLOAT]
    for ccy in (base, quote):
        if ccy in CURRENCY_INCEPTION:
            starts.append(CURRENCY_INCEPTION[ccy])
        if ccy in FREE_FLOAT_START:
            starts.append(FREE_FLOAT_START[ccy])
    return max(starts)


def foreign_currency(symbol: str) -> str:
    """The non-USD leg of a USD pair. Raises for a cross (no unambiguous answer)."""
    base, quote = split_pair(canonical_pair(symbol))
    if base == "USD":
        return quote
    if quote == "USD":
        return base
    raise ValueError(f"{symbol!r} is a cross — no single foreign leg")


def usd_per_unit(symbol: str, px: pd.Series) -> pd.Series:
    """Restate a quoted price as **USD per one unit of the foreign currency**.

    FX is quoted by convention, so half the majors run the "wrong" way: ``EURUSD`` already
    means USD-per-EUR, while ``USDJPY`` means JPY-per-USD. Rank nine pairs cross-sectionally
    without normalizing and four of them contribute with the sign flipped — the resulting
    "momentum" factor is partly a short-momentum factor, and it will look like weak noise
    rather than like a bug.

    This function is the single place that rule lives. It was previously hand-rolled in
    eleven ``research/fx_*.py`` scripts, i.e. eleven independent chances to get it wrong with
    no test anywhere. After normalization, *up always means the foreign currency strengthened
    against the dollar*, which is the only statement a cross-sectional FX factor can rank on.
    """
    base, _ = split_pair(canonical_pair(symbol))
    return px if base != "USD" else 1.0 / px


def usd_per_unit_panel(frames: Mapping[str, pd.Series]) -> pd.DataFrame:
    """``{pair: close}`` → a panel in USD-per-unit, columns labelled by foreign currency."""
    return pd.DataFrame(
        {foreign_currency(sym): usd_per_unit(sym, px) for sym, px in frames.items()}
    ).sort_index()


def fx_tradeable_universe(
    tier: Literal["g10_major", "g10", "liquid"] = "g10_major",
) -> list[str]:
    """The canonical, deduplicated FX universe at a liquidity tier.

    * ``g10_major`` — 9 pairs, each G10 currency against USD. The only tier where a
      2 bps assumed spread is defensible.
    * ``g10`` — majors plus the G10 crosses that are genuinely quoted (EURJPY, EURGBP,
      …). Real markets, wider spreads.
    * ``liquid`` — the above plus ``em_direct`` USD pairs.

    Returned symbols are in market convention with no reciprocal duplicates, so the count
    IS the number of independent instruments — which is what a breadth calculation needs.
    """
    majors = [
        f"{c}USD" if _BASE_PRECEDENCE[c] > _BASE_PRECEDENCE["USD"] else f"USD{c}"
        for c in sorted(G10 - {"USD"}, key=lambda c: -_BASE_PRECEDENCE[c])
    ]
    if tier == "g10_major":
        return majors
    crosses = []
    ranked = sorted(G10 - {"USD"}, key=lambda c: -_BASE_PRECEDENCE[c])
    for i, a in enumerate(ranked):
        for b in ranked[i + 1 :]:
            crosses.append(canonical_pair(f"{a}{b}"))
    if tier == "g10":
        return majors + crosses
    em = [canonical_pair(f"USD{c}") for c in sorted(EM_LIQUID)]
    return majors + crosses + em
