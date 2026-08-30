"""Post-IPO first month, round 2 — model-driven combination, risk sizing, beta hedge.

Round 1 (``research/ipo_first_month_e2e.py``, REJECT 0/20) tested **one factor at a time**
with a percentile threshold and 1/N weights. Two of its methods were genuinely weak, and
this round fixes both before re-testing the direction — the weak-lead protocol's rule that
a known measurement bias is repaired *before* the signal is re-validated
(``docs/for-agents.md#weak-lead-protocol``):

**Defect 1 — correlated factors were counted as independent evidence.** ``pop`` (first
close / offer) and ``discount_to_offer`` (today's close / offer) are the same quantity
measured a few days apart. Round 1 read their two |t|~4 univariate ICs as two findings.
This round reports the factor correlation matrix and its PCA spectrum, and estimates the
premia **multivariately** (Fama-MacBeth with Newey-West at the 20-day overlap), which is
what tells you how many independent bets are actually on the table.

**Defect 2 — beta was never separated from alpha.** A cohort of small, high-beta names
falling 2.55% in its first month may be saying something about IPOs or something about
small caps. Round 1 could not tell the difference. This round adds a **short IWM leg**
sized at the cohort's own causal rolling beta. IWM is the one part of this trade that IS
borrowable, so unlike a short leg in the IPOs themselves, this is a claim about fills that
can actually be honoured.

And on the weighting itself: 1/N is not a strawman — DeMiguel-Garlappi-Uppal (RFS 2009)
found no optimizing rule that beat it out of sample across seven datasets, because
estimation error swamps the optimization gain. So 1/N stays in the grid as the control,
and the alternatives have to beat it rather than replace it by assertion. What round 1 was
actually missing is not "fancier weights" but **using more than one factor at a time**.

PRE-DECLARED, round 2:

* **Estimation panel is dense, the trade is not.** Scores are estimated on every cohort
  day (ages 2..22, ~12 names per date, ~22k name-days) so cross-sectional standardization
  and the ridge have a real cross-section to work with. The **decision is still taken once**
  per name, at age 2, and held to age 22 — because at ~130bp one-way a daily re-rank is
  arithmetically dead (round 1 established that).
* **Grid** = 3 combiners x 2 sizings x 2 hedge states = **12 new trials**, charged on top
  of round 1's history in the same ``ipo_first_month`` family (never reset).
* **Combiners**: ``equal_z`` (mean of cross-sectional z-scores, the 1/N-of-signals
  control), ``ic_weight`` (causal trailing rank-IC weights), ``ridge`` (rolling pooled
  cross-sectional ridge, ``embargo=19`` so no unrealised target enters a fit).
* **Sizings**: ``ew`` (1/SLOTS, round 1's rule) and ``invvol`` (inverse Parkinson vol from
  the name's own first two bars — the only per-name risk estimate that exists at entry).
* **Hedge**: ``none`` and ``iwm`` (short IWM at the cohort's causal 126-day rolling beta,
  clipped to [0.5, 2.0]).

    uv run python research/ipo_first_month_model_e2e.py
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

# Sibling research scripts import each other by module name (the top_overlay_e2e precedent),
# so the script's own directory has to be importable before the import below runs.
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "pods" / "_shared"))

from ipo_first_month_e2e import (
    AUM,
    ENTRY_AGE,
    EXIT_AGE,
    HISTORY_DAYS,
    MIN_HISTORY,
    SLOTS,
    load_cohort,
    naive_cohort,
)

from quant.config import PROJECT_ROOT
from quant.core.market_structure import TradeMode
from quant.core.symbols import Symbol
from quant.data.sources.stockanalysis_src import StockAnalysisSource
from quant.experiment.ledger import LedgerRoot
from quant.experiment.search import sweep_and_pbo
from quant.model.combine import ic_weight, rank_ic, rolling_ridge
from quant.portfolio.sizing import cap_position

#: The factors that can rank names against each other on a given date. ``cohort_heat`` is
#: deliberately NOT here: it is a market-level state, constant across every row, so a
#: cross-sectional standardization divides it by a zero standard deviation and drops the
#: whole date. Leaving it in the Fama-MacBeth design was what made the first diagnostic run
#: report "no identified cross-sections" — a row-constant regressor kills every cross-section
#: it is included in, silently.
CROSS_SECTIONAL = (
    "pop",
    "drift",
    "discount",
    "turnover_decay",
    "log_dollar_vol",
    "parkinson_vol",
    "log_offer",
)

#: Round 2 writes under its OWN family spelling, registered in ``config/family_aliases.json``
#: as an alias of round 1's. Reusing the same spelling would have been silently destructive:
#: ``experiment.search.sweep`` names its runs ``f"{family}_{i}"``, so round 2's arm *i*
#: OVERWRITES round 1's arm *i* — a second round of the same direction quietly deletes the
#: history it is supposed to be charged for. The alias keeps the two lineages separate on
#: disk while ``_cumulative_trials`` SUMS them, which is the never-lenient direction.
FAMILY = "ipo_first_month_v2"

#: The ridge arms of the v2 sweep were degenerate (see ``combined_score``: a row-constant
#: feature stopped the ridge fitting at all, so four arms reached the ledger with Sharpe
#: exactly 0.000000). ``--repair-ridge`` re-runs only those four under a THIRD registered
#: spelling, so the charge accumulates (20 + 12 + 4) instead of overwriting v2's rows —
#: the same exp_id-collision hazard qs-sweepid describes.
REPAIR_FAMILY = "ipo_first_month_v3"

HEDGE_TICKER = "IWM"
BETA_WINDOW = 126
BETA_BOUNDS = (0.5, 2.0)
MAX_WEIGHT = 0.25  # no single young listing may be a quarter of the book
HOLD = EXIT_AGE - ENTRY_AGE


# ---- feature set ------------------------------------------------------------------


def features(bundle: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Eight candidate factors as **dense** cohort-window panels (ages 2..22).

    Round 1 evaluated four factors only on each name's entry date, which left every
    cross-section one or two names wide — too narrow to standardize or to regress. Dense
    panels give ~12 names per date, which is what the estimators below need. Every value
    is still strictly causal: at age ``a`` it reads the offer price and bars up to ``a``.
    """
    from ipo_event import discount_to_offer, drift, pop, turnover_decay

    close, age = bundle["close"], bundle["age"]
    high, low, volume = bundle["high"], bundle["low"], bundle["volume"]
    offer = bundle["offer"]
    window = age.notna() & (age >= ENTRY_AGE) & (age <= EXIT_AGE)

    first_dollar = (close * volume).where(age == 1.0).ffill()
    parkinson = _parkinson(high, low, age)
    heat = _cohort_heat(close, age)

    raw = {
        "pop": pop(close, offer, age),
        "drift": drift(close, age),
        "discount": discount_to_offer(close, offer, age),
        "turnover_decay": turnover_decay(close, volume, age),
        # liquidity / size at listing: the deal's own first-day dollar volume
        "log_dollar_vol": np.log(first_dollar.where(first_dollar > 0.0)),
        # realised risk from the only bars that exist at entry (Parkinson high-low)
        "parkinson_vol": parkinson,
        # penny-ness: a $4 deal and a $40 deal are different instruments
        "log_offer": np.log(offer.where(offer > 0.0)),
        # market state, broadcast per name: how hot was the issuance window
        "cohort_heat": heat,
    }
    return {name: panel.where(window) for name, panel in raw.items()}


