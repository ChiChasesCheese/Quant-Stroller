"""Reconcile OUR option pricing/greeks against Deribit's own published values (qs-cob2).

Spec: ``docs/superpowers/specs/2026-07-22-crypto-options-book-design.md`` Phase 2.

**Why this exists.** :mod:`quant.data.options.black_scholes` is the pricing core a sell-vol
book would size, hedge and mark against. Before any book is built on it, the core has to be
shown to reproduce the venue's own numbers: Deribit publishes ``mark_iv`` per contract, which
is an *independent second computation* of the same quantity we invert out of ``mark_price``.
Disagreement is a data or model bug — this module surfaces it, it does not smooth it.

**Why not** :func:`quant.data.reconcile.reconcile_domain`. That engine reconciles two vendors'
*time series* of the same instrument via returns correlation (``cross_source_reconcile``). Here
there is one vendor and one instant: the cross-section is over *strikes*, the compared quantity
is a level (vol points), and there is no return to correlate. The shape is mirrored — a frozen
report carrying ``Severity`` + message + distribution stats + structured findings, with
``to_dict()`` for the monitor — but the statistic is a cross-sectional level gap, not a corr.

**The convention** (as documented by :mod:`quant.data.options.deribit_chain`): Deribit prices
options off the *forward*, so this is Black-76 — the per-expiry forward ``underlying_price`` is
passed as ``spot`` with ``r=0``. Prices are coin-denominated, so the USD premium the vol solves
against is ``mark_price * underlying_price``. Year fraction is ACT/365 to the settlement instant.

**Honest reading of the difference.** Deribit quotes on a ``tick_size`` grid (1e-4 coin). For a
far-wing or minutes-to-expiry contract, one tick of premium is worth *tens* of vol points, so the
IV backed out of a quantized price cannot agree with the venue's ``mark_iv`` to better than that
grid — the disagreement is quote resolution, not a pricing bug. The report therefore carries the
unconditional distribution **and** the distribution over the ``resolvable`` subset (contracts
where one tick moves IV less than ``tick_vol_pts_max``), and takes its verdict from the resolvable
subset, where a genuine model/data divergence has nowhere to hide. Both are always reported; the
unconditional tail is never hidden, only attributed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from quant.core.audit import Severity
from quant.data.options.black_scholes import black_scholes_greeks, implied_vol

#: Deribit's ACT/365 year, in seconds — expiries are UTC settlement instants (08:00).
YEAR_SECONDS = 365.0 * 24.0 * 3600.0

#: Plausibility band for an inverted vol (fraction). The solver itself no longer clips — it
#: returns NaN when no arbitrage-free sigma exists — but a solution this far out is a quote
#: at/through the no-arbitrage boundary, not a real 0.01%/500%-vol contract, so it is excluded
#: from the mark-IV comparison rather than compared.
_SIGMA_FLOOR = 1e-4
_SIGMA_CAP = 5.0

#: USD vega per vol point below which a quote carries no vol information (dead wing).
_VEGA_FLOOR = 1e-9


@dataclass(frozen=True)
class IvDivergence:
    """One contract whose inverted IV disagrees with the venue's ``mark_iv`` — a finding.

    ``diff_pts`` is signed, in annualized vol *points* (ours minus Deribit's, both in percent).
    ``tick_vol_pts`` is how many vol points one ``tick_size`` of premium is worth for this
    contract: the resolution floor below which the two numbers cannot be expected to agree."""

    instrument: str
    right: str
    strike: float
    expiry: str
    t_years: float
    mark_price: float
    underlying_price: float
    mark_iv: float
    our_iv: float
    diff_pts: float
    tick_vol_pts: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "instrument": self.instrument,
            "right": self.right,
            "strike": self.strike,
            "expiry": self.expiry,
            "t_years": round(self.t_years, 8),
            "mark_price": self.mark_price,
            "underlying_price": self.underlying_price,
            "mark_iv": round(self.mark_iv, 4),
            "our_iv": round(self.our_iv, 4),
            "diff_pts": round(self.diff_pts, 4),
            "tick_vol_pts": round(self.tick_vol_pts, 4),
        }


@dataclass(frozen=True)
class ChainReconcileReport:
    """Our-IV vs Deribit-``mark_iv`` agreement over one chain snapshot (or a day of them).

    ``*_all`` stats are unconditional over every invertible contract; ``*_resolvable`` are over
    the subset whose quote grid is fine enough for the comparison to mean anything (see the
    module docstring). ``n_delta_out_of_range`` / ``n_vega_negative`` are the greeks sanity
    counts, evaluated at the venue's own ``mark_iv``."""

    verdict: Severity
    message: str
    currency: str
    ts_first: str | None
    ts_last: str | None
    n_rows: int
    n_invertible: int
    n_resolvable: int
    median_abs_diff_all: float
    p95_abs_diff_all: float
    max_abs_diff_all: float
    median_signed_diff_all: float
    median_abs_diff_resolvable: float
    p95_abs_diff_resolvable: float
    max_abs_diff_resolvable: float
    n_delta_out_of_range: int
    n_vega_negative: int
    divergences: list[IvDivergence] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return self.verdict is Severity.FAIL

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "message": self.message,
            "currency": self.currency,
            "ts_first": self.ts_first,
            "ts_last": self.ts_last,
            "n_rows": self.n_rows,
            "n_invertible": self.n_invertible,
            "n_resolvable": self.n_resolvable,
            "median_abs_diff_all": round(self.median_abs_diff_all, 6),
            "p95_abs_diff_all": round(self.p95_abs_diff_all, 6),
            "max_abs_diff_all": round(self.max_abs_diff_all, 6),
            "median_signed_diff_all": round(self.median_signed_diff_all, 6),
            "median_abs_diff_resolvable": round(self.median_abs_diff_resolvable, 6),
            "p95_abs_diff_resolvable": round(self.p95_abs_diff_resolvable, 6),
            "max_abs_diff_resolvable": round(self.max_abs_diff_resolvable, 6),
            "n_delta_out_of_range": self.n_delta_out_of_range,
            "n_vega_negative": self.n_vega_negative,
            "n_divergences": len(self.divergences),
            "divergences": [d.to_dict() for d in self.divergences],
        }


