"""Store-wide data health: the other half of :mod:`quant.data.quality`.

``audit_bars`` audits one series from one source. This module adds the checks
that need *two* views of the truth or the *whole* store:

* :func:`cross_source_reconcile` — align two sources' close-to-close **returns**
  (not price levels: different adjustment policies show up as return divergence
  around ex-div/split dates) and flag systematic mismatch.
* :func:`detect_scale_break` — a persistent ~x-k level rescaling (the ``^TNX``
  x10 class of vendor bug), distinguished from a one-day bad-tick spike.
* :func:`check_schema_drift` — column set / dtype drift vs the bars contract.
* :func:`pit_violations` — data-level lookahead detector for point-in-time
  fundamentals panels (a value visible before its publication date).
* :func:`health_report` — run :func:`~quant.data.quality.audit_bars` plus the
  applicable drift checks over every symbol in a :class:`BarStore` and
  aggregate one structured report.

All verdicts reuse the :class:`~quant.data.quality.Severity` vocabulary so a
health report reads exactly like a quality report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from quant.data.quality import Check, Severity


@dataclass
class ReconcileReport:
    """Cross-source return reconciliation for one symbol."""

    verdict: Severity
    message: str
    n_overlap: int
    start: pd.Timestamp | None
    end: pd.Timestamp | None
    correlation: float
    max_abs_diff: float
    n_divergent: int
    divergent_dates: list[str]
    threshold: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "message": self.message,
            "n_overlap": self.n_overlap,
            "start": str(self.start.date()) if self.start is not None else None,
            "end": str(self.end.date()) if self.end is not None else None,
            "correlation": round(self.correlation, 6),
            "max_abs_diff": round(self.max_abs_diff, 6),
            "n_divergent": self.n_divergent,
            "divergent_dates": self.divergent_dates,
            "threshold": self.threshold,
        }


def _to_returns(x: pd.DataFrame | pd.Series) -> pd.Series:
    """Close-to-close returns indexed by ts; a Series is taken as returns already."""
    if isinstance(x, pd.Series):
        return x.dropna()
    close = pd.Series(x["close"].to_numpy(), index=pd.DatetimeIndex(x["ts"]))
    return close.pct_change().dropna()


def cross_source_reconcile(
    a: pd.DataFrame | pd.Series,
    b: pd.DataFrame | pd.Series,
    *,
    threshold: float = 0.002,
    min_overlap: int = 20,
    fail_count: int = 3,
    corr_warn: float = 0.995,
    corr_fail: float = 0.98,
) -> ReconcileReport:
    """Compare two sources for the same symbol on close-to-close returns.

    Accepts two bars DataFrames (``ts``/``close``) or two return Series. Returns —
    not price levels — are compared because differing adjustment policies (one
    vendor dividend-adjusted, one not) leave levels nearly equal but inject a
    dividend-sized return divergence on every ex-div date. ``fail_count``
    divergent days (default 3) is treated as a systematic adjustment mismatch.
    """
    ra, rb = _to_returns(a), _to_returns(b)
    joined = pd.concat([ra, rb], axis=1, join="inner", keys=["a", "b"]).dropna()
    n = len(joined)
    if n < min_overlap:
        return ReconcileReport(
            verdict=Severity.FAIL,
            message=f"insufficient overlap: {n} common return observations (< {min_overlap})",
            n_overlap=n,
            start=joined.index.min() if n else None,
            end=joined.index.max() if n else None,
            correlation=float("nan"),
            max_abs_diff=float("nan"),
            n_divergent=0,
            divergent_dates=[],
            threshold=threshold,
        )

    diff = (joined["a"] - joined["b"]).abs()
    corr = float(joined["a"].corr(joined["b"]))
    divergent = diff[diff > threshold]
    n_div = len(divergent)
    dates = [str(pd.Timestamp(d).date()) for d in divergent.index[:10]]

    if n_div >= fail_count or corr < corr_fail:
        verdict = Severity.FAIL
        message = (
            f"{n_div} days with |return diff|>{threshold:.2%} (corr={corr:.4f}) — "
            f"systematic adjustment-policy mismatch, e.g. {dates[:5]}"
        )
    elif n_div > 0 or corr < corr_warn:
        verdict = Severity.WARN
        message = (
            f"{n_div} divergent days (corr={corr:.4f}) — isolated tick difference, inspect dates"
        )
    else:
        verdict = Severity.OK
        message = f"returns agree on {n} common days (corr={corr:.4f})"

    return ReconcileReport(
        verdict=verdict,
        message=message,
        n_overlap=n,
        start=joined.index.min(),
        end=joined.index.max(),
        correlation=corr,
        max_abs_diff=float(diff.max()),
        n_divergent=n_div,
        divergent_dates=dates,
        threshold=threshold,
    )


def detect_scale_break(series: pd.Series, *, factor: float = 5.0, persist: int = 5) -> Check:
    """Detect a sudden *persistent* level rescaling (a vendor silently changing units).

    A jump of ~x-``factor`` that PERSISTS (median of the next ``persist`` values stays
    at the new scale vs the previous ``persist``) is a scale break — the ``^TNX`` x10
    class of bug. A jump that reverts next bar is a bad tick, not a break: it is
    counted separately as a spike (WARN) so it never masquerades as a unit change.
    """
    m = series.dropna().abs()
    m = m[m > 1e-12]
    if len(m) < 3:
        return Check(
            "scale_break", Severity.OK, "series too short for scale-break detection — skipped"
        )
    vals = m.to_numpy(dtype=float)
    ratios = vals[1:] / vals[:-1]
    candidates = np.where((ratios >= factor) | (ratios <= 1.0 / factor))[0] + 1

    breaks: list[dict[str, Any]] = []
    n_spikes = 0
    for i in candidates:
        before = np.median(vals[max(0, i - persist) : i])
        after_window = vals[i : i + persist]
        if len(after_window) < 2:  # a jump on the last bar can't be confirmed persistent
            n_spikes += 1
            continue
        after = np.median(after_window)
        level_ratio = float(after / before)
        if level_ratio >= factor or level_ratio <= 1.0 / factor:
            breaks.append({"date": str(pd.Timestamp(m.index[i]).date()), "ratio": level_ratio})
        else:
            n_spikes += 1

    detail: dict[str, Any] = {"factor_threshold": factor, "breaks": breaks, "n_spikes": n_spikes}
    if breaks:
        first = breaks[0]
        return Check(
            "scale_break",
            Severity.FAIL,
            f"{len(breaks)} persistent level rescaling(s), e.g. x{first['ratio']:.1f} on "
            f"{first['date']} — vendor unit change (the ^TNX x10 class of bug)",
            detail,
        )
    if n_spikes:
        return Check(
            "scale_break",
            Severity.WARN,
            f"{n_spikes} spike-and-revert jump(s) >= x{factor:g} — bad ticks, not a unit change",
            detail,
        )
    return Check("scale_break", Severity.OK, f"no persistent >= x{factor:g} level shifts", detail)


#: The documented bars contract: column -> dtype kind (see :func:`check_schema_drift`).
BARS_SCHEMA: dict[str, str] = {
    "ts": "datetime_tz",
    "open": "numeric",
    "high": "numeric",
    "low": "numeric",
    "close": "numeric",
    "volume": "numeric",
}


def _dtype_kind_ok(s: pd.Series, kind: str) -> bool:
    if kind == "datetime_tz":
        return bool(pd.api.types.is_datetime64_any_dtype(s)) and s.dt.tz is not None
    if kind == "numeric":
        return bool(pd.api.types.is_numeric_dtype(s)) and not pd.api.types.is_bool_dtype(s)
    raise ValueError(f"unknown dtype kind {kind!r}")


def check_schema_drift(df: pd.DataFrame, expected_columns: dict[str, str] | None = None) -> Check:
    """Column-set / dtype drift vs the documented bars contract.

    ``expected_columns`` maps column name -> dtype kind (``"datetime_tz"`` or
    ``"numeric"``); default is the canonical bars contract (``BARS_SCHEMA``).
    Missing columns or a dtype change (a vendor shipping strings where floats
    lived) FAIL; unexpected extra columns WARN — they signal an upstream format
    change even when the contract columns still parse.
    """
    expected = BARS_SCHEMA if expected_columns is None else expected_columns
    missing = [c for c in expected if c not in df.columns]
    extra = [c for c in df.columns if c not in expected]
    mismatches: list[dict[str, str]] = [
        {"column": c, "dtype": str(df[c].dtype), "expected": kind}
        for c, kind in expected.items()
        if c in df.columns and not _dtype_kind_ok(df[c], kind)
    ]
    detail: dict[str, Any] = {"missing": missing, "extra": extra, "dtype_mismatches": mismatches}
    if missing or mismatches:
        parts = []
        if missing:
            parts.append(f"missing columns {missing}")
        if mismatches:
            parts.append(
                "dtype drift " + ", ".join(f"{m['column']}: {m['dtype']}" for m in mismatches)
            )
        return Check("schema_drift", Severity.FAIL, "; ".join(parts), detail)
    if extra:
        return Check(
            "schema_drift",
            Severity.WARN,
            f"unexpected extra columns {extra} — upstream format changed",
            detail,
        )
    return Check("schema_drift", Severity.OK, "columns and dtypes match the bars contract", detail)


def _naive(idx: pd.Series | pd.DatetimeIndex) -> pd.Series | pd.DatetimeIndex:
    """Strip tz (as UTC) so panel dates and filed dates compare on one axis."""
    if isinstance(idx, pd.DatetimeIndex):
        return idx.tz_convert("UTC").tz_localize(None) if idx.tz is not None else idx
    dt = pd.to_datetime(idx)
    if getattr(dt.dt, "tz", None) is not None:
        return dt.dt.tz_convert("UTC").dt.tz_localize(None)
    return dt


def pit_violations(
    records: pd.DataFrame,
    panel: pd.DataFrame | None = None,
    *,
    ticker_col: str = "ticker",
    value_col: str = "value",
    filed_col: str = "filed_date",
    asof_col: str = "as_of",
    rtol: float = 1e-9,
) -> pd.DataFrame:
    """Data-level lookahead detector: values visible before their publication date.

    Two forms:

    * ``pit_violations(records)`` — ``records`` carries both the publication date
      (``filed_col``) and the as-of date a panel builder assigned (``asof_col``);
      any row with ``as_of < filed_date`` is a violation.
    * ``pit_violations(records, panel)`` — reconstruct the check for a wide
      ``(dates x tickers)`` panel: a cell showing a value whose EARLIEST filing
      for that ticker is after the panel date could not have been public — the
      exact bug a period_end-aligned (instead of filed_date-aligned) builder
      produces. Values not present in ``records`` at all are ignored (this stays
      a conservative, sure-violation detector).

    Returns the violating rows as ``[ticker, as_of, value, filed_date]``
    (empty frame = PIT-clean).
    """
    out_cols = [ticker_col, asof_col, value_col, filed_col]

    if panel is None:
        filed = _naive(records[filed_col])
        asof = _naive(records[asof_col])
        bad = records[asof.to_numpy() < filed.to_numpy()]
        return bad[out_cols].reset_index(drop=True)

    rows: list[dict[str, Any]] = []
    dates = pd.DatetimeIndex(_naive(pd.DatetimeIndex(panel.index)))
    for ticker in panel.columns:
        rec_t = records[records[ticker_col] == str(ticker)]
        if rec_t.empty:
            continue
        rec_vals = rec_t[value_col].to_numpy(dtype=float)
        rec_filed = pd.DatetimeIndex(_naive(rec_t[filed_col])).to_numpy()
        col = panel[ticker]
        mask = col.notna().to_numpy()
        if not mask.any():
            continue
        vals = col.to_numpy(dtype=float)[mask]
        cell_dates = dates[mask]
        # earliest filing per unique panel value (unique-value count ~ #filings, small)
        first_filed: dict[float, np.datetime64] = {}
        for v in np.unique(vals):
            hit = np.isclose(rec_vals, v, rtol=rtol)
            if hit.any():
                first_filed[float(v)] = rec_filed[hit].min()
        for d, v in zip(cell_dates, vals, strict=True):
            filed_at = first_filed.get(float(v))
            if filed_at is not None and np.datetime64(d) < filed_at:
                rows.append(
                    {
                        ticker_col: str(ticker),
                        asof_col: pd.Timestamp(d),
                        value_col: float(v),
                        filed_col: pd.Timestamp(filed_at),
                    }
                )
    if not rows:
        return pd.DataFrame(columns=out_cols)
    return (
        pd.DataFrame(rows, columns=out_cols)
        .sort_values([ticker_col, asof_col])
        .reset_index(drop=True)
    )


@dataclass
class SymbolHealth:
    """One symbol's aggregated verdict across audit + drift checks."""

    symbol: str
    verdict: Severity
    n_bars: int
    span_years: float
    first_fail: str | None
    checks: list[Check] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "verdict": self.verdict.value,
            "n_bars": self.n_bars,
            "span_years": round(self.span_years, 2),
            "first_fail": self.first_fail,
        }