def _parkinson(high: pd.DataFrame, low: pd.DataFrame, age: pd.DataFrame) -> pd.DataFrame:
    """Parkinson high-low volatility over each name's first two bars, held forward.

    A name at event age 2 has ONE return — its own return history cannot produce a usable
    vol estimate. The high-low range of the bars it does have can, which is the whole
    reason the Parkinson estimator exists.
    """
    rng = np.log(high.where(high > 0.0) / low.where(low > 0.0))
    var = (rng**2) / (4.0 * np.log(2.0))
    early = var.where(age <= float(ENTRY_AGE))
    return np.sqrt(early.expanding().mean().where(age.notna()).ffill())


def _cohort_heat(close: pd.DataFrame, age: pd.DataFrame) -> pd.DataFrame:
    """Trailing count of names that entered the cohort in the last year, per date.

    A market-level state broadcast across the cross-section: it cannot rank names against
    each other on a given date (it is constant across the row), so it enters the ridge as
    a level term and drops out of any per-date z-score. Kept because the Fama-MacBeth
    stage reads it as a regime control, not as a ranker.
    """
    entries = (age == float(ENTRY_AGE)).sum(axis=1).astype("float64")
    trailing = entries.rolling(HISTORY_DAYS, min_periods=MIN_HISTORY).sum()
    return pd.DataFrame(
        np.tile(trailing.to_numpy()[:, None], (1, close.shape[1])),
        index=close.index,
        columns=close.columns,
    ).where(age.notna())


