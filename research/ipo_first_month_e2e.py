"""Post-IPO first month — the young-listings cross-section through the gated chokepoint.

Question: does a US stock's behaviour in its first ~month of trading carry a tradeable
cross-sectional edge for a $0.5M book? Four candidate factors and their prior-oriented
blend (:mod:`quant.alpha.ipo_event`) over the survivorship-complete 2019+ listing cohort
(:mod:`quant.data.ipo`), long-only, one pre-declared grid, one honest verdict.

PRE-DECLARED BEFORE THE FIRST RUN (changing any of it after seeing results is
cherry-picking, and the grid size below is what pays for the multiple testing):

* **Universe**: every US listing 2019-01→now from the IPO calendar, blank-check shells
  removed by ``is_spac`` (a $10.00 offer), names whose price series fails the identity
  guard removed. Delisted issuers stay in — that is the point of the axis.
* **Event window**: enter at the close of event age 2, exit at age 22 (~one calendar
  month of trading). Age 1 is the first observable bar; the vendor has no day-0 print, so
  no day-0 close is ever used.
* **Grid** = 5 scores x 2 directions x 2 percentile thresholds = **20 trials**, charged in
  full to the Deflated Sharpe gate. The fifth score is ``blend``, the mean of the other
  four oriented by ``BLEND_PRIORS`` - signs taken from the literature and written down
  before the full-sample run, deliberately including one that the partial-sample IC
  disagreed with. No window, no sub-period, no sector is swept.
* **Long-only, no short leg**: recent IPOs are hard-to-borrow; a short claim would not be
  fillable (see the module docstring of ``quant.alpha.ipo_event``).
* **The bar to clear is not zero** — it is the naive cohort: equal-weighting *every*
  eligible young listing. A factor that cannot beat "buy them all" has found nothing.

    uv run python scripts/ipo_archive.py        # once, ~1500 names
    uv run python research/ipo_first_month_e2e.py                     # canonical ledger
    uv run python research/ipo_first_month_e2e.py --ledger /tmp/led   # scratch (no $QUANT_LEDGER)
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "pods" / "_shared"))

from ipo_event import (
    discount_to_offer,
    drift,
    pop,
    turnover_decay,
)

from quant.backtest.costs import realistic_cost_bps
from quant.config import PROJECT_ROOT
from quant.data.ipo.pit import event_age, first_bar_matches_listing, listings
from quant.data.ipo.store import IPOCalendarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.experiment.search import sweep_and_pbo

#: Verdicts belong in the canonical ledger (``$QUANT_LEDGER``, ADR-0009) so the family's
#: multiple-testing charge is visible to every future run. A host without one — an ephemeral
#: cloud container, say — should pass ``--ledger <dir>``, which ``LedgerRoot.coerce`` treats
#: as SCRATCH: rows land outside the shared history and only become part of it through the
#: explicit ``promote_scratch``. That is the conservative direction and it is deliberate.
LEDGER = LedgerRoot.canonical()
FAMILY = "ipo_first_month"

ENTRY_AGE = 2
EXIT_AGE = 22
MAX_AGE = 60  # panel visibility; wider than the traded window so exit-day returns exist
MIN_NAMES = 3  # a "cross-section" of two names is a coin flip, not a book
SLOTS = 10  # capital slots; a position is 1/SLOTS and is opened once, closed once
HISTORY_DAYS = 252  # trailing pool a new entrant's factor value is ranked against
MIN_HISTORY = 20  # entrants needed in that pool before the ranking means anything
RETURN_CAP = 1.0  # |daily return| ceiling for the cleaner (the data_quality gate's line)
AUM = 5e5  # propshop scale — capacity is not the binding question here, spreads are

FactorFn = Callable[[dict[str, pd.DataFrame]], pd.DataFrame]


def _factor(name: str, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close, age, offer, volume = bundle["close"], bundle["age"], bundle["offer"], bundle["volume"]
    if name == "pop":
        return pop(close, offer, age)
    if name == "drift":
        return drift(close, age)
    if name == "discount":
        return discount_to_offer(close, offer, age)
    if name == "turnover_decay":
        return turnover_decay(close, volume, age)
    raise ValueError(f"unknown factor {name!r}")


#: Orientation of each factor in the ``blend``, fixed from the LITERATURE and written down
#: before the full-sample run — not from any result in this repo. Underpricing and richness
#: to the offer are both "how far above the deal price are we", which the attention /
#: overoptimism reading says mean-reverts (Ritter's long-run statistics; the IPO-attention
#: reversal work), so both point down. Post-listing path is the momentum claim, so up.
#: Flipping intensity staying high is the bad state in the flipping literature, so
#: turnover holding up points down. The partial-sample ICs computed while this pipeline was
#: being built actually DISAGREE with the last one — which is exactly why the priors are
#: pinned here rather than read off the data.
BLEND_PRIORS = {"pop": -1.0, "drift": 1.0, "discount": -1.0, "turnover_decay": -1.0}


def _entry_pct(factor: str, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Entry-date percentile for one factor, or the prior-oriented mean of all four."""
    age = bundle["age"]
    if factor != "blend":
        return entry_percentile(_factor(factor, bundle), age)
    parts = []
    for name, sign in BLEND_PRIORS.items():
        pct = entry_percentile(_factor(name, bundle), age)
        parts.append(pct if sign > 0 else 1.0 - pct)
    stacked = pd.concat(parts, keys=range(len(parts)))
    # Mean across the four oriented percentiles per (date, name), skipping the ones a name
    # has no reading for — a missing turnover figure should cost that name one input, not
    # its whole score.
    return stacked.groupby(level=1).mean().reindex(age.index)


