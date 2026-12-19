"""Data-quality / bias audit for OHLCV bars before they feed a backtest.

A lot of apparent "alpha" is really a data artifact — survivorship, look-ahead
(unadjusted splits), stale forward-filled prints, too-short samples, truncated
sources. This module runs an industrial-grade battery of checks over a bars
DataFrame and returns a structured report so every research note / experiment can
state, on the record, that its data cleared the bar.

Usage:
    rep = audit_bars(df, symbol=Symbol.parse("us.stock.SPY"))
    print(rep.format())
    rep.raise_if_failed()          # gate a pipeline on FAIL-level issues

Checks (per-series): schema/UTC/dedup, OHLC sanity, sample-size sufficiency
(min Sharpe distinguishable from 0), calendar gaps vs the market's trading
calendar, staleness (forward-fill / zero-volume runs), outlier returns (bad
ticks / unadjusted corporate actions), degenerate (constant) series, and
freshness / stress-regime coverage. ``audit_universe`` adds survivorship and
universe-size flags across a basket."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

import numpy as np
import numpy.typing as npt
import pandas as pd

from quant.config import market_config
from quant.core.audit import Severity as Severity
from quant.core.symbols import Symbol
from quant.data.artifacts import volume_corroborated
from quant.data.sources.ccxt_src import _OPEN_STAMPED_VERIFIED_EXCHANGES

_REQUIRED = ["ts", "open", "high", "low", "close", "volume"]
# Major stress regimes a long backtest should be able to point at.
_STRESS = {
    "GFC-2008": ("2007-10-01", "2009-06-30"),
    "COVID-2020": ("2020-02-01", "2020-06-30"),
    "Hike-2022": ("2022-01-01", "2022-12-31"),
}

# Severity lives in ``quant.core.audit`` (qs-5aq); ``as Severity`` is the explicit
# mypy re-export so ``from quant.data.quality import Severity`` keeps working.


@dataclass
class Check:
    name: str
    severity: Severity
    message: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class DataQualityReport:
    symbol: str | None
    timeframe: str
    n_bars: int
    span_years: float
    checks: list[Check]

    @property
    def ok(self) -> bool:
        """True if no FAIL-level issues (WARNs are allowed but should be read)."""
        return all(c.severity is not Severity.FAIL for c in self.checks)

    @property
    def worst(self) -> Severity:
        if any(c.severity is Severity.FAIL for c in self.checks):
            return Severity.FAIL
        if any(c.severity is Severity.WARN for c in self.checks):
            return Severity.WARN
        return Severity.OK

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "n_bars": self.n_bars,
            "span_years": round(self.span_years, 2),
            "worst": self.worst.value,
            "ok": self.ok,
            "checks": [
                {"name": c.name, "severity": c.severity.value, "message": c.message, **c.detail}
                for c in self.checks
            ],
        }

    def format(self) -> str:
        glyph = {Severity.OK: "✓", Severity.WARN: "⚠", Severity.FAIL: "✗"}
        head = (
            f"DataQualityReport[{self.symbol or '?'} {self.timeframe}] "
            f"{self.worst.value.upper()} — {self.n_bars} bars / {self.span_years:.1f}y"
        )
        lines = [head] + [f"  {glyph[c.severity]} {c.name}: {c.message}" for c in self.checks]
        return "\n".join(lines)

    def raise_if_failed(self) -> None:
        fails = [c for c in self.checks if c.severity is Severity.FAIL]
        if fails:
            joined = "; ".join(f"{c.name}: {c.message}" for c in fails)
            raise DataQualityError(f"data quality FAIL for {self.symbol}: {joined}")


#: What KIND of quantity these bars carry — the audit's criteria are not all universal (qs-e1nu.24).
#:
#: ``"price"`` (default, byte-identical to every pre-qs-e1nu.24 call): a traded price. Strictly
#: positive, has a volume, has an adjustment basis, and its bar-to-bar move is a return.
#:
#: ``"level"``: a rate / yield / spread quoted in its own units. It goes **negative** for years at a
#: time, it can be pegged flat by a central bank, it has no volume and no adjustment basis, and
#: ``log(x_t / x_{t-1})`` is not defined on it once it crosses zero. Five of this module's checks
#: encode price semantics without saying so, which is why ``cross_market_close_panel`` could not be
#: used for a yield panel at all: ``raise_if_failed`` turned the negative-rate era into a fatal.
#:
#: A ``"return"`` mode is deliberately **not** implemented. It is named in the ticket, but it has no
#: caller today and it is not simply "level with another name" — ``_check_quote_bounce``'s whole
#: inference (lag-1 autocorrelation of ``close.pct_change()``) becomes a statement about a
#: *different* quantity when the column already holds returns, and guessing at that without a real
#: caller produces exactly the half-seam this ticket exists to remove.
SeriesSemantics = Literal["price", "level"]


class DataQualityError(ValueError):
    """Raised by raise_if_failed when a bars series has FAIL-level issues."""


def min_detectable_sharpe(span_years: float, confidence: float = 0.95) -> float:
    """Smallest annualized Sharpe distinguishable from 0 over this span.

    Under iid returns the annualized Sharpe's t-stat ≈ SR·√years, so the minimum
    SR rejecting SR=0 is z(conf)/√years. A 2-year sample needs SR≈1.4 just to be
    significant — which is why short backtests over-claim."""
    if span_years <= 0:
        return float("inf")
    z = {0.90: 1.645, 0.95: 1.96, 0.99: 2.576}.get(confidence, 1.96)
    return float(z / np.sqrt(span_years))


def audit_bars(
    df: pd.DataFrame,
    symbol: Symbol | None = None,
    timeframe: str = "1d",
    *,
    min_years_warn: float = 5.0,
    min_years_fail: float = 2.0,
    max_flat_run: int = 5,
    max_abs_logret: float = 0.5,
    max_abs_overnight_bias: float = 0.005,
    warn_bounce_autocorr: float = -0.05,
    fail_bounce_autocorr: float = -0.10,
    max_weekend_share: float = 0.05,
    source: str | None = None,
    exchange: str | None = None,
    weight_bearing: bool = False,
    semantics: SeriesSemantics = "price",
) -> DataQualityReport:
    """Audit one OHLCV series. Thresholds are daily-equity defaults; tune per market.

    ``semantics`` (qs-e1nu.24) says WHAT KIND of quantity these bars carry — see
    :data:`SeriesSemantics`. It is not a strictness knob: it selects which criteria are even
    *askable*. Five checks here encode price semantics without saying so, and on a rate/yield
    LEVEL each of them answers a question the data cannot be asked: ``ohlc_sanity`` asserts
    positivity (an entire negative-rate era is honest data — DE1Y 2092 negative days, FR3M 2127,
    ES3M 1913, DE10Y 788 on the committed archive), ``constant_series`` calls a pegged policy rate
    placeholder data, ``staleness`` counts a volume column a yield panel does not have,
    ``outliers`` takes ``log(x_t/x_{t-1})`` of a series that crosses zero, and
    ``ohlc_basis_consistency`` looks for an adjustment basis a yield does not have. Since
    ``cross_market_close_panel`` calls ``raise_if_failed`` on every series it KEEPS, the first of
    those made the helper unusable for yield panels outright.

    ``semantics="price"`` is the default and is **byte-identical** to the pre-qs-e1nu.24 behaviour
    — every check, threshold and message unchanged (pinned by ``test_price_semantics_unchanged``).

    ``source``/``exchange`` (qs-ip49) name the vendor/exchange these bars came from — the
    "source-identity channel" ``audit_bars`` did not have when qs-3jxz verified ccxt candle-
    timestamp semantics per-exchange (only ``source="ccxt"`` currently does anything with it;
    every other source is unaffected and these two kwargs are simply ignored). ``weight_bearing``
    says which side of the research/promote line this call is on: ``False`` (the default,
    correct for ad-hoc/exploratory reads) downgrades an unverified ccxt exchange to WARN;
    ``True`` (a caller building/promoting a real book) FAILs it instead — see
    :func:`_check_ccxt_exchange_verified`."""
    checks: list[Check] = []
    sym_str = str(symbol) if symbol else None

    schema = _check_schema(df)
    checks.append(schema)
    ccxt_check = _check_ccxt_exchange_verified(source, exchange, weight_bearing=weight_bearing)
    if ccxt_check is not None:
        checks.append(ccxt_check)
    if schema.severity is Severity.FAIL:
        return DataQualityReport(sym_str, timeframe, len(df), 0.0, checks)

    span_years = _span_years(df)
    checks.append(_check_sample_size(df, span_years, min_years_warn, min_years_fail))
    checks.append(_check_ohlc(df, semantics=semantics))
    checks.append(_check_constant(df, semantics=semantics))
    checks.append(_check_staleness(df, max_flat_run, semantics=semantics))
    if semantics == "price":
        # Both of these are statements ABOUT PRICES that a level cannot even be asked.
        # _check_quote_bounce infers bid/ask bounce from the lag-1 autocorrelation of
        # close.pct_change(); a level crossing zero makes that ratio meaningless before the
        # inference even starts. _check_basis_consistency asks whether open/high/low and close
        # share one *adjustment* basis — a yield has no splits and no dividends, so there is no
        # basis to disagree about, and on a close-only panel (open==close) it measures the plain
        # daily change and calls a 50bp move a phantom dividend. Skipping beats answering the
        # wrong question confidently (qs-e1nu.24).
        checks.append(
            _check_quote_bounce(
                df,
                warn_autocorr=warn_bounce_autocorr,
                fail_autocorr=fail_bounce_autocorr,
                max_weekend_share=max_weekend_share,
                weight_bearing=weight_bearing,
                daily=timeframe in ("1d", "1day", "d"),
            )
        )
    checks.append(_check_outliers(df, max_abs_logret, semantics=semantics))
    if semantics == "price":
        checks.append(_check_basis_consistency(df, max_abs_overnight_bias))
    checks.append(_check_freshness_and_regimes(df, span_years))
    if symbol is not None:
        checks.append(_check_calendar_gaps(df, symbol))

    return DataQualityReport(sym_str, timeframe, len(df), span_years, checks)


def _last_traded_ts(df: pd.DataFrame) -> pd.Timestamp | None:
    """Timestamp of the last bar that **actually traded**, not of the last row (qs-g8ml).

    In archives filled to the full calendar, rows after delisting still exist, with NaN price and
    volume. Survival must be judged on "the last bar with volume/price"; judging by the last row's
    date measures the fill policy, not the universe composition.

    When ``volume`` is missing it falls back to ``close``: some vendors give price but no volume,
    and then "has a price" is the best evidence of survival. If neither column exists it returns
    ``None`` — this ticker carries no information on the survival question and is excluded by the
    caller, rather than slipping into the statistics as a "last row date".
    """
    ts = pd.to_datetime(df["ts"])
    for col in ("volume", "close"):
        if col in df.columns:
            live = ts[pd.to_numeric(df[col], errors="coerce").notna()]
            if not live.empty:
                return pd.Timestamp(live.max())
    return None


def audit_universe(
    frames: dict[str, pd.DataFrame], timeframe: str = "1d"
) -> tuple[list[DataQualityReport], list[Check]]:
    """Per-symbol audits plus basket-level survivorship / universe-size flags."""
    reports = [
        audit_bars(df, symbol=Symbol.parse(s) if "." in s else None, timeframe=timeframe)
        for s, df in frames.items()
    ]
    universe: list[Check] = []

    n = len(frames)
    if n < 5:
        universe.append(
            Check(
                "universe_size",
                Severity.WARN,
                f"only {n} symbols — headline must be the basket, not a hand-picked name "
                "(single-name OOS Sharpe is selection bias)",
                {"n_symbols": n},
            )
        )
    else:
        universe.append(Check("universe_size", Severity.OK, f"{n} symbols", {"n_symbols": n}))

    # Survivorship hint: a basket where every series ends at ~the same recent date and
    # none terminate early can't include delisted names — flag the blind spot.
    #
    # "Ends" means the last bar that actually TRADED, not the last row (qs-g8ml). The fornax
    # cn_stock archive pads every price file to the full calendar (a uniform 5,215 rows, pure
    # NaN after delisting), so `ts.max()` is identical for every name whether it is alive or
    # died in 2019 — the check was measuring the storage policy, not the universe, and
    # therefore fired WARN on every CN panel regardless of composition. A check that is always
    # on carries no information: it can neither prove bias nor rule it out, and its permanent
    # presence trains readers to ignore it. This is the residue of qs-ge8a, a survivorship
    # claim that was retracted precisely because `max(date)` on a padded archive can never
    # answer the question. Liveness is still in the archive — volume goes NaN at death — the
    # criterion just never looked at it.
    ends: dict[str, pd.Timestamp] = {
        s: ts
        for s, df in frames.items()
        if not df.empty and (ts := _last_traded_ts(df)) is not None
    }
    if ends:
        latest = max(ends.values())
        early_enders = [s for s, e in ends.items() if (latest - e).days > 365]
        if not early_enders:
            universe.append(
                Check(
                    "survivorship",
                    Severity.WARN,
                    "no series ends early → universe likely excludes delisted/dead names; "
                    "results may be survivorship-biased upward",
                    {"all_survive_to": str(latest.date())},
                )
            )
        else:
            universe.append(
                Check(
                    "survivorship",
                    Severity.OK,
                    f"{len(early_enders)} series terminate early (delistings present)",
                    {"early_enders": early_enders},
                )
            )
    return reports, universe


# --------------------------------------------------------------------------- checks


def _span_years(df: pd.DataFrame) -> float:
    ts = df["ts"]
    return float((ts.max() - ts.min()).days / 365.25)


def _check_schema(df: pd.DataFrame) -> Check:
    if df.empty:
        return Check("schema", Severity.FAIL, "empty DataFrame — no bars")
    missing = [c for c in _REQUIRED if c not in df.columns]
    if missing:
        return Check("schema", Severity.FAIL, f"missing columns: {missing}")
    ts = df["ts"]
    if not pd.api.types.is_datetime64_any_dtype(ts) or ts.dt.tz is None:
        return Check("schema", Severity.FAIL, "ts is not tz-aware datetime")
    if not ts.is_monotonic_increasing:
        return Check("schema", Severity.FAIL, "ts not sorted ascending")
    dups = int(ts.duplicated().sum())
    if dups:
        return Check("schema", Severity.FAIL, f"{dups} duplicate timestamps", {"duplicates": dups})
    return Check("schema", Severity.OK, "columns/UTC/sorted/unique ok")


def _check_sample_size(df: pd.DataFrame, span_years: float, warn: float, fail: float) -> Check:
    mds = min_detectable_sharpe(span_years)
    detail = {
        "n_bars": len(df),
        "span_years": round(span_years, 2),
        "min_detectable_sharpe": round(mds, 2),
    }
    if span_years < fail:
        return Check(
            "sample_size",
            Severity.FAIL,
            f"only {span_years:.1f}y — need Sharpe>{mds:.1f} just to clear noise; too short to claim alpha",
            detail,
        )
    if span_years < warn:
        return Check(
            "sample_size",
            Severity.WARN,
            f"{span_years:.1f}y is thin (min detectable Sharpe ≈ {mds:.1f}); widen history",
            detail,
        )
    return Check(
        "sample_size", Severity.OK, f"{span_years:.1f}y, min detectable Sharpe ≈ {mds:.1f}", detail
    )


#: Relative tolerance for the OHLC ordering comparisons (qs-ohlctol). Adjusted prices reach the
#: four fields by different arithmetic paths — the close is the adjustment anchor while
#: open/high/low are rescaled — so ``high >= close`` fails by one or two ULP on bars where the two
#: are mathematically equal. Measured on the raw US zone: **SPY, QQQ, EEM, LQD, IEF, TLT, DBC and
#: VNQ all FAIL** ``ohlc_sanity`` with violations of **1e-15 absolute / 1e-16 relative** — i.e. the
#: most liquid instruments in the universe were unusable on any path that audits, because
#: ``raise_if_failed`` is fatal. This is not a loosened criterion: a real OHLC violation (a vendor
#: misprint, an unadjusted split leaking into one field) is ~1e-4 relative or larger, twelve orders
#: of magnitude above this floor, and ``test_ohlc_tolerance`` pins that such a violation still FAILs.
_OHLC_RTOL = 1e-9

#: How many robust scales a ``level`` series' bar-to-bar step must exceed to be called anomalous.
#:
#: **The scale is the series' own** — ``median(|Δx|)`` — not a number in the level's units, and
#: that is the whole point. An absolute threshold cannot work here: the shape this has to catch is
#: a ``0.000`` fake print, which is a 4.9 jump in a 4.9% rate and a 0.05 jump in a 0.05% rate, so
#: any constant big enough to ignore the second is big enough to miss the first. (Measured: a 5.0
#: absolute threshold — "500bp, far above any real daily move" — silently missed a 0.000 print
#: sitting between two 4.9 neighbours, because 4.9 < 5.0.) A self-scaled criterion asks the only
#: question that transfers across a rate, a spread and a yield: *is this step unlike this series?*
_LEVEL_STEP_SCALES = 10.0

#: A spike must come back. ``|x_{t+1} - x_{t-1}| <= _LEVEL_SPIKE_REVERSION * |x_t - x_{t-1}|``
#: separates a **misprint** (out and straight back) from a genuine regime move (out and stays) —
#: a repricing is not a defect, and a criterion that cannot tell them apart would FAIL every
#: policy step.
_LEVEL_SPIKE_REVERSION = 0.25


def _level_step_scale(close: npt.NDArray[Any]) -> float:
    """Robust scale of this series' own daily steps. ``0.0`` for a perfectly pegged series —
    which is correct rather than degenerate: against a rate that never moves, *any* move is
    anomalous, and that is exactly the pegged-curve-with-one-bad-print case."""
    d = np.abs(np.diff(close))
    return float(np.median(d)) if d.size else 0.0


def _level_spikes(close: npt.NDArray[Any]) -> int:
    """Bars that jump far out of line with this series and come straight back (qs-e1nu.24).

    This is what replaces the positivity assertion for a level. Positivity was never really
    guarding a sign — on a price it happens to catch corrupt prints, and a corrupt print is what a
    yield curve needs guarding against too. So the criterion keeps the target and drops the
    assumption: an out-and-back excursion, measured in the series' own scale."""
    if close.size < 3:
        return 0
    d = np.diff(close)
    scale = _level_step_scale(close)
    big = np.abs(d) > _LEVEL_STEP_SCALES * scale
    out, back = big[:-1], big[1:]
    reverses = d[:-1] * d[1:] < 0
    returns_home = np.abs(close[2:] - close[:-2]) <= _LEVEL_SPIKE_REVERSION * np.abs(d[:-1])
    return int((out & back & reverses & returns_home).sum())