def forward_returns(close: pd.DataFrame, horizon: int = HOLD) -> pd.DataFrame:
    """``horizon``-bar forward return per name — the estimators' target."""
    return close.shift(-horizon) / close - 1.0


# ---- diagnostics: how many independent bets are there actually? --------------------


def redundancy_report(feats: Mapping[str, pd.DataFrame]) -> None:
    """Pooled correlation matrix + PCA spectrum over the standardized feature panels."""
    stacked = pd.DataFrame(
        {name: panel.stack(future_stack=True) for name, panel in feats.items()}
    ).dropna()
    print(f"\n== factor redundancy == pooled name-days: {len(stacked)}")
    corr = stacked.corr(method="spearman")
    print(corr.round(2).to_string())

    z = (stacked - stacked.mean()) / stacked.std(ddof=0)
    eig = np.linalg.eigvalsh(np.cov(z.to_numpy(), rowvar=False))[::-1]
    share = eig / eig.sum()
    print(
        "\n  PCA explained variance: "
        + "  ".join(f"PC{i + 1} {s:.1%}" for i, s in enumerate(share))
    )
    print(
        f"  effective independent bets (participation ratio): "
        f"{(share.sum() ** 2) / (share**2).sum():.2f} of {len(share)} factors"
    )


#: Variance-inflation ceiling. Above it, a regressor is mostly explained by the others and
#: its coefficient is an artifact of the shared variance rather than a premium: the first
#: diagnostic run produced pop = +6223% and discount = -6225%, both t ~ 1.0, off a 0.92
#: correlation. Standard practice is to prune before reading premia, and the pruning rule is
#: fixed here (drop the highest VIF, refit, repeat) so it cannot be tuned to a result.
MAX_VIF = 5.0


def prune_collinear(
    stacked: pd.DataFrame, names: list[str], *, max_vif: float = MAX_VIF
) -> list[str]:
    """Iteratively drop the highest-VIF factor until every survivor is below ``max_vif``."""
    keep = list(names)
    while len(keep) > 1:
        vifs = {n: _vif(stacked[keep], n) for n in keep}
        worst, worst_vif = max(vifs.items(), key=lambda kv: kv[1])
        if worst_vif <= max_vif:
            print("  VIF after pruning: " + "  ".join(f"{n} {vifs[n]:.1f}" for n in keep))
            break
        print(f"  drop {worst} (VIF {worst_vif:.1f} > {max_vif})")
        keep.remove(worst)
    return keep


def _vif(frame: pd.DataFrame, target: str) -> float:
    others = [c for c in frame.columns if c != target]
    if not others:
        return 1.0
    x = np.column_stack([np.ones(len(frame)), frame[others].to_numpy()])
    y = frame[target].to_numpy()
    beta, *_ = np.linalg.lstsq(x, y, rcond=None)
    resid = y - x @ beta
    ss_res = float(resid @ resid)
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return 1.0 / max(1.0 - r2, 1e-9)


def fama_macbeth(
    feats: Mapping[str, pd.DataFrame],
    fwd: pd.DataFrame,
    *,
    lags: int = HOLD,
    names: list[str] | None = None,
    label: str = "",
) -> None:
    """Per-date cross-sectional OLS, then Newey-West on the coefficient series.

    The multivariate answer to round 1's univariate ICs: with ``pop`` and ``discount`` in
    the same regression, only the part of each that the other does not explain earns a
    coefficient. Overlapping ``HOLD``-day targets induce exactly ``HOLD - 1`` lags of
    autocorrelation in the daily coefficient series, so the HAC lag is set to the overlap
    rather than to a rule of thumb.
    """
    names = names or [n for n in CROSS_SECTIONAL if n in feats]
    rows: list[np.ndarray] = []
    for date in fwd.index:
        y = fwd.loc[date]
        x = pd.DataFrame({n: feats[n].loc[date] for n in names})
        panel = pd.concat([y.rename("y"), x], axis=1).dropna()
        # need more names than parameters for the cross-section to be identified at all
        if len(panel) < len(names) + 3:
            continue
        xs = panel[names].to_numpy()
        xs = (xs - xs.mean(axis=0)) / np.where(xs.std(axis=0) == 0.0, np.nan, xs.std(axis=0))
        ok = np.isfinite(xs).all(axis=1)
        if int(ok.sum()) < len(names) + 3:
            continue
        design = np.column_stack([np.ones(int(ok.sum())), xs[ok]])
        try:
            beta, *_ = np.linalg.lstsq(design, panel["y"].to_numpy()[ok], rcond=None)
        except np.linalg.LinAlgError:
            continue
        rows.append(beta)
    if not rows:
        print("\n== Fama-MacBeth == no identified cross-sections")
        return

    coefs = pd.DataFrame(rows, columns=["intercept", *names])
    print(
        f"\n== Fama-MacBeth{label} == {len(coefs)} identified cross-sections, {len(names)} regressors"
    )
    print(f"  {'term':16s} {'premium(20d)':>13s} {'NW t':>7s}")
    for term in coefs.columns:
        series = coefs[term].to_numpy()
        mean = float(series.mean())
        se = _newey_west_se(series, lags=lags)
        t = mean / se if se and np.isfinite(se) and se > 0 else float("nan")
        print(f"  {term:16s} {mean * 100:12.3f}% {t:7.2f}")


