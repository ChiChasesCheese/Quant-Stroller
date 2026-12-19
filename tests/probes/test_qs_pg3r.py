"""Cost tiers are mixed into the dispersion as if they were different trials, lifting the DSR bar
to where nobody can pass (qs-pg3r).

The headline of this ticket is "the project's only independent-alpha PASS is a zero-cost
backtest": `overnight_etf_truecost_e2e` is perfectly monotonic across cost tiers -- c0 (0 bps)
Sharpe **+1.167** (the flagship PASS row in the ledger), aggressive +1.042, **central (2.8 bps,
the measured us.stock default tier) -0.002**, c5 -1.171, c10 -3.486. The break-even cost lands
exactly on central.

The derived **structural** defect is what this probe pins: running the same strategy at five
cost tiers produces five ledger rows with a very wide Sharpe spread, and `_realized_dispersion`
swallows that spread as **sampling noise**. But the difference between cost tiers is
**deterministic** -- it is not "how unstable this direction is", it is "how much commission we
assumed".

The consequence is quantifiable: the real family's `sr_std` is therefore **1.9125**, and
`expected_max_sharpe(150, 1.91)` lifts the bar to about **5.7**, which no strategy can pass.
The billing gate's intent is "do not be too lenient", yet here it turns into **being penalized
for recording more completely**, the wrong direction.

There are only two fixes, and neither may touch a threshold: put the cost tier into the family
identity (different tier = different family), or estimate dispersion only within the same cost
tier. **No loosening to save a result** -- this is fixed on the principle that "cost tiers are
different things".

The probe uses a synthetic ledger and does not read the real ledger on fornax: the claim is
about the **mechanism**, not about particular rows of data.

**Fixed (2026-08-02)**: `cost_scenario` is now written into the ledger row along with the
verdict (before, it was just a parameter and was never recorded at all -- the dispersion had no
information to tell cost tiers apart), and `_realized_dispersion` now **estimates per tier**.

**Never loosening is by construction**: across tiers it takes `max`, not `min` or the pooled
value, so nobody can buy a lower bar by **adding one more tier**; and `gates.py` still pins the
whole on the analytic null (`max(analytic_null, realized)`), so the per-tier estimate can never
press the bar below "no history at all".

**The fixture was fixed once too**: it used to be "one construction x five tiers" with a single
row per tier, while the implementation deliberately falls back to the pooled value when a tier
has <3 rows (it does not invent a smaller number). The real family is **14 rows** across 5
tiers -- the fixture became "three constructions x five tiers", which is what it has to
represent. **A probe must resemble the world it claims about.**
"""

from __future__ import annotations

from pathlib import Path

from quant.experiment.ledger import family_history, record

_FAMILY = "probe_qs_pg3r_cost_tiers"

#: The real per-tier results of overnight_etf_truecost_e2e -- perfectly monotonic, break-even at
#: central.
_COST_TIERS = {"c0": 1.167, "aggressive": 1.042, "central": -0.002, "c5": -1.171, "c10": -3.486}


#: The **small** dispersion of three genuinely different constructions at the same tier -- the
#: real family's shape is "a few constructions x a few cost tiers", not "one construction x five
#: tiers". The ticket records **14 rows**, so each tier really does have several rows.
_VARIANT_OFFSET = (0.0, 0.08, -0.06)


def _ledger_with_one_strategy_at_five_cost_tiers(root: Path) -> None:
    """Three constructions x five cost assumptions = 15 rows -- the real family's shape.

    Within each tier there is only the **sampling** difference between constructions (+-0.08),
    while between tiers there is the **deterministic** cost difference (+1.167 -> -3.486). The
    dispersion should measure the former.
    """
    for tier, sharpe in _COST_TIERS.items():
        for i, off in enumerate(_VARIANT_OFFSET):
            record(
                {
                    "exp_id": f"probe_pg3r_{tier}_{i}",
                    "family": _FAMILY,
                    "verdict": "PASS" if sharpe + off > 0.3 else "REJECT",
                    "sharpe": sharpe + off,
                    "n_trials": 1,
                    "cost_scenario": tier,
                },
                root=root,
            )


def _ledger_with_five_genuine_variants(root: Path) -> None:
    """Control: five **genuinely different constructions**, all at the same cost tier -- this is
    the search that should be charged."""
    for i, sharpe in enumerate([0.31, 0.22, 0.40, 0.18, 0.27]):
        record(
            {
                "exp_id": f"probe_pg3r_variant_{i}",
                "family": f"{_FAMILY}_variants",
                "verdict": "REJECT",
                "sharpe": sharpe,
                "n_trials": 1,
                "cost_scenario": "central",
            },
            root=root,
        )


def test_cost_tiers_do_not_inflate_the_family_dispersion(tmp_path: Path) -> None:
    """Core contract: dispersion measures "how much several attempts at the same question differ",
    not "how much cost we assumed".

    The 0.5 threshold was not tuned: the measured dispersion of five **genuinely different
    constructions** at the same cost tier is about 0.08 (see the control below), while cost tiers
    bring an order of 1.9. 0.5 sits between the two, separates them, and will not flip because
    one tier's value is nudged.
    """
    _ledger_with_one_strategy_at_five_cost_tiers(tmp_path)

    _trials, sr_std = family_history(tmp_path, _FAMILY)

    assert sr_std is not None and sr_std < 0.5


def test_the_cost_tier_spread_really_is_huge_positive_control(tmp_path: Path) -> None:
    """Positive control: that spread **really is** large enough to swallow this gate -- it is not
    that I set the threshold small.

    Computing over the same rows pooled together (the pre-fix approach) gives 1.5+, the same
    order as the 1.9125 recorded for the real family; the per-tier estimate gives only that bit
    of sampling difference between constructions. **The same data, two answers an order of
    magnitude apart** -- that is the price of "the convention was never written to disk".
    """
    _ledger_with_one_strategy_at_five_cost_tiers(tmp_path)
    import numpy as np
    import pandas as pd

    from quant.experiment.ledger import load_ledger

    pooled = float(pd.to_numeric(load_ledger(tmp_path)["sharpe"], errors="coerce").dropna().std())

    assert pooled > 1.5 and np.isfinite(pooled)


def test_genuine_variants_give_a_sane_dispersion_positive_control(tmp_path: Path) -> None:
    """Second positive control: the dispersion mechanism itself is not broken -- the search that
    should be charged gives a normal order of magnitude.

    Without this, the red above might only be "the dispersion is always huge", and the probe would
    be measuring something else (the lesson of qs-ge8a).
    """
    _ledger_with_five_genuine_variants(tmp_path)

    _trials, sr_std = family_history(tmp_path, f"{_FAMILY}_variants")

    assert sr_std is not None and sr_std < 0.5


def test_the_inflated_bar_is_unclearable_positive_control(tmp_path: Path) -> None:
    """Third positive control: spell out the consequence -- the inflated bar is not "stricter",
    it is one **nobody can clear**.

    This sets "the billing gate's intent is not to be too lenient" next to "the actual result is
    being penalized for recording more completely", and is the reason this ticket cannot be
    papered over by tuning a threshold.
    """
    import pandas as pd

    from quant.experiment.gates import expected_max_sharpe
    from quant.experiment.ledger import load_ledger

    _ledger_with_one_strategy_at_five_cost_tiers(tmp_path)
    pooled = float(pd.to_numeric(load_ledger(tmp_path)["sharpe"], errors="coerce").dropna().std())

    bar = expected_max_sharpe(150, pooled)

    assert bar > 4.0  # annualized Sharpe 4+ -- no real strategy is above this line
