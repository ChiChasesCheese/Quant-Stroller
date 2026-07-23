"""Overnight-anomaly **execution shapes** — the seam that decides whether the edge survives cost.

The overnight (close→open) premium is one of the most replicated equity anomalies
(Kelly-Clark 2011, Lou-Polk-Skouras 2019): essentially the whole equity risk premium is
earned while the market is shut, and the intraday session is flat-to-negative. Gross of
cost it is not in doubt. What kills it is **execution shape**: the naive book round-trips
twice a day (buy the close, sell the open), so a 22-year, 252-bar/yr hold pays ~504 sides
of cost per year. At 1 bp a side that is ~5%/yr of drag against a ~3.4 bp/day gross edge.

So the only interesting questions are shape questions, and this module owns them:

* :func:`session_returns` — the *basis-safe* close→open / open→close decomposition.
* :func:`adjustment_audit` — the machine gate against the classic landmine: an
  **unadjusted open** mixed with an **adjusted close** manufactures a gigantic fake
  overnight return (the adjustment factor itself). Never compute an overnight return
  without running this first.
* :class:`ExecutionShape` + :func:`shape_book` — the three deployable shapes:
  ``plain`` (round-trip every day), ``carry`` (stay long through the intraday session
  when tonight's hold follows last night's — turnover collapses to per-episode), and
  ``short_intraday`` (long overnight, short the day session; nets beta, doubles sides).
* :func:`breakeven_one_way_bps` — the single most decision-relevant number: the one-way
  cost at which the shape's net return crosses zero.

Everything is expressed as (date x code) panels of **gross session returns** plus a binary
hold ``state``; the shaping math is pure and unit-testable on synthetic panels, and
:func:`shape_book` returns a per-name *unit* net-return panel designed to be fed straight
into ``run_experiment`` as a synthetic close series (cost baked in, ``fee_bps=0.0``), so
the vectorized research gate and the live execution leg can be charged the *same* cost —
the inconsistency that made this family's one PASS a zero-cost artifact.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

__all__ = [
    "SHAPES",
    "AdjustmentAuditError",
    "ExecutionShape",
    "SessionReturns",
    "ShapedBook",
    "adjustment_audit",
    "annualized_turnover",
    "breakeven_one_way_bps",
    "hold_state",
    "session_returns",
    "shape_book",
]


class AdjustmentAuditError(RuntimeError):
    """The open/close panels are not on one adjustment basis — refuse to fabricate an anomaly."""


@dataclass(frozen=True)
class SessionReturns:
    """The two-session decomposition of a daily bar, on one adjustment basis.

    ``overnight[t] = open[t] / close[t-1] - 1``; ``intraday[t] = close[t] / open[t] - 1``;
    ``total[t] = close[t] / close[t-1] - 1``. By construction
    ``(1+overnight)(1+intraday) == 1+total`` — which is why that identity is *not* a basis
    check (it holds even when the bases are mixed). Use :func:`adjustment_audit` instead.
    """

    overnight: pd.DataFrame
    intraday: pd.DataFrame
    total: pd.DataFrame


def session_returns(open_px: pd.DataFrame, close_px: pd.DataFrame) -> SessionReturns:
    """Split aligned (date x code) open/close panels into overnight / intraday / total.

    Both panels must already be on the **same** adjustment basis (e.g. EODHD
    ``open * adjusted_close / close`` against ``adjusted_close``, which is what
    ``quant.data.raw.raw_bars(basis="adjusted")`` produces). Non-finite ratios become NaN.
    """
    common_idx = open_px.index.intersection(close_px.index)
    common_cols = open_px.columns.intersection(close_px.columns)
    o = open_px.loc[common_idx, common_cols].astype(float)
    c = close_px.loc[common_idx, common_cols].astype(float)
    inf = [np.inf, -np.inf]
    overnight = (o / c.shift(1) - 1.0).replace(inf, np.nan)
    intraday = (c / o - 1.0).replace(inf, np.nan)
    total = c.pct_change(fill_method=None).replace(inf, np.nan)
    return SessionReturns(overnight=overnight, intraday=intraday, total=total)


def adjustment_audit(
    open_px: pd.DataFrame,
    close_px: pd.DataFrame,
    *,
    max_abs_mean_overnight: float = 0.005,
    warn_abs_mean_overnight: float = 0.001,
    max_log_ratio_drift_per_year: float = 0.005,
    tail: int = 60,
    raise_on_fail: bool = False,
) -> dict[str, object]:
    """Machine gate: are ``open`` and ``close`` on ONE adjustment basis?

    This is the single most important check in overnight research. ``EODHDEODSource``
    (and therefore the ``.baseline_cache/`` bars written by ``quant.data.provision``)
    returns ``adjusted_close`` **with a raw, un-rescaled open/high/low** — mixing them
    fabricates the adjustment factor itself as overnight P&L. Measured magnitude on
    2005-2026 EODHD (fornax): SPY's overnight mean goes from ``+3.37 bp/day`` to
    ``+2114 bp/day`` and its Sharpe from ``0.75`` to ``23.0``. ``quant.data.raw.raw_bars
    (basis="adjusted")`` does it correctly (rescales OHL by ``adjusted_close/close``);
    prefer that loader and run this audit anyway.

    Two independent checks, both cheap and both decisive:

    1. **log(open/close) drift.** If ``open`` is the raw as-traded print while ``close`` is
       adjusted, ``open/close`` equals the reciprocal of the cumulative adjustment factor,
       which trends monotonically toward 1 over the sample. A clean panel has essentially
       zero drift (measured: ~0.006 %/yr on SPY); a mixed panel drifts by the dividend
       yield and jumps by whole split ratios.
    2. **mean overnight magnitude.** A real broad-ETF overnight mean is 2-5 bp/day.
       ``max_abs_mean_overnight`` (default 50 bp/day) is the **abort** threshold — nothing
       legitimate is anywhere near it; ``warn_abs_mean_overnight`` (10 bp/day) records an
       advisory for single names that can honestly run hot.

    Returns a per-code report plus ``{"ok": bool, "failures": [...], "warnings": [...]}``.
    With ``raise_on_fail=True`` a failure raises :class:`AdjustmentAuditError` — wire that
    into every real-data run so a bad panel aborts instead of printing a fake Sharpe.
    """
    sr = session_returns(open_px, close_px)
    o = open_px.loc[sr.overnight.index, sr.overnight.columns].astype(float)
    c = close_px.loc[sr.overnight.index, sr.overnight.columns].astype(float)
    log_ratio = np.log(o / c).replace([np.inf, -np.inf], np.nan)
    years = max((sr.overnight.index[-1] - sr.overnight.index[0]).days / 365.25, 1e-9)

    per_code: dict[str, dict[str, float]] = {}
    failures: list[str] = []
    warnings: list[str] = []
    for code in sr.overnight.columns:
        lr = log_ratio[code].dropna()
        on = sr.overnight[code].dropna()
        if len(lr) < 2 * tail or on.empty:
            continue
        drift = float((lr.iloc[-tail:].mean() - lr.iloc[:tail].mean()) / years)
        mean_on = float(on.mean())
        # a split mishandled inside ONE basis shows up as a lone monster print
        worst = float(on.abs().max())
        per_code[str(code)] = {
            "log_open_close_drift_per_year": drift,
            "mean_overnight_per_day": mean_on,
            "max_abs_overnight": worst,
            "n_abs_overnight_gt_50pct": float((on.abs() > 0.5).sum()),
        }
        if abs(drift) > max_log_ratio_drift_per_year:
            failures.append(
                f"{code}: log(open/close) drifts {drift:+.2%}/yr "
                f"(> {max_log_ratio_drift_per_year:.2%}) — open and close look mixed-basis"
            )
        if abs(mean_on) > max_abs_mean_overnight:
            failures.append(
                f"{code}: mean overnight {mean_on:+.3%}/day "
                f"(> {max_abs_mean_overnight:.3%}) — implausible, suspect adjustment"
            )
        elif abs(mean_on) > warn_abs_mean_overnight:
            warnings.append(f"{code}: mean overnight {mean_on:+.3%}/day runs hot (advisory)")
    report: dict[str, object] = {
        "ok": not failures,
        "failures": failures,
        "warnings": warnings,
        "n_codes_checked": len(per_code),
        "thresholds": {
            "max_abs_mean_overnight": max_abs_mean_overnight,
            "warn_abs_mean_overnight": warn_abs_mean_overnight,
            "max_log_ratio_drift_per_year": max_log_ratio_drift_per_year,
        },
        "per_code": per_code,
    }
    if failures and raise_on_fail:
        raise AdjustmentAuditError("; ".join(failures[:6]))
    return report


def hold_state(
    overnight: pd.DataFrame,
    *,
    window: int = 40,
    quantile: float = 0.0,
    quantile_window: int = 252,
) -> pd.DataFrame:
    """Causal 0/1 overnight-hold gate: trailing ``window``-day overnight momentum.

    ``state[t]`` is decided using overnight returns **through day t** and is the position
    held over the night ``t -> t+1`` (the close of day ``t`` is when it is established), so
    it is strictly causal for the ``overnight[t+1]`` it earns.

    ``quantile > 0`` is the turnover-reduction knob: instead of "momentum positive", demand
    momentum above its own trailing ``quantile_window`` quantile — fewer, stronger nights.
    """
    if not 0.0 <= quantile < 1.0:
        raise ValueError(f"quantile must be in [0, 1), got {quantile}")
    mom = overnight.rolling(window, min_periods=window).sum()
    if quantile <= 0.0:
        gate = mom > 0.0
    else:
        thresh = mom.rolling(quantile_window, min_periods=window).quantile(quantile)
        gate = (mom > 0.0) & (mom > thresh)
    return gate.fillna(False).astype(float)


@dataclass(frozen=True)
class ExecutionShape:
    """How the overnight hold is actually executed — the axis that decides cost survival.

    * ``plain`` — flat all day, long all night. Two sides every held day (~504 sides/yr).
    * ``carry`` — when tonight's hold follows last night's, **do nothing at the open**:
      stay long through the intraday session. Two sides per *episode*, not per day. Pays
      the (near-zero, historically slightly negative) intraday return in exchange.
    * ``short_intraday`` — long overnight AND short the day session in the same name.
      Nets out most of the beta, but flips the book twice a day: four sides per held day.
    """

    name: str
    carry: bool = False
    short_intraday: bool = False

    def intraday_holding(self, state: pd.DataFrame) -> pd.DataFrame:
        """The intraday-session position on day ``t`` (decided by the open of ``t``)."""
        prev = state.shift(1).fillna(0.0)
        if self.short_intraday:
            return -prev
        if self.carry:
            # carry only when we were long last night AND will be long again tonight
            return prev * state
        return prev * 0.0


SHAPES: dict[str, ExecutionShape] = {
    "plain": ExecutionShape("plain"),
    "carry": ExecutionShape("carry", carry=True),
    "short_intraday": ExecutionShape("short_intraday", short_intraday=True),
}


@dataclass(frozen=True)
class ShapedBook:
    """One execution shape, costed, in the form ``run_experiment`` can gate.

    ``unit_net`` is the per-name net return of a **unit-notional** position under this
    shape, already inclusive of transaction cost, aligned so that
    ``active.shift(1) * asset_returns`` reproduces it exactly (that is what ``synth_close``
    is built for). ``sides`` is the per-name per-day turnover in *sides* (1 side = one
    full unit-notional buy or sell), the honest turnover meter.
    """

    unit_net: pd.DataFrame  # per-name net return of the held book (0 when flat)
    asset_returns: pd.DataFrame  # unit_net / active.shift(1) — feeds synth_close
    synth_close: pd.DataFrame  # (1 + asset_returns).cumprod() — the harness bundle's close
    active: pd.DataFrame  # 0/1 signal panel the harness shifts (the traded gate)
    sides: pd.DataFrame  # per-name per-day turnover, in sides of unit notional
    gross_unit_net: pd.DataFrame  # same as unit_net but at zero cost
    one_way_bps: float


def shape_book(
    overnight: pd.DataFrame,
    intraday: pd.DataFrame,
    state: pd.DataFrame,
    shape: ExecutionShape,
    *,
    one_way_bps: float,
) -> ShapedBook:
    """Apply an :class:`ExecutionShape` to a hold ``state`` and charge ``one_way_bps`` a side.

    Position book-keeping (per name, unit notional, all decided causally):

    ==============  ===========================================
    night ``t→t+1`` ``state[t]``
    day ``t``       ``shape.intraday_holding(state)[t]``
    ==============  ===========================================

    so the gross return on day ``t`` is
    ``state[t-1]*overnight[t] + h[t]*intraday[t]`` (plus the compounding cross-term for the
    part of the position carried untouched through the open), and the turnover is
    ``|h[t] - state[t-1]|`` sides at the open plus ``|state[t] - h[t]|`` sides at the close.

    The close-side turnover is booked one day **forward** (charged on the day the position
    it opens is held) so that every cost term carries a ``state[t-1]``/``active[t-1]``
    factor — this is what makes the whole stream expressible as
    ``active.shift(1) * asset_returns`` with **no separate harness fee**, i.e. the vector
    gate and the live leg charge one identical number.
    """
    if one_way_bps < 0:
        raise ValueError(f"one_way_bps must be >= 0, got {one_way_bps}")
    s = state.astype(float).fillna(0.0)
    prev = s.shift(1).fillna(0.0)
    h = shape.intraday_holding(s).fillna(0.0)
    h_prev = h.shift(1).fillna(0.0)

    on = overnight.reindex_like(s).fillna(0.0)
    intra = intraday.reindex_like(s).fillna(0.0)

    # A position that is NEVER unwound at the open spans both sessions, so its two returns
    # COMPOUND rather than add: ``(1+on)(1+intra)-1 = on + intra + on*intra``. ``carried`` is
    # the part of the overnight position that survives the open untouched — the whole thing
    # under ``carry``, none of it under ``plain`` (flat by 09:30) or ``short_intraday`` (the
    # day leg is a new, opposite position, marked separately, so those legs add).
    carried = np.minimum(prev.to_numpy(), h.to_numpy()).clip(min=0.0)
    gross = (
        prev * on
        + h * intra
        + pd.DataFrame(carried, index=s.index, columns=s.columns) * (on * intra)
    )
    # sides charged to day t: today's open rebalance + yesterday's close rebalance
    sides = (h - prev).abs() + (prev - h_prev).abs()
    cost = sides * (one_way_bps / 1e4)
    unit_net = gross - cost

    # `active` must be 1 on every day whose unit_net can be non-zero, so the division below
    # never drops a charge. short_intraday unwinds one day after the gate turns off, so it
    # needs the union of today's and yesterday's gate.
    active = (
        pd.DataFrame(np.maximum(s.to_numpy(), prev.to_numpy()), index=s.index, columns=s.columns)
        if shape.short_intraday
        else s
    )
    den = active.shift(1).fillna(0.0)
    asset_returns = unit_net.where(den > 0).div(den.where(den > 0)).fillna(0.0)
    synth_close = (1.0 + asset_returns).cumprod()
    return ShapedBook(
        unit_net=unit_net,
        asset_returns=asset_returns,
        synth_close=synth_close,
        active=active,
        sides=sides,
        gross_unit_net=gross,
        one_way_bps=float(one_way_bps),
    )


def annualized_turnover(sides: pd.DataFrame, *, periods_per_year: int = 252) -> float:
    """Mean sides traded per name per year — 504 is "round-trip every single day"."""
    if sides.empty:
        return float("nan")
    per_day = float(sides.mean(axis=1).mean())
    return per_day * periods_per_year


def breakeven_one_way_bps(
    gross_unit_net: pd.DataFrame, sides: pd.DataFrame, *, weights: pd.Series | None = None
) -> float:
    """The one-way cost (bps) at which this shape's mean net return hits zero.

    ``breakeven = 1e4 * mean(gross) / mean(sides)`` on the pooled book. Below it the shape
    makes money; above it the cost wall wins. This is the number to hand a trader: "your
    execution has to beat X bp a side."
    """
    g = gross_unit_net.mean(axis=1) if weights is None else gross_unit_net.mul(weights).sum(axis=1)
    t = sides.mean(axis=1) if weights is None else sides.mul(weights).sum(axis=1)
    denom = float(t.mean())
    if not np.isfinite(denom) or denom <= 0:
        return float("inf")
    return 1e4 * float(g.mean()) / denom