def _newey_west_se(x: np.ndarray, *, lags: int) -> float:
    """HAC standard error of a mean under ``lags`` of autocorrelation (Bartlett kernel)."""
    n = len(x)
    if n <= lags + 1:
        return float("nan")
    dev = x - x.mean()
    var = float(dev @ dev) / n
    for lag in range(1, lags + 1):
        cov = float(dev[lag:] @ dev[:-lag]) / n
        var += 2.0 * (1.0 - lag / (lags + 1.0)) * cov
    return float(np.sqrt(max(var, 0.0) / n))


# ---- combiners --------------------------------------------------------------------


def combined_score(
    combiner: str, feats: Mapping[str, pd.DataFrame], fwd: pd.DataFrame
) -> pd.DataFrame:
    """One score panel per combiner. All three are causal by construction.

    Only :data:`CROSS_SECTIONAL` features are combined. ``cohort_heat`` is row-constant, so
    its per-date z-score is 0/0 = NaN on every row — harmless to ``equal_z`` (a NaN-skipping
    mean) and to ``ic_weight`` (per-feature), but fatal to ``rolling_ridge``, whose fit
    keeps only rows where EVERY feature is finite. Passing all eight silently produced a
    ridge that never fit a single beta and scored NaN everywhere, which reached the ledger
    as four arms with Sharpe exactly 0.000000 — a broken arm wearing a verdict's clothes.
    """
    feats = {n: p for n, p in feats.items() if n in CROSS_SECTIONAL}
    if combiner == "equal_z":
        # The DeMiguel control: equal weight on every standardized signal.
        z = [_xs_zscore(panel) for panel in feats.values()]
        return pd.concat(z, keys=range(len(z))).groupby(level=1).mean()
    if combiner == "ic_weight":
        return ic_weight(dict(feats), fwd, window=HISTORY_DAYS)
    if combiner == "ridge":
        # embargo = HOLD - 1: with a 20-day target, the last 19 training rows' outcomes are
        # not realised at the fit date and would leak post-fit prices into beta.
        return rolling_ridge(
            dict(feats), fwd, train=HISTORY_DAYS * 2, refit=21, alpha=10.0, embargo=HOLD - 1
        )
    raise ValueError(f"unknown combiner {combiner!r}")


def _xs_zscore(panel: pd.DataFrame) -> pd.DataFrame:
    mu = panel.mean(axis=1)
    sd = panel.std(axis=1, ddof=0).replace(0.0, np.nan)
    return panel.sub(mu, axis=0).div(sd, axis=0)


# ---- construction -----------------------------------------------------------------


def make_signal(combiner: str, sizing: str, hedge: str) -> Callable[..., pd.DataFrame]:
    """Score at entry -> open the above-median half -> hold to exit, sized and hedged."""

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close, age = bundle["close"], bundle["age"]
        feats = features(bundle)
        fwd = forward_returns(close)
        score = combined_score(combiner, feats, fwd).reindex_like(close)

        entering = age == float(ENTRY_AGE)
        at_entry = score.where(entering)
        opened = _above_trailing_median(at_entry)
        held = opened.astype("float64").ffill().fillna(0.0) > 0.5
        held &= (age >= ENTRY_AGE) & (age <= EXIT_AGE) & close.notna()

        raw = _size(held, bundle, sizing)
        weights = cap_position(raw, max_weight=MAX_WEIGHT)
        if hedge == "iwm":
            weights = _add_hedge(weights, bundle)
        return weights.fillna(0.0)

    return signal