def entry_percentile(values: pd.DataFrame, age: pd.DataFrame) -> pd.DataFrame:
    """Each entrant's factor value as a percentile of the entrants of the trailing year.

    A daily cross-section of *today's* entrants is one or two names — ranking within it is
    a coin flip. What a desk actually asks is "is this pop big **for an IPO**", so the
    comparison pool is every name that reached the entry age in the previous
    ``HISTORY_DAYS``, strictly before ``t``. Dates whose pool is thinner than
    ``MIN_HISTORY`` produce no decision at all rather than a percentile computed off five
    observations.
    """
    at_entry = values.where(age == float(ENTRY_AGE))
    stacked = at_entry.stack()
    out = pd.DataFrame(np.nan, index=values.index, columns=values.columns)
    if stacked.empty:
        return out
    when = stacked.index.get_level_values(0)
    for date in at_entry.dropna(how="all").index:
        past = stacked[(when >= date - pd.Timedelta(days=HISTORY_DAYS)) & (when < date)]
        if len(past) < MIN_HISTORY:
            continue
        today = at_entry.loc[date].dropna()
        reference = past.to_numpy()
        out.loc[date, today.index] = [float((reference < v).mean()) for v in today]
    return out


def make_signal(factor: str, direction: str, threshold: float) -> Callable[..., pd.DataFrame]:
    """Open a 1/SLOTS position in each entrant above ``threshold``; hold it to the exit age.

    The decision is taken **once**, on the name's entry date, and then held — an event
    strategy, not a daily re-rank. That is not a cosmetic difference here: re-ranking a
    cohort of young IPOs every day churns the book through a ~100bp one-way spread, and a
    daily-rebalanced version of this same signal loses to costs on arithmetic alone,
    which would be a fact about the implementation rather than about IPOs.

    ``direction="low"`` buys the bottom of the factor instead of the top; both signs are
    in the swept grid, so neither is chosen after the fact.
    """

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close, age = bundle["close"], bundle["age"]
        pct = _entry_pct(factor, bundle)
        if direction == "low":
            pct = 1.0 - pct
        opened = (pct >= threshold).astype("float64").where(pct.notna())
        return _hold(opened, age, close)

    return signal