def _check_ohlc(df: pd.DataFrame, *, semantics: SeriesSemantics = "price") -> Check:
    o, h, low, c = df["open"], df["high"], df["low"], df["close"]
    # qs-e1nu.24: positivity is a PRICE fact, not a universal one. A yield/rate LEVEL is
    # legitimately negative for years at a time (DE1Y 2092 negative days, FR3M 2127, ES3M 1913,
    # DE10Y 788 on the committed cross-market archive), so this assertion FAILed an entire era of
    # honest data. The ordering assertions below are NOT price-specific — high >= low holds for
    # any quantity with a daily range — so they stay on for every semantics.
    nonpos = (
        int((df[["open", "high", "low", "close"]] <= 0).any(axis=1).sum())
        if semantics == "price"
        else 0
    )
    # Scale the tolerance by the bar's own price level so it means the same thing at $3 and $600.
    tol = df[["open", "high", "low", "close"]].abs().max(axis=1) * _OHLC_RTOL
    hl = int((h < low - tol).sum())
    hi_viol = int((h < o - tol).sum() + (h < c - tol).sum())
    lo_viol = int((low > o + tol).sum() + (low > c + tol).sum())
    # What replaces positivity for a level: an absolute jump screen. It catches the shape the
    # positivity assertion was really guarding against on this kind of series — a 0.000 fake print
    # dropped into an otherwise-continuous curve — without asserting a sign the data never had.
    spikes = _level_spikes(c.to_numpy(dtype="float64")) if semantics == "level" else 0
    bad = nonpos + hl + hi_viol + lo_viol + spikes
    detail = {
        "nonpositive": nonpos,
        "high_lt_low": hl,
        "high_violations": hi_viol,
        "low_violations": lo_viol,
        "level_spikes": spikes,
    }
    if bad:
        return Check("ohlc_sanity", Severity.FAIL, f"{bad} OHLC integrity violations", detail)
    ok = (
        "high≥{open,close,low}, low≤all, prices>0"
        if semantics == "price"
        else "high≥{open,close,low}, low≤all, no out-and-back level spikes"
    )
    return Check("ohlc_sanity", Severity.OK, ok)