def _above_trailing_median(at_entry: pd.DataFrame) -> pd.DataFrame:
    """Open a name when its entry score beats the median of the trailing year's entrants.

    The same trailing-pool comparison round 1 used, for the same reason: on a day with one
    new listing there is no cross-section to rank inside.
    """
    stacked = at_entry.stack()
    out = pd.DataFrame(np.nan, index=at_entry.index, columns=at_entry.columns)
    if stacked.empty:
        return out
    when = stacked.index.get_level_values(0)
    for date in at_entry.dropna(how="all").index:
        past = stacked[(when >= date - pd.Timedelta(days=HISTORY_DAYS)) & (when < date)]
        if len(past) < MIN_HISTORY:
            continue
        today = at_entry.loc[date].dropna()
        cut = float(np.median(past.to_numpy()))
        out.loc[date, today.index] = (today > cut).astype(float)
    return out


def _size(held: pd.DataFrame, bundle: dict[str, pd.DataFrame], sizing: str) -> pd.DataFrame:
    if sizing == "ew":
        weights = held.astype(float) / float(SLOTS)
    elif sizing == "invvol":
        vol = _parkinson(bundle["high"], bundle["low"], bundle["age"])
        inv = (1.0 / vol.where(vol > 0.0)).where(held)
        # Normalize to the same gross the equal-weight arm would carry, so the two arms
        # differ in RISK ALLOCATION and not in leverage — otherwise the comparison is
        # between two different bet sizes wearing one label.
        target = held.sum(axis=1) / float(SLOTS)
        weights = inv.div(inv.sum(axis=1).replace(0.0, np.nan), axis=0).mul(target, axis=0)
    else:
        raise ValueError(f"unknown sizing {sizing!r}")
    gross = weights.sum(axis=1)
    return weights.div(gross.where(gross > 1.0, 1.0), axis=0).fillna(0.0)