@dataclass
class HealthReport:
    """Store-wide aggregate: per-symbol verdicts + summary counts."""

    timeframe: str
    results: list[SymbolHealth]

    @property
    def ok(self) -> bool:
        return all(r.verdict is not Severity.FAIL for r in self.results)

    @property
    def worst(self) -> Severity:
        if any(r.verdict is Severity.FAIL for r in self.results):
            return Severity.FAIL
        if any(r.verdict is Severity.WARN for r in self.results):
            return Severity.WARN
        return Severity.OK

    @property
    def counts(self) -> dict[str, int]:
        c = {s.value: 0 for s in Severity}
        for r in self.results:
            c[r.verdict.value] += 1
        return c

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame([r.to_dict() for r in self.results])

    def format(self) -> str:
        glyph = {Severity.OK: "✓", Severity.WARN: "⚠", Severity.FAIL: "✗"}
        c = self.counts
        head = (
            f"HealthReport[{self.timeframe}] {self.worst.value.upper()} — "
            f"{len(self.results)} symbols: {c['ok']} ok / {c['warn']} warn / {c['fail']} fail"
        )
        width = max((len(r.symbol) for r in self.results), default=0)
        lines = [head] + [
            (
                f"  {glyph[r.verdict]} {r.symbol:<{width}}  {r.verdict.value:<4}  "
                f"{r.n_bars:>6d} bars  {r.first_fail or ''}"
            ).rstrip()
            for r in self.results
        ]
        return "\n".join(lines)