def _check_constant(df: pd.DataFrame, *, semantics: SeriesSemantics = "price") -> Check:
    if float(df["close"].std(ddof=0)) == 0.0:
        # qs-e1nu.24: a price that never moves is placeholder data; a RATE that never moves is a
        # central bank holding it there (ZIRP, a pegged policy corridor). Same statistic, opposite
        # meanings — so it stays reported, but on a level it is not fatal.
        sev = Severity.FAIL if semantics == "price" else Severity.WARN
        why = (
            "close never moves — degenerate / placeholder data"
            if semantics == "price"
            else "level never moves over this window — pegged, or a placeholder; check which"
        )
        return Check("constant_series", sev, why)
    return Check("constant_series", Severity.OK, "close has variance")


def _check_staleness(
    df: pd.DataFrame, max_run: int, *, semantics: SeriesSemantics = "price"
) -> Check:
    close = df["close"].to_numpy()
    # longest run of identical consecutive closes
    longest = _longest_equal_run(close)
    # qs-e1nu.24: a yield panel has no meaningful volume column (the archive carries zeros), so
    # "zero-volume bars" would be a 100% hit that says nothing. Drop the clause rather than
    # threshold around it — a criterion that is always true is not a criterion.
    zero_vol = int((df["volume"] == 0).sum()) if semantics == "price" else 0
    detail = {"longest_flat_close_run": longest, "zero_volume_bars": zero_vol}
    if longest > max_run:
        # Reported for BOTH semantics — #648's precedent is that a level audit stays loud and only
        # the *fatal* is disarmed on the price side. A pegged rate flat for months is worth saying
        # out loud; it is just not grounds to refuse the data.
        why = (
            "likely forward-filled / stale prints"
            if semantics == "price"
            else "flat run — pegged policy rate, or forward-filled; check which"
        )
        return Check(
            "staleness", Severity.WARN, f"{longest} identical consecutive closes — {why}", detail
        )
    if zero_vol > 0.05 * len(df):
        return Check(
            "staleness",
            Severity.WARN,
            f"{zero_vol} zero-volume bars ({zero_vol / len(df):.0%}) — non-trading days leaking in?",
            detail,
        )
    return Check("staleness", Severity.OK, "no long flat runs / excess zero-volume", detail)