#: Columns :func:`chain_implied_vol` appends to the raw chain (order is part of the contract).
DIAGNOSTIC_COLUMNS = [
    "t_years",
    "price_usd",
    "our_iv",
    "iv_diff_pts",
    "delta",
    "gamma",
    "vega",
    "theta",
    "tick_vol_pts",
    "log_moneyness",
    "invertible",
    "resolvable",
]


def chain_year_fraction(chain: pd.DataFrame) -> pd.Series:
    """ACT/365 year fraction from each row's snapshot ``ts`` to its ``expiry`` (Deribit's basis)."""
    expiry = pd.to_datetime(chain["expiry"], utc=True)
    ts = pd.to_datetime(chain["ts"], utc=True)
    return pd.Series((expiry - ts).dt.total_seconds() / YEAR_SECONDS, index=chain.index)


def chain_implied_vol(
    chain: pd.DataFrame,
    *,
    r: float = 0.0,
    tick_vol_pts_max: float = 0.5,
    price_tol_frac: float = 1e-6,
) -> pd.DataFrame:
    """Chain snapshot -> the same rows plus our inverted IV, greeks and comparability flags.

    Pure and vectorized (no I/O). Our IV is solved from ``mark_price * underlying_price`` under
    Black-76; the greeks are evaluated at the venue's ``mark_iv`` (the chain module's stated
    schema-on-read contract). ``our_iv`` is in *percent*, matching ``mark_iv``'s vendor units, so
    ``iv_diff_pts = our_iv - mark_iv`` is directly in annualized vol points.

    Two flags carry the honesty:

    * ``invertible`` — a real solution exists: positive time to expiry, positive price and
      forward, the solver did not land on its clip bound, and re-pricing at the solved vol
      reproduces the target premium to ``price_tol_frac`` of the forward. Everything else is
      excluded from the comparison rather than compared against a clipped number.
    * ``resolvable`` — invertible *and* one ``tick_size`` of premium is worth less than
      ``tick_vol_pts_max`` vol points, i.e. the quote grid is fine enough for the two IVs to be
      expected to agree at all.
    """
    out = chain.copy()
    n = len(out)
    if n == 0:
        for col in DIAGNOSTIC_COLUMNS:
            out[col] = pd.Series(dtype=bool if col in ("invertible", "resolvable") else float)
        return out

    t = chain_year_fraction(out).to_numpy(dtype=float)
    fwd = out["underlying_price"].to_numpy(dtype=float)
    strike = out["strike"].to_numpy(dtype=float)
    mark_price = out["mark_price"].to_numpy(dtype=float)
    mark_iv = out["mark_iv"].to_numpy(dtype=float)
    tick = out["tick_size"].to_numpy(dtype=float)
    is_call = (out["right"].astype(str) == "C").to_numpy(dtype=bool)

    price_usd = mark_price * fwd
    well_posed = (t > 0) & (fwd > 0) & (strike > 0) & (price_usd > 0) & np.isfinite(price_usd)
    # Solve on a sanitized copy so a malformed row cannot poison the vectorized Newton pass.
    safe_t = np.where(well_posed, t, 1.0)
    safe_fwd = np.where(well_posed, fwd, 1.0)
    safe_k = np.where(well_posed, strike, 1.0)
    safe_px = np.where(well_posed, price_usd, 0.5)

    sigma = implied_vol(safe_fwd, safe_k, safe_t, safe_px, is_call=is_call, r=r).astype(float)
    repriced = black_scholes_greeks(safe_fwd, safe_k, safe_t, sigma, is_call=is_call, r=r).price
    converged = np.abs(np.asarray(repriced, dtype=float) - safe_px) <= price_tol_frac * safe_fwd
    at_bound = (sigma <= _SIGMA_FLOOR * (1.0 + 1e-9)) | (sigma >= _SIGMA_CAP * (1.0 - 1e-9))
    invertible = well_posed & converged & ~at_bound & np.isfinite(mark_iv) & (mark_iv > 0)

    # Greeks at the VENUE's own vol — the schema-on-read contract of the chain module.
    greeks = black_scholes_greeks(
        safe_fwd,
        safe_k,
        safe_t,
        np.where(np.isfinite(mark_iv), mark_iv, 0.0) / 100.0,
        is_call=is_call,
        r=r,
    )
    # One tick of premium, expressed in vol points: tick * forward / (USD vega per vol point).
    # Below ``_VEGA_FLOOR`` the quote carries no vol information at all (a dead wing), so the
    # resolution is infinite by definition — computing it would only overflow.
    vega_per_pt = np.asarray(greeks.vega, dtype=float) / 100.0
    live = vega_per_pt > _VEGA_FLOOR
    tick_vol_pts = np.divide(
        tick * fwd, vega_per_pt, out=np.full_like(vega_per_pt, np.inf), where=live
    )

    out["t_years"] = np.where(well_posed, t, np.nan)
    out["price_usd"] = np.where(well_posed, price_usd, np.nan)
    out["our_iv"] = np.where(invertible, sigma * 100.0, np.nan)
    out["iv_diff_pts"] = out["our_iv"].to_numpy(dtype=float) - mark_iv
    out["delta"] = np.where(well_posed, np.asarray(greeks.delta, dtype=float), np.nan)
    out["gamma"] = np.where(well_posed, np.asarray(greeks.gamma, dtype=float), np.nan)
    out["vega"] = np.where(well_posed, np.asarray(greeks.vega, dtype=float), np.nan)
    out["theta"] = np.where(well_posed, np.asarray(greeks.theta, dtype=float), np.nan)
    out["tick_vol_pts"] = np.where(well_posed, tick_vol_pts, np.nan)
    out["log_moneyness"] = np.where(well_posed, np.log(safe_k / safe_fwd), np.nan)
    out["invertible"] = invertible
    out["resolvable"] = invertible & (tick_vol_pts < tick_vol_pts_max)
    return out