def _hold(opened: pd.DataFrame, age: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Carry each name's entry-date decision forward across its event window, 1/SLOTS each.

    ``ffill`` only ever propagates a value that was known on the entry date, and the age
    window bounds how far it travels — a position is opened once and closed once, so the
    book pays the ~100bp one-way spread twice per name and not once per day.

    ``opened`` is taken as 1.0/0.0/NaN rather than True/False/NaN because a bool-with-NaN
    frame is **object** dtype, and object ``ffill`` over this panel (1.8k dates x 1.3k
    names) runs a Python loop per cell. The truncation gate re-evaluates every signal ~20
    times per experiment, so that one dtype was the difference between a sweep that
    finishes and one that does not — same decisions either way.
    """
    held = opened.astype("float64").ffill().fillna(0.0) > 0.5
    held &= (age >= ENTRY_AGE) & (age <= EXIT_AGE) & close.notna()
    weights = held.astype(float) / float(SLOTS)
    # More qualifying names than slots: scale back to fully invested, never lever up.
    gross = weights.sum(axis=1)
    return weights.div(gross.where(gross > 1.0, 1.0), axis=0).fillna(0.0)


def naive_cohort(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The benchmark: buy EVERY entrant and hold it the same way ("buy them all").

    Identical construction to :func:`make_signal` minus the selection step, so a factor's
    margin over this row is the factor's contribution and not a difference in sizing,
    holding period, or turnover.
    """
    close, age = bundle["close"], bundle["age"]
    entering = (age == float(ENTRY_AGE)) & close.notna()
    return _hold(entering.astype("float64").where(entering), age, close)


# ---- cohort assembly -------------------------------------------------------------


def _resolve_listings(bars: pd.DataFrame, cohort: pd.DataFrame) -> pd.Series:
    """symbol → ipo_date, keeping the listing whose date the price series actually matches.

    A ticker reused by two issuers appears twice in the calendar but once in the bars, so
    the pairing has to be decided by the data: whichever listing date the series starts
    just after is the event this series belongs to. Neither, and the name drops out.
    """
    first_bar = bars.groupby("symbol")["ts"].min()
    resolved: dict[str, pd.Timestamp] = {}
    for symbol, group in cohort.groupby("symbol"):
        start = first_bar.get(symbol)
        if start is None:
            continue
        lag = (start - group["ipo_date"]).dt.days
        ok = group[(lag > 0) & (lag <= 6)]
        if len(ok):
            resolved[symbol] = ok.iloc[0]["ipo_date"]
    return pd.Series(resolved, name="ipo_date")


def _clip_extreme_returns(close: pd.DataFrame, cap: float = RETURN_CAP) -> tuple[pd.DataFrame, int]:
    """Rebuild each price path with single-day returns capped at ``±cap``.

    The ``data_quality`` gate refuses a panel containing a >100% daily return, on the
    reasoning that a doubling print is essentially always a garbage tick. In a micro-cap
    IPO cohort that reasoning is only half right: CLEU's +8000% bar is a reverse-split
    artifact, but KRTX +443% on a phase-2 readout is a real print. The distinction does
    not matter for *this* book, because neither is obtainable — a name up 400% spends the
    day in repeated volatility halts, and the close it prints is not a fill.

    So the bars are capped rather than the names dropped. Dropping the names would
    condition the universe on the outcome (throwing out the biggest winners after the
    fact); capping keeps every name in the cross-section, removes only the unobtainable
    part of the move, and cuts *upside* — the conservative direction.
    """
    rets = close.pct_change(fill_method=None)
    clipped = int((rets.abs() > cap).to_numpy().sum())
    if not clipped:
        return close, 0
    capped = rets.clip(-cap, cap)
    rebuilt = {}
    for name in close.columns:
        col = close[name]
        anchor = col.first_valid_index()
        if anchor is None:
            rebuilt[name] = col
            continue
        growth = (1.0 + capped[name].fillna(0.0)).cumprod()
        path = col.loc[anchor] / growth.loc[anchor] * growth
        rebuilt[name] = path.where(col.notna())
    return pd.DataFrame(rebuilt, index=close.index, columns=close.columns), clipped


def load_cohort(root: Path) -> tuple[dict[str, pd.DataFrame], dict[str, object]]:
    records = IPOCalendarStore(root=root).read()
    cohort = listings(records, exclude_spacs=True)
    bars = pd.read_parquet(root / "ipo_bars.parquet")

    ipo_dates = _resolve_listings(bars, cohort)
    panels = {
        field: bars.pivot(index="ts", columns="symbol", values=field)
        for field in ("close", "high", "low", "volume")
    }
    close = panels["close"]
    # A "trading date" needs corroboration: a single name printing on an exchange holiday
    # would otherwise become a panel row and shift every cohort member's event age by one.
    dense = close.notna().sum(axis=1) >= 2
    for field in panels:
        panels[field] = panels[field].loc[dense]
    close = panels["close"]

    shared = [c for c in close.columns if c in ipo_dates.index]
    close = close[shared]
    ipo_dates = ipo_dates.reindex(shared)
    guard = first_bar_matches_listing(close, ipo_dates)
    keep = list(guard[guard].index)

    age = event_age(pd.DatetimeIndex(close.index), ipo_dates.reindex(keep))
    visible = age.notna() & (age <= float(MAX_AGE))
    cleaned, clipped = _clip_extreme_returns(panels["close"][keep])
    # Move the OHLC bar with its close so the Corwin-Schultz spread estimate keeps reading
    # a consistent bar rather than a range around a price that is no longer there.
    ratio = (cleaned / panels["close"][keep]).replace([np.inf, -np.inf], np.nan).fillna(1.0)
    bundle = {
        "close": cleaned.where(visible),
        "high": (panels["high"][keep] * ratio).where(visible),
        "low": (panels["low"][keep] * ratio).where(visible),
        "volume": panels["volume"][keep].where(visible),
    }
    offer = cohort.set_index("symbol")["offer_price"].groupby(level=0).first().reindex(keep)
    bundle["offer"] = pd.DataFrame(
        np.tile(offer.to_numpy(dtype="float64"), (len(close.index), 1)),
        index=close.index,
        columns=keep,
    ).where(visible)
    bundle["age"] = age.where(visible)

    meta: dict[str, object] = {
        "listings_operating": len(cohort),
        "bars_symbols": int(bars["symbol"].nunique()),
        # The identity guard runs inside _resolve_listings — it is what decides WHICH listing
        # a price series belongs to — so by the time first_bar_matches_listing re-checks it
        # below, everything left has already passed. Count the drop at the pairing step;
        # reporting it at the second check would print a reassuring zero.
        "identity_guard_dropped": int(bars["symbol"].nunique() - len(shared)),
        "cohort": len(keep),
        "bars_clipped_at_100pct": clipped,
        "dates": (str(close.index.min().date()), str(close.index.max().date())),
    }
    return bundle, meta


# ---- descriptive stage (reported, not a claim) -----------------------------------


def describe(bundle: dict[str, pd.DataFrame], meta: dict[str, object]) -> None:
    close, age = bundle["close"], bundle["age"]
    print("== cohort ==")
    for key, value in meta.items():
        print(f"  {key:24s} {value}")

    eligible = (age >= ENTRY_AGE) & (age <= EXIT_AGE) & close.notna()
    width = eligible.sum(axis=1)
    tradeable = width[width >= MIN_NAMES]
    print(
        f"  eligible names/day        median {width.median():.0f}, "
        f"p10 {width.quantile(0.1):.0f}, p90 {width.quantile(0.9):.0f}; "
        f"{len(tradeable)}/{len(width)} days have >= {MIN_NAMES}"
    )

    rets = close.pct_change(fill_method=None)
    print("\n== average event-time path (equal weight across the cohort) ==")
    print("  age   mean%   median%    n")
    cum = 0.0
    for a in range(2, EXIT_AGE + 1):
        slab = rets.where(age == float(a)).stack()
        if slab.empty:
            continue
        cum += float(slab.mean())
        print(
            f"  {a:3d}  {slab.mean() * 100:6.2f}  {slab.median() * 100:7.2f}  {len(slab):5d}"
            f"   (cum {cum * 100:6.2f}%)"
        )

    print("\n== cross-sectional IC (Spearman, factor at t vs return t→t+1) ==")
    for name in ("pop", "drift", "discount", "turnover_decay"):
        values = _factor(name, bundle).where(eligible)
        fwd = rets.shift(-1).where(eligible)
        ics = [
            values.loc[d].corr(fwd.loc[d], method="spearman")
            for d in values.index
            if values.loc[d].notna().sum() >= MIN_NAMES
        ]
        series = pd.Series(ics).dropna()
        if series.empty:
            print(f"  {name:16s} (no observations)")
            continue
        t_stat = series.mean() / (series.std(ddof=1) / np.sqrt(len(series)))
        print(f"  {name:16s} mean IC {series.mean():+.4f}  t={t_stat:+.2f}  days={len(series)}")


# ---- gated stage -----------------------------------------------------------------


def gated(bundle: dict[str, pd.DataFrame], ledger: LedgerRoot) -> None:
    fees = realistic_cost_bps(
        bundle["high"], bundle["low"], bundle["close"], bundle["volume"], aum=AUM
    )
    print(
        f"\n== cost model == Corwin-Schultz half-spread + sqrt impact @ ${AUM:,.0f}: "
        f"median {np.nanmedian(fees.to_numpy()):.1f} bps one-way"
    )

    run_kwargs = {
        "bundle": bundle,
        # The trailing entrant pool, not the event window, is the longest thing a decision
        # reads — the embargo has to cover it.
        "lookback": HISTORY_DAYS,
        "holding": EXIT_AGE - ENTRY_AGE,
        "ledger_root": ledger,
        "fee_bps": fees,
        "market": "us.stock",
        "stack": "alpha",
    }

    print("\n== benchmark: naive cohort (buy every eligible young listing) ==")
    base = run_experiment(naive_cohort, family=f"{FAMILY}_naive", n_trials=1, **run_kwargs)
    print(f"  verdict {base.verdict}  sharpe {base.sharpe:+.2f}")
    for gate in base.gates:
        print(f"    {gate.severity.value.upper():8s} {gate.name}: {gate.message}")

    grid = {
        "factor": ["pop", "drift", "discount", "turnover_decay", "blend"],
        "direction": ["high", "low"],
        "threshold": [0.5, 0.7],
    }
    print(f"\n== sweep: {5 * 2 * 2} pre-declared trials ==")
    frame, pbo = sweep_and_pbo(
        make_signal, grid=grid, family=FAMILY, benchmark=naive_cohort, **run_kwargs
    )
    with pd.option_context("display.width", 200, "display.max_columns", 40):
        print(frame.to_string(index=False))
    print(f"\nPBO: {pbo}")

    passed = frame[frame["verdict"] == "PASS"]
    print(
        f"\nVERDICT: {len(passed)}/{len(frame)} combos PASS. "
        "A REJECT here is a finished deliverable — see docs/ideas/post-ipo-first-month.md."
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=PROJECT_ROOT / "data" / "ipo")
    ap.add_argument(
        "--ledger",
        type=Path,
        default=None,
        help="scratch ledger dir; default is the canonical ledger (see LEDGER)",
    )
    ap.add_argument("--describe-only", action="store_true")
    args = ap.parse_args()

    ledger = LedgerRoot.scratch(args.ledger) if args.ledger else LEDGER
    bundle, meta = load_cohort(args.root)
    describe(bundle, meta)
    if not args.describe_only:
        gated(bundle, ledger)


if __name__ == "__main__":
    main()