def _check_quote_bounce(
    df: pd.DataFrame,
    *,
    warn_autocorr: float,
    fail_autocorr: float,
    max_weekend_share: float,
    weight_bearing: bool,
    daily: bool,
) -> Check:
    """Flag price series whose returns mean-revert — where reversal alpha may be phantom.

    ``_check_staleness`` catches a price that *stops moving*. This catches the opposite: a
    price that alternates. When prints bounce between bid and offer, or when a quotient of
    two stale legs is published as a "pair", successive returns are mechanically negatively
    correlated, and a reversal model earns a spectacular backtest by fading a bounce nobody
    can capture — the spread it would pay is the very thing generating the signal. Every
    statistical gate we own passes those series (PSR 1.00, PBO 0.00): the signal really is
    in the data, it just isn't in the market.

    **This check WARNs; it does not FAIL, and the reason is a genuine limit.** A single price
    series cannot distinguish "the market mean-reverts" from "the data is noisy" — both
    produce negative lag-1 autocorrelation and inflated variance, with the same functional
    form. Measured here: EODHD's ``EURUSD`` daily reads **-0.14**, and bars we cut ourselves
    from the same period's quote ticks read **+0.005** — a pure defect. And ``SPY`` daily
    reads **-0.1355** over 8 years, which is not a defect at all but the documented post-2000
    US index reversal regime. Identical statistic, opposite meanings. An earlier revision of
    this check FAILed on that number and would have blocked the most liquid instrument in the
    world; the threshold was not the problem, the inference was.

    So what this check does is name the ambiguity and say what resolves it: **a second,
    independent source, or the measured spread at the horizon traded.** Both are now
    available (``quant.data.tick.histdata`` and ``quote_bars``' ``spread_bps_median``), and
    the FX adjudication that motivated this check was decided by exactly that comparison, not
    by any single-series statistic.

    The one unambiguous tell does FAIL when weight bearing: a 24x5 instrument printing on a
    weekend. A Sunday "close" for spot FX is a fill or a synthesis, not a quote — EODHD's
    ``EURUSD`` carries 23% weekend rows. That is a fact about the calendar, not an inference
    about the market."""
    close = df["close"].astype(float)
    if len(close) < 60 or float(close.std(ddof=0)) == 0.0:
        return Check("quote_bounce", Severity.OK, "too few bars to assess", {"n": len(close)})
    ret = close.pct_change()
    ac = float(ret.autocorr(1)) if ret.notna().sum() > 50 else float("nan")
    detail: dict[str, Any] = {"lag1_autocorr": round(ac, 4) if ac == ac else None}

    if daily:
        dow = pd.to_datetime(df["ts"]).dt.dayofweek
        weekend = float((dow >= 5).mean())
        detail["weekend_row_share"] = round(weekend, 4)
        # Weekday-only autocorrelation isolates whether weekend prints ARE the artifact.
        if weekend > 0.0:
            wd = close[(dow < 5).to_numpy()].pct_change()
            if wd.notna().sum() > 50:
                detail["lag1_autocorr_weekday"] = round(float(wd.autocorr(1)), 4)

    # A weekend print on a 24x5 instrument is not an inference — it is a calendar fact.
    if daily and detail.get("weekend_row_share", 0.0) > max_weekend_share:
        return Check(
            "quote_bounce",
            Severity.FAIL if weight_bearing else Severity.WARN,
            f"{detail['weekend_row_share']:.0%} of rows land on a weekend — filled or "
            "synthesized prints, not quotes",
            detail,
        )
    if ac == ac and ac <= fail_autocorr:
        return Check(
            "quote_bounce",
            Severity.WARN,
            f"lag-1 return autocorrelation {ac:.3f} — strong mean reversion. This statistic "
            "CANNOT distinguish a real reversal regime from a noisy feed (SPY daily reads "
            "-0.14 and is genuine; EODHD EURUSD reads -0.14 and is a defect). Before "
            "trading a reversal here, reconcile against a second source or against the "
            "measured spread at the horizon traded",
            detail,
        )
    if ac == ac and ac <= warn_autocorr:
        return Check(
            "quote_bounce",
            Severity.WARN,
            f"lag-1 return autocorrelation {ac:.3f} — mild mean reversion; cost the reversal "
            "leg at the measured spread before believing it",
            detail,
        )
    return Check("quote_bounce", Severity.OK, "no bid-ask bounce signature", detail)