def greeks_sanity_counts(enriched: pd.DataFrame) -> tuple[int, int]:
    """``(n_delta_out_of_range, n_vega_negative)`` over the well-posed rows of an enriched chain.

    These are identities, not tolerances: a Black-76 delta lives in ``[-1, 1]`` and vega is
    non-negative for every admissible input, so a violation is a pricing-core bug. Split out
    as a pure predicate so the FAIL branch is directly testable on an injected bad frame —
    valid inputs cannot manufacture one."""
    posed = enriched[enriched["t_years"].notna()]
    delta = posed["delta"].to_numpy(dtype=float)
    vega = posed["vega"].to_numpy(dtype=float)
    n_delta_bad = int(np.sum(np.isfinite(delta) & ((delta < -1.0) | (delta > 1.0))))
    n_vega_bad = int(np.sum(np.isfinite(vega) & (vega < 0.0)))
    return n_delta_bad, n_vega_bad


def _stat(values: np.ndarray, q: float | None) -> float:
    """Median (``q=None``) / quantile of ``|values|``; NaN on an empty population."""
    if values.size == 0:
        return float("nan")
    return float(np.median(values) if q is None else np.quantile(values, q))


def reconcile_chain_iv(
    chain: pd.DataFrame,
    *,
    r: float = 0.0,
    tick_vol_pts_max: float = 0.5,
    warn_median_pts: float = 0.1,
    fail_median_pts: float = 0.5,
    warn_p95_pts: float = 0.5,
    fail_p95_pts: float = 2.0,
    divergence_pts: float = 1.0,
    min_resolvable: int = 50,
    max_divergences: int = 20,
) -> ChainReconcileReport:
    """Reconcile a raw chain snapshot: enrich, then judge. See :func:`reconcile_enriched_chain`.

    This is the entry point the option book calls before trusting a chain — one frame in
    (exactly what ``DeribitOptionChainStore.read_day`` emits), one structured verdict out."""
    enriched = chain_implied_vol(chain, r=r, tick_vol_pts_max=tick_vol_pts_max)
    return reconcile_enriched_chain(
        enriched,
        tick_vol_pts_max=tick_vol_pts_max,
        warn_median_pts=warn_median_pts,
        fail_median_pts=fail_median_pts,
        warn_p95_pts=warn_p95_pts,
        fail_p95_pts=fail_p95_pts,
        divergence_pts=divergence_pts,
        min_resolvable=min_resolvable,
        max_divergences=max_divergences,
    )