def _add_hedge(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Short IWM at the cohort's causal rolling beta against the long book's gross.

    Beta is estimated on the equal-weight cohort return vs IWM over ``BETA_WINDOW`` days,
    shifted one bar (a beta computed through today is not knowable at today's close) and
    clipped: an unclipped rolling beta on a 12-name micro-cap basket produces occasional
    3x readings that would size the hedge off a noise estimate.
    """
    close = bundle["close"]
    hedge_close = bundle[HEDGE_TICKER]
    cohort_ret = close.pct_change(fill_method=None).mean(axis=1)
    hedge_ret = hedge_close.pct_change(fill_method=None)
    cov = cohort_ret.rolling(BETA_WINDOW, min_periods=BETA_WINDOW // 2).cov(hedge_ret)
    var = hedge_ret.rolling(BETA_WINDOW, min_periods=BETA_WINDOW // 2).var()
    beta = (cov / var.replace(0.0, np.nan)).shift(1).clip(*BETA_BOUNDS)
    out = weights.copy()
    out[HEDGE_TICKER] = -(weights.sum(axis=1) * beta).fillna(0.0)
    return out


# ---- run ---------------------------------------------------------------------------


def with_hedge_column(bundle: dict[str, pd.DataFrame], root: Path) -> dict[str, pd.DataFrame]:
    """Attach IWM's close as its own bundle key and as a tradeable panel column."""
    cache = root / f"{HEDGE_TICKER.lower()}_bars.parquet"
    if cache.exists():
        bars = pd.read_parquet(cache)
    else:
        bars = StockAnalysisSource().fetch_bars(
            Symbol("us", "stock", HEDGE_TICKER),
            start=datetime(2018, 1, 1, tzinfo=UTC),
            end=datetime.now(tz=UTC),
        )
        bars.to_parquet(cache, index=False)
    indexed = bars.set_index("ts")
    series = indexed["close"].reindex(bundle["close"].index).ffill()

    out = {k: v.copy() for k, v in bundle.items()}
    out[HEDGE_TICKER] = series
    # The hedge leg trades, so it needs a close; the cost model reads high/low/volume, so it
    # gets its own real ones rather than the close repeated (a zero-range bar would read as a
    # zero spread and price the hedge as free).
    for key in ("close", "high", "low", "volume"):
        out[key][HEDGE_TICKER] = indexed[key].reindex(bundle["close"].index).ffill()
    # The hedge leg is not a cohort member: it has no event age, no offer price, and must
    # never be scored or selected. Leaving those NaN is what keeps it out of the features.
    for key in ("age", "offer"):
        out[key][HEDGE_TICKER] = np.nan
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=PROJECT_ROOT / "data" / "ipo")
    ap.add_argument("--ledger", type=Path, default=None)
    ap.add_argument("--describe-only", action="store_true")
    ap.add_argument(
        "--repair-ridge",
        action="store_true",
        help="re-run only the ridge arms (v2's were degenerate) under REPAIR_FAMILY",
    )
    args = ap.parse_args()

    ledger = LedgerRoot.scratch(args.ledger) if args.ledger else LedgerRoot.canonical()
    bundle, meta = load_cohort(args.root)
    print("== cohort ==")
    for key, value in meta.items():
        print(f"  {key:24s} {value}")

    feats = features(bundle)
    fwd = forward_returns(bundle["close"])
    redundancy_report(feats)

    print("\n== univariate rank-IC vs the 20-day forward return ==")
    print("  (naive t assumes independent days; the target overlaps 20 of them, so the")
    print("   Newey-West column is the one to read — the naive one is inflated ~sqrt(20))")
    print(f"  {'factor':16s} {'mean IC':>9s} {'naive t':>8s} {'NW t':>7s} {'days':>6s}")
    for name, panel in feats.items():
        ics = rank_ic(panel, fwd).dropna()
        if ics.empty:
            print(f"  {name:16s} (no cross-sections — row-constant factor)")
            continue
        naive_t = ics.mean() / (ics.std(ddof=1) / np.sqrt(len(ics)))
        se = _newey_west_se(ics.to_numpy(), lags=HOLD)
        nw_t = ics.mean() / se if se and np.isfinite(se) and se > 0 else float("nan")
        print(f"  {name:16s} {ics.mean():+9.4f} {naive_t:+8.2f} {nw_t:+7.2f} {len(ics):6d}")

    fama_macbeth(feats, fwd, label=" (all cross-sectional factors)")

    pooled = pd.DataFrame(
        {n: feats[n].stack(future_stack=True) for n in CROSS_SECTIONAL if n in feats}
    ).dropna()
    print("\n== collinearity pruning (VIF) ==")
    kept = prune_collinear((pooled - pooled.mean()) / pooled.std(ddof=0), list(pooled.columns))
    fama_macbeth(feats, fwd, names=kept, label=" (VIF-pruned)")
    if args.describe_only:
        return

    hedged = with_hedge_column(bundle, args.root)
    grid = {
        "combiner": ["ridge"] if args.repair_ridge else ["equal_z", "ic_weight", "ridge"],
        "sizing": ["ew", "invvol"],
        "hedge": ["none", "iwm"],
    }
    family = REPAIR_FAMILY if args.repair_ridge else FAMILY
    n_arms = len(grid["combiner"]) * 4
    print(f"\n== sweep: {n_arms} new trials as {family}, charged on top of prior history ==")
    frame, pbo = sweep_and_pbo(
        make_signal,
        hedged,
        grid=grid,
        family=family,
        lookback=HISTORY_DAYS * 2,
        holding=HOLD,
        ledger_root=ledger,
        fee_bps=_fees(hedged),
        market="us.stock",
        stack="alpha",
        declared_mode=TradeMode.LONG_SHORT,
        hedge_cols=(HEDGE_TICKER,),
        benchmark=naive_cohort,
    )
    with pd.option_context("display.width", 220, "display.max_columns", 40):
        print(frame.to_string(index=False))
    print(f"\nPBO: {pbo}")
    passed = frame[frame["verdict"] == "PASS"]
    print(f"\nVERDICT: {len(passed)}/{len(frame)} combos PASS.")


def _fees(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    from quant.backtest.costs import realistic_cost_bps

    fees = realistic_cost_bps(
        bundle["high"], bundle["low"], bundle["close"], bundle["volume"], aum=AUM
    )
    # IWM is not a micro-cap: Corwin-Schultz on an ETF with a ~1bp spread reads its daily
    # range as spread and would charge the hedge leg like an illiquid single name.
    fees[HEDGE_TICKER] = 2.0
    return fees


if __name__ == "__main__":
    main()