def _check_outliers(
    df: pd.DataFrame, max_abs: float, *, semantics: SeriesSemantics = "price"
) -> Check:
    """Bar-to-bar moves that look like bad ticks.

    qs-e1nu.24: the measure itself is semantics-dependent, not just its threshold.
    ``log(x_t / x_{t-1})`` is **undefined** the moment a level crosses zero (negative argument ->
    NaN, and a sign flip -> a ratio the log cannot represent), and even where it is defined it is
    meaningless: a bill yield going 0.05% -> 0.10% is a +69% log-return and an utterly ordinary
    Tuesday. A level is therefore screened on its **absolute** step, in its own units."""
    close = df["close"].to_numpy(dtype="float64")
    if semantics == "price":
        with np.errstate(divide="ignore", invalid="ignore"):
            move = np.log(close[1:] / close[:-1])
        threshold, label, unit = max_abs, f"|log-return|>{max_abs:.0%}", "threshold_abs_logret"
        blame = "bad ticks or unadjusted splits?"
    else:
        move = np.diff(close)
        threshold = _LEVEL_STEP_SCALES * _level_step_scale(close)
        label = f"|Δlevel|>{_LEVEL_STEP_SCALES:g}x the series' own median step"
        unit = "threshold_abs_level_step"
        blame = "misprint or a units change?"
    mask = np.abs(move) > threshold
    n = int(mask.sum())
    detail: dict[str, Any] = {unit: threshold, "n_outliers": n}
    if n:
        idx = np.where(mask)[0] + 1
        dates = [str(pd.Timestamp(df["ts"].iloc[int(i)]).date()) for i in idx[:5]]
        detail["sample_dates"] = dates
        return Check(
            "outliers", Severity.WARN, f"{n} bars with {label} — {blame} e.g. {dates}", detail
        )
    return Check("outliers", Severity.OK, f"no {label} jumps", detail)


def _check_basis_consistency(df: pd.DataFrame, max_abs_overnight_bias: float) -> Check:
    """OHLC columns must share ONE adjustment basis (qs-3qyx, the cadence-invariant panel
    contract's "adjustment seam" §2 — same-panel field-to-field basis agreement is NOT waivable).

    A vendor bug (or a stale cache predating a vendor-bug fix) can leave ``close`` on the
    adjusted basis (splits/dividends folded) while ``open``/``high``/``low`` stay raw
    as-traded prints. Mixing bases inside a close→open return then manufactures a
    "phantom dividend": qs-3qyx measured +120..+330 bps/DAY on ``.baseline_cache``
    SPY/QQQ/IWM/DIA from exactly this mismatch (a stale local cache written before commit
    8423f164 added the open/high/low rescale to ``EODHDEODSource(adjusted=True)`` — the
    fix landed at the source, but the already-cached historical rows were never rewritten
    since ``ensure_remote_baseline``/``load_bars`` only fetch missing head/tail gaps).

    Genuine overnight risk premium is real but small — published estimates for a
    broad-market ETF sit at low single-digit bps/day (SPY's documented overnight drift is
    on the order of ``+3..+5bps/day``, per the close-to-open anomaly literature). A median
    close→open return whose magnitude clears ``max_abs_overnight_bias`` (50bps/day
    default — ~10x the real effect, ~1/5 of the qs-3qyx bug's smallest observed magnitude)
    is not "unusually large overnight premium"; it is two columns disagreeing on what
    "price" means for the same bar. Median (not mean) so one large earnings-gap outlier
    cannot single-handedly trip the gate the way a persistent basis mismatch does."""
    close = df["close"].to_numpy(dtype="float64")
    open_ = df["open"].to_numpy(dtype="float64")
    if len(close) < 60:
        return Check(
            "ohlc_basis_consistency",
            Severity.OK,
            "too few bars to judge basis drift",
            {"n": len(close)},
        )
    with np.errstate(divide="ignore", invalid="ignore"):
        overnight = open_[1:] / close[:-1] - 1.0
    overnight = overnight[np.isfinite(overnight)]
    if len(overnight) < 60:
        return Check(
            "ohlc_basis_consistency",
            Severity.OK,
            "too few finite close→open returns to judge basis drift",
            {"n": len(overnight)},
        )
    med = float(np.median(overnight))
    detail = {"median_overnight_return": round(med, 5), "n": len(overnight)}
    if abs(med) > max_abs_overnight_bias:
        return Check(
            "ohlc_basis_consistency",
            Severity.FAIL,
            f"median close→open return {med:+.2%}/day (threshold {max_abs_overnight_bias:.2%}) "
            "— open/close disagree on adjustment basis (phantom-dividend artifact), not real "
            "overnight premium",
            detail,
        )
    return Check(
        "ohlc_basis_consistency", Severity.OK, f"median close→open return {med:+.3%}/day", detail
    )