def _worst(checks: list[Check]) -> Severity:
    if any(c.severity is Severity.FAIL for c in checks):
        return Severity.FAIL
    if any(c.severity is Severity.WARN for c in checks):
        return Severity.WARN
    return Severity.OK


def health_report(
    store: Any, symbols: list[str] | None = None, timeframe: str = "1d"
) -> HealthReport:
    """Run :func:`~quant.data.quality.audit_bars` + the drift checks over a store.

    ``store`` is any :class:`~quant.data.storage.base.BarStore`; when ``symbols`` is
    omitted the store must expose ``symbols()`` (CsvBarStore / DuckDBStore both do).
    Per symbol: the full single-source audit, plus :func:`check_schema_drift` and
    :func:`detect_scale_break` on the close — the vendor-side failure modes a
    per-series audit can't name. No network: reads only what the store holds.
    """
    from quant.core.symbols import Symbol
    from quant.data.quality import audit_bars

    if symbols is None:
        lister = getattr(store, "symbols", None)
        if lister is None:
            raise ValueError("store has no symbols() enumeration — pass symbols=[...] explicitly")
        symbols = list(lister())

    results: list[SymbolHealth] = []
    for s in symbols:
        sym = Symbol.parse(s) if "." in s else None
        df = store.read_bars(sym, timeframe) if sym is not None else pd.DataFrame()
        rep = audit_bars(df, symbol=sym, timeframe=timeframe)
        checks = list(rep.checks)
        if not df.empty:
            checks.append(check_schema_drift(df))
            checks.append(
                detect_scale_break(
                    pd.Series(df["close"].to_numpy(), index=pd.DatetimeIndex(df["ts"]))
                )
            )
        first_fail = next((c.name for c in checks if c.severity is Severity.FAIL), None)
        results.append(
            SymbolHealth(
                symbol=s,
                verdict=_worst(checks),
                n_bars=len(df),
                span_years=rep.span_years,
                first_fail=first_fail,
                checks=checks,
            )
        )
    return HealthReport(timeframe=timeframe, results=results)