def reconcile_enriched_chain(
    enriched: pd.DataFrame,
    *,
    tick_vol_pts_max: float = 0.5,
    warn_median_pts: float = 0.1,
    fail_median_pts: float = 0.5,
    warn_p95_pts: float = 0.5,
    fail_p95_pts: float = 2.0,
    divergence_pts: float = 1.0,
    min_resolvable: int = 50,
    max_divergences: int = 20,
) -> ChainReconcileReport:
    """Judge an already-enriched chain (:func:`chain_implied_vol` output) — the pure verdict half.

    The verdict is taken from the ``resolvable`` subset (median and p95 of ``|iv_diff_pts|``),
    with the unconditional distribution reported alongside; greeks sanity (``delta`` inside
    ``[-1, 1]``, ``vega >= 0``, evaluated at the venue's ``mark_iv``) is a hard FAIL because it
    is an identity, not a tolerance. Contracts diverging by more than ``divergence_pts`` inside
    the resolvable subset become structured :class:`IvDivergence` findings (worst first).

    ``min_resolvable`` guards the other failure mode: if too few contracts are resolvable the
    snapshot cannot verify anything, and the verdict is WARN with that stated — not a silent OK.
    """
    n_rows = len(enriched)
    currency = str(enriched["currency"].iloc[0]) if n_rows and "currency" in enriched else ""
    ts = pd.to_datetime(enriched["ts"], utc=True) if n_rows else pd.Series(dtype="datetime64[ns]")
    ts_first = str(ts.min()) if n_rows else None
    ts_last = str(ts.max()) if n_rows else None

    inv = enriched[enriched["invertible"].astype(bool)]
    res = enriched[enriched["resolvable"].astype(bool)]
    d_all = np.abs(inv["iv_diff_pts"].to_numpy(dtype=float))
    d_res = np.abs(res["iv_diff_pts"].to_numpy(dtype=float))

    # Greeks identities are checked on every well-posed row, not just the comparable ones.
    n_delta_bad, n_vega_bad = greeks_sanity_counts(enriched)

    med_res = _stat(d_res, None)
    p95_res = _stat(d_res, 0.95)
    worst = res.reindex(res["iv_diff_pts"].abs().sort_values(ascending=False).index)
    flagged = worst[worst["iv_diff_pts"].abs() > divergence_pts].head(max_divergences)
    divergences = [
        IvDivergence(
            instrument=str(row["instrument"]),
            right=str(row["right"]),
            strike=float(row["strike"]),
            expiry=str(row["expiry"]),
            t_years=float(row["t_years"]),
            mark_price=float(row["mark_price"]),
            underlying_price=float(row["underlying_price"]),
            mark_iv=float(row["mark_iv"]),
            our_iv=float(row["our_iv"]),
            diff_pts=float(row["iv_diff_pts"]),
            tick_vol_pts=float(row["tick_vol_pts"]),
        )
        for _, row in flagged.iterrows()
    ]

    if n_delta_bad or n_vega_bad:
        verdict = Severity.FAIL
        message = (
            f"greeks identity violated: {n_delta_bad} delta outside [-1,1], "
            f"{n_vega_bad} negative vega — pricing core bug, not a tolerance"
        )
    elif len(res) < min_resolvable:
        verdict = Severity.WARN
        message = (
            f"only {len(res)} contracts resolvable at {tick_vol_pts_max} vol-pt tick "
            f"resolution (need {min_resolvable}) — snapshot cannot verify the pricing core"
        )
    elif med_res > fail_median_pts or p95_res > fail_p95_pts:
        verdict = Severity.FAIL
        message = (
            f"our IV disagrees with Deribit mark_iv: median {med_res:.3f} / p95 {p95_res:.3f} "
            f"vol pts over {len(res)} resolvable contracts — data or model bug"
        )
    elif med_res > warn_median_pts or p95_res > warn_p95_pts:
        verdict = Severity.WARN
        message = (
            f"our IV drifts from Deribit mark_iv: median {med_res:.3f} / p95 {p95_res:.3f} "
            f"vol pts over {len(res)} resolvable contracts"
        )
    else:
        verdict = Severity.OK
        message = (
            f"our IV matches Deribit mark_iv: median {med_res:.4f} / p95 {p95_res:.4f} vol pts "
            f"over {len(res)} resolvable of {len(inv)} invertible contracts "
            f"({len(divergences)} above {divergence_pts} pts)"
        )

    return ChainReconcileReport(
        verdict=verdict,
        message=message,
        currency=currency,
        ts_first=ts_first,
        ts_last=ts_last,
        n_rows=n_rows,
        n_invertible=len(inv),
        n_resolvable=len(res),
        median_abs_diff_all=_stat(d_all, None),
        p95_abs_diff_all=_stat(d_all, 0.95),
        max_abs_diff_all=float(np.max(d_all)) if d_all.size else float("nan"),
        median_signed_diff_all=(
            float(np.median(inv["iv_diff_pts"].to_numpy(dtype=float))) if len(inv) else float("nan")
        ),
        median_abs_diff_resolvable=med_res,
        p95_abs_diff_resolvable=p95_res,
        max_abs_diff_resolvable=float(np.max(d_res)) if d_res.size else float("nan"),
        n_delta_out_of_range=n_delta_bad,
        n_vega_negative=n_vega_bad,
        divergences=divergences,
    )