def _check_ccxt_exchange_verified(
    source: str | None, exchange: str | None, *, weight_bearing: bool
) -> Check | None:
    """qs-ip49: ccxt wraps 150+ exchanges with no universal candle-timestamp convention (ccxt's
    own issue tracker, #2206/#3034 — some stamp candle OPEN, others CLOSE). qs-3jxz verified
    exactly one by live probe (okx — ``research/probes/qs-3jxz_okx_ts_probe.py``) and left every
    other exchange unshifted/unverified rather than guess; this is the "audit_bars-level reject
    for non-whitelisted ccxt exchanges" that PR (#599) flagged as a recommended follow-up once
    a source-identity channel existed. The whitelist is
    :data:`quant.data.sources.ccxt_src._OPEN_STAMPED_VERIFIED_EXCHANGES` (one constant, not a
    second copy here) — extend it only via the same live-probe method, never by assumption.

    Returns ``None`` when ``source`` isn't ``"ccxt"`` (nothing to check — the overwhelming
    majority of ``audit_bars`` calls are not crypto, and they should not carry a permanently
    inapplicable "OK" check) or ``exchange`` was not supplied at all (the caller has no identity
    to check, which is a caller gap, not a data-quality finding).

    ``weight_bearing`` decides the severity for an exchange NOT in the whitelist: ``True`` (a
    caller building/promoting a real book) FAILs — this data must not silently reach a decision.
    ``False`` (the default — research/exploration) WARNs instead: the ts convention is unknown,
    but rejecting outright would block ad-hoc/backtest exploration over data whose semantics
    just haven't been checked yet, which is a materially lower bar than putting real money
    behind it."""
    if source != "ccxt" or exchange is None:
        return None
    if exchange in _OPEN_STAMPED_VERIFIED_EXCHANGES:
        return Check(
            "ccxt_exchange_verified",
            Severity.OK,
            f"{exchange!r} candle-timestamp convention verified by live probe (qs-3jxz)",
            {"exchange": exchange},
        )
    severity = Severity.FAIL if weight_bearing else Severity.WARN
    path = (
        "weight-bearing" if weight_bearing else "exploration (pass weight_bearing=True to reject)"
    )
    return Check(
        "ccxt_exchange_verified",
        severity,
        f"{exchange!r} is not in ccxt's verified-timestamp whitelist "
        f"({sorted(_OPEN_STAMPED_VERIFIED_EXCHANGES)!r}) — candle open/close convention unknown "
        f"(ccxt #2206/#3034: no universal convention across its 150+ exchanges) — {path} path",
        {"exchange": exchange, "verified": sorted(_OPEN_STAMPED_VERIFIED_EXCHANGES)},
    )


def _check_freshness_and_regimes(df: pd.DataFrame, span_years: float) -> Check:
    lo, hi = df["ts"].min(), df["ts"].max()
    covered = [
        name
        for name, (s, e) in _STRESS.items()
        if lo <= pd.Timestamp(e, tz="UTC") and hi >= pd.Timestamp(s, tz="UTC")
    ]
    detail = {"start": str(lo.date()), "end": str(hi.date()), "stress_regimes_covered": covered}
    stale_days = (datetime.now(tz=UTC) - hi).days
    # A long history that stops well short of today is a truncated source (e.g. a
    # mirror frozen in 2018) — exactly the kind of dataset that hides 2020/2022.
    if span_years > 8 and stale_days > 540:
        return Check(
            "freshness_regimes",
            Severity.WARN,
            f"{span_years:.0f}y history but ends {hi.date()} ({stale_days // 365}y stale) — "
            f"truncated source, missing recent regimes. covered: {covered}",
            detail,
        )
    if span_years > 5 and not covered:
        return Check(
            "freshness_regimes",
            Severity.WARN,
            "5y+ span covers none of GFC/COVID/Hike stress windows — weak regime test",
            detail,
        )
    return Check(
        "freshness_regimes",
        Severity.OK,
        f"ends {hi.date()}, stress covered: {covered or 'none'}",
        detail,
    )


def _check_calendar_gaps(df: pd.DataFrame, symbol: Symbol) -> Check:
    cal_code = _calendar_code(symbol)
    if cal_code is None:
        return Check("calendar_gaps", Severity.OK, "no exchange calendar for market — skipped")
    try:
        import exchange_calendars as ec

        cal = ec.get_calendar(cal_code)
        present = set(df["ts"].dt.tz_convert("UTC").dt.date)
        # Clamp to the calendar's own coverage so history older than the calendar
        # (e.g. a 1950-start series vs XNYS from 2006) still checks the overlap
        # instead of skipping wholesale.
        lo = max(min(present), cal.first_session.date())
        hi = min(max(present), cal.last_session.date())
        if lo > hi:
            return Check("calendar_gaps", Severity.OK, "no overlap with calendar range — skipped")
        sessions = cal.sessions_in_range(lo, hi)
        expected = {s.date() for s in sessions}
        present = {d for d in present if lo <= d <= hi}
    except Exception as exc:  # calendar lookup is best-effort
        return Check("calendar_gaps", Severity.OK, f"calendar check skipped ({exc})")

    missing = expected - present
    extra = present - expected  # bars on non-session days (weekend/holiday)
    detail = {
        "calendar": cal_code,
        "expected_sessions": len(expected),
        "missing": len(missing),
        "extra_nonsession_bars": len(extra),
    }
    if expected and len(missing) > 0.25 * len(expected):
        return Check(
            "calendar_gaps",
            Severity.FAIL,
            f"{len(missing)} missing sessions ({len(missing) / len(expected):.0%} of {cal_code}) — "
            "series fundamentally broken / wrong calendar",
            detail,
        )
    if expected and len(missing) > 0.02 * len(expected):
        return Check(
            "calendar_gaps",
            Severity.WARN,
            f"{len(missing)} missing sessions ({len(missing) / len(expected):.1%} of {cal_code}) — holes in series",
            detail,
        )
    if extra:
        return Check(
            "calendar_gaps",
            Severity.WARN,
            f"{len(extra)} bars on non-trading days — bad timestamps / wrong calendar",
            detail,
        )
    return Check("calendar_gaps", Severity.OK, f"aligned to {cal_code} sessions", detail)


def _calendar_code(symbol: Symbol) -> str | None:
    try:
        cfg = market_config(symbol.market_full)
    except Exception:
        return None
    code = cfg.get("calendar")
    return str(code) if code else None


def _longest_equal_run(arr: npt.NDArray[Any]) -> int:
    if len(arr) == 0:
        return 0
    longest = run = 1
    for i in range(1, len(arr)):
        run = run + 1 if arr[i] == arr[i - 1] else 1
        longest = max(longest, run)
    return longest


# qs-kuuy.5: broad-universe-aware phantom-move gate.
# A hand-picked basket and a broad survivorship-free universe cannot use the same premise. In a
# small basket a single uncorroborated >threshold move is a genuine concern (unadjusted split), so
# stay conservative. In a broad universe scattered >threshold moves are INEVITABLE and real (IPO
# first days with no baseline, COVID-class crashes whose trailing volume is already elevated, 3x
# leveraged ETNs) — a true vendor adjustment LEAK is instead systematic: it clusters MANY names on
# the SAME corporate-action date. So above a breadth cutoff the gate FAILs only on a date-cluster
# (or a pervasive share), and downgrades idiosyncratic scatter to an informational WARN.
_IPO_HISTORY_MIN = 5  # <1 trading-week of prior sessions -> no baseline to corroborate (IPO)
_BROAD_UNIVERSE_MIN = 50  # >= this many names = broad survivorship-free universe, not a basket
_CLUSTER_MIN_ABS = 5  # absolute floor for "many names on one date" = a systematic leak
_CLUSTER_FRAC = 0.05  # ... or 5% of the universe sharing one date, whichever is larger
# an uncorroborated move in >= half the names is a pipeline failure, not scatter
_PERVASIVE_FRAC = 0.5


def _first_offense_dates(mask: pd.DataFrame, cols: list[str], limit: int = 10) -> dict[str, str]:
    """First offending date (YYYY-MM-DD) per name, capped at ``limit`` names for the report."""
    out: dict[str, str] = {}
    for col in cols[:limit]:
        col_mask = mask[col]
        out[str(col)] = str(col_mask[col_mask].index[0])[:10]
    return out


def _check_panel_field_basis_consistency(
    panels: Mapping[str, pd.DataFrame], max_abs_overnight_bias: float = 0.005
) -> Check:
    """Cross-field, panel-level generalization of :func:`_check_basis_consistency` (qs-3qyx
    delivered that check at the single-symbol ``audit_bars`` level only; the cadence-invariant
    panel contract's §2.4 requires the SAME statistic at the shape a cadence-invariance
    comparison actually consumes — a ``Mapping[str, DataFrame]`` panel, not one symbol's df).

    NOT a new definition: reuses :func:`_check_basis_consistency`'s own per-column open/close
    overnight-return statistic column-by-column, so "one column's basis check" and "the panel's
    basis check" cannot silently drift into two different definitions of what counts as a
    mismatch. **This check is unwaivable (§2.4)** — a cadence-invariance comparison MUST run
    this (via ``audit_panels(...).raise_if_failed()``) before trusting either side's panel; the
    only waivable case in the whole contract is §2.3 (stock intraday cadence across an ex-date),
    which is a completely separate axis from this one."""
    close = panels.get("close")
    open_ = panels.get("open")
    if close is None or open_ is None or close.empty or open_.empty:
        return Check(
            "panel_field_basis_consistency",
            Severity.OK,
            "no open/close panel pair to compare — nothing to check",
            {},
        )
    shared = [c for c in close.columns if c in open_.columns]
    bad: dict[str, dict[str, Any]] = {}
    for col in shared:
        sub = pd.DataFrame({"close": close[col], "open": open_[col]}).dropna()
        if sub.empty:
            continue
        col_check = _check_basis_consistency(sub, max_abs_overnight_bias)
        if col_check.severity is Severity.FAIL:
            bad[str(col)] = col_check.detail
    if bad:
        return Check(
            "panel_field_basis_consistency",
            Severity.FAIL,
            f"{len(bad)} of {len(shared)} columns disagree on open/close adjustment basis "
            "(phantom-dividend artifact, qs-3qyx) — not waivable (§2.4)",
            {"columns": sorted(bad)[:10]},
        )
    return Check(
        "panel_field_basis_consistency",
        Severity.OK,
        f"open/close adjustment basis consistent across {len(shared)} shared columns",
        {"n_columns": len(shared)},
    )


def audit_panels(
    panels: Mapping[str, pd.DataFrame],
    *,
    phantom_threshold: float = 0.5,
    real_volume_spike: float = 3.0,
    volume_window: int = 60,
    timeframe: str = "1d",
    max_abs_overnight_bias: float = 0.005,
) -> DataQualityReport:
    """Audit the wide ``(date x code)`` panels themselves — the default read path's gate.

    :func:`audit_bars` audits one symbol's series and :func:`audit_universe` a dict of them;
    this audits the *panel* shape that :func:`quant.data.panel.ohlcv_panels` actually returns,
    cheaply enough to run on every read. The headline check is
    **``panel_phantom_move``**: a |daily return| beyond ``phantom_threshold`` in a panel that is
    supposed to be *adjusted* means an unadjusted split/spinoff leaked in (the WMT 3:1 / MO
    Kraft-PMI class) — that is a FAIL, because every downstream return is then fiction.

    A survivorship-free panel necessarily also contains *real* >threshold moves (SIVB/FRC-class
    crashes, short squeezes) — those trade enormous volume, an adjustment artifact does not
    (qs-1i0). When a ``volume`` panel is present, a hit whose same-day volume is at least
    ``real_volume_spike`` x its trailing ``volume_window``-day median is reclassified as an
    informational ``panel_real_jump`` WARN instead of a FAIL. Missing/NaN volume on the move
    day is *not* exoneration — those hits keep the conservative FAIL, and without a ``volume``
    panel the behavior is exactly the pre-qs-1i0 gate.

    For a **broad survivorship-free universe** (>= ``_BROAD_UNIVERSE_MIN`` names) the FAIL-on-any
    premise is wrong: scattered uncorroborated >threshold moves are inevitable and real (qs-kuuy.5).
    A move whose name has fewer than ``_IPO_HISTORY_MIN`` prior sessions (an IPO with no baseline)
    is exempted; the remaining uncorroborated moves FAIL only when they are date-**clustered** (a
    systematic vendor adjustment leak lights up many names on the same corporate-action date) or
    pervasive, and otherwise downgrade to an informational ``panel_phantom_scattered`` WARN. A small
    basket (< ``_BROAD_UNIVERSE_MIN`` names) keeps the conservative any-uncorroborated-move FAIL.

    ``max_abs_overnight_bias`` threads through to :func:`_check_panel_field_basis_consistency`'s
    §2.4 open/close basis check — symmetric to :func:`audit_bars`'s own parameter of the same
    name at the single-symbol level. A caller that has already calibrated a non-default
    ``audit_bars`` threshold for a market/vendor no longer has to accept the panel-level check's
    hardcoded default just because it happens to run through this entry point instead.
    """
    close = panels.get("close")
    if close is None or close.empty:
        # an empty panel is a legitimate state (off-fornax, or a basket with nothing archived)
        # — the caller handles emptiness; the gate only fails on CORRUPT data, not absent data.
        return DataQualityReport(
            None, timeframe, 0, 0.0, [Check("panel_empty", Severity.WARN, "no close panel")]
        )

    checks: list[Check] = []
    n_rows, n_cols = close.shape

    # §2.4 (qs-spuj): same-panel field-to-field adjustment-basis agreement — unwaivable, always
    # runs regardless of universe size/basket vs. broad-universe branching below.
    checks.append(_check_panel_field_basis_consistency(panels, max_abs_overnight_bias))

    # universe size — a hand-picked single name is selection bias, not a basket result
    checks.append(
        Check(
            "panel_universe_size",
            Severity.WARN if n_cols < 5 else Severity.OK,
            f"{n_cols} names",
            {"n_names": n_cols},
        )
    )

    dead = [str(c) for c in close.columns if close[c].isna().all()]
    if dead:
        checks.append(
            Check(
                "panel_all_nan_columns",
                Severity.WARN,
                f"{len(dead)} all-NaN columns (no data for those names)",
                {"columns": dead[:10]},
            )
        )

    nonpos = close.le(0).any()
    bad_cols = [str(c) for c in nonpos[nonpos].index]
    if bad_cols:
        checks.append(
            Check(
                "panel_nonpositive",
                Severity.FAIL,
                f"{len(bad_cols)} columns have close <= 0 (bad vendor print)",
                {"columns": bad_cols[:10]},
            )
        )

    # fill_method=None (NOT pandas' padding default): a PIT-membership panel NaNs out a name's
    # cells for every date it was not an index member, and pandas' default pct_change forward-
    # fills those gaps — so a name RE-ENTERING the index (e.g. the semi-annual CSI rebalance)
    # computes re-entry_close / last_pre-exit_close - 1, a huge multi-period return that is a
    # phantom (qs-kuuy.4: cn hs300+zz500 lit up every July/Dec rebalance with +1000%-class
    # "moves" although the raw prices traded continuously). A return across a mask gap is not a
    # return; leaving it NaN also matches how every factor here computes returns.
    rets = close.pct_change(fill_method=None)
    # >= not >: an unadjusted 2:1 split on a round price is EXACTLY -50% (the qs-1i0 NBL
    # case, 34.50 -> 17.25) and a strict inequality lets it walk straight through the gate.
    hits = rets.abs() >= phantom_threshold
    if bool(hits.to_numpy().any()):
        # volume corroboration (qs-1i0): a spike-volume hit is a real market event, not an
        # adjustment artifact. Computed only when a volume panel is aligned to the close panel.
        # qs-yhs1: the detector here and the date-local repairer in ``quant.data.artifacts``
        # share ONE implementation, so what this gate calls an artifact is exactly what the
        # cleaner repairs — the two cannot drift into different definitions of "artifact".
        corroborated = volume_corroborated(
            close,
            panels.get("volume"),
            hits,
            real_volume_spike=real_volume_spike,
            volume_window=volume_window,
        )

        # IPO / short-history exemption (qs-kuuy.5): a name with fewer than _IPO_HISTORY_MIN prior
        # traded sessions (a fresh IPO — CHWY/CRWD first days) has NO trailing baseline to
        # corroborate against, so a big early move can be neither proven a market event nor a vendor
        # artifact. Exempt it (info), never conservative-FAIL it — this also subsumes the NaN
        # trailing-volume-median case the pre-fix ``med.gt(0)`` wrongly funnelled into the artifact
        # bucket. Uses the close panel so it holds even with no volume panel.
        trailing_obs = close.notna().shift(1).rolling(volume_window, min_periods=1).sum()
        ipo_exempt = hits & (trailing_obs < _IPO_HISTORY_MIN)

        artifact = hits & ~corroborated & ~ipo_exempt
        real = hits & corroborated

        real_cols = [str(c) for c in close.columns if bool(real[c].to_numpy().any())]
        artifact_cols = [str(c) for c in close.columns if bool(artifact[c].to_numpy().any())]
        n_artifact = len(artifact_cols)
        n_exempt = int(ipo_exempt.any(axis=0).to_numpy().sum())

        if real_cols:
            checks.append(
                Check(
                    "panel_real_jump",
                    Severity.WARN,
                    f"|daily return| > {phantom_threshold:.0%} in {len(real_cols)} names "
                    f"but volume >= {real_volume_spike:g}x trailing median — real market event "
                    "(crash/squeeze), kept in the panel",
                    {"first_dates": _first_offense_dates(real, real_cols)},
                )
            )
        if n_exempt:
            checks.append(
                Check(
                    "panel_phantom_ipo_exempt",
                    Severity.OK,
                    f"{n_exempt} name(s) had a >{phantom_threshold:.0%} move with "
                    f"<{_IPO_HISTORY_MIN} prior sessions (IPO/short-history) — no baseline to "
                    "corroborate, exempted (neither real jump nor phantom artifact)",
                    {"n_names": n_exempt},
                )
            )

        # A true unadjusted-split / spinoff LEAK is systematic: a vendor adjustment failure lights
        # up MANY names on the SAME corporate-action date. Real small-cap / ETN / crash volatility
        # scatters idiosyncratically across dates. So in a broad universe FAIL only on a date
        # cluster (or a pervasive share); a small basket keeps the conservative any-move FAIL.
        per_date = artifact.sum(axis=1)
        max_cluster = int(per_date.max()) if len(per_date) else 0
        cluster_threshold = max(_CLUSTER_MIN_ABS, int(np.ceil(_CLUSTER_FRAC * n_cols)))
        narrow = n_cols < _BROAD_UNIVERSE_MIN
        clustered = max_cluster >= cluster_threshold
        pervasive = n_artifact >= _PERVASIVE_FRAC * n_cols

        if n_artifact == 0:
            checks.append(
                Check(
                    "panel_phantom_move",
                    Severity.OK,
                    "all large moves volume-corroborated, IPO-exempt, or scattered real events",
                )
            )
        elif narrow or clustered or pervasive:
            if clustered:
                reason = f"cluster of {max_cluster} names on one date (systematic adjustment leak)"
            elif pervasive:
                reason = f"{n_artifact} of {n_cols} names (pervasive)"
            else:
                reason = f"narrow {n_cols}-name basket (cannot distinguish from a leak)"
            checks.append(
                Check(
                    "panel_phantom_move",
                    Severity.FAIL,
                    f"|daily return| > {phantom_threshold:.0%} without a volume spike in "
                    f"{n_artifact} name(s) — {reason}: an unadjusted split/spinoff leaked into "
                    "an adjusted panel",
                    {"first_dates": _first_offense_dates(artifact, artifact_cols)},
                )
            )
        else:
            n_dates = int((per_date > 0).to_numpy().sum())
            checks.append(
                Check(
                    "panel_phantom_move",
                    Severity.OK,
                    "large moves scattered across dates — no systematic adjustment leak",
                )
            )
            checks.append(
                Check(
                    "panel_phantom_scattered",
                    Severity.WARN,
                    f"{n_artifact} names have an uncorroborated |return| > {phantom_threshold:.0%} "
                    f"scattered across {n_dates} dates (max {max_cluster}/date) — real "
                    "small-cap/ETN/crash volatility in a broad survivorship-free universe, kept",
                    {"first_dates": _first_offense_dates(artifact, artifact_cols)},
                )
            )
    else:
        checks.append(Check("panel_phantom_move", Severity.OK, "no phantom moves"))

    span = (n_rows / 252.0) if n_rows else 0.0
    return DataQualityReport(None, timeframe, n_rows, round(span, 2), checks)
