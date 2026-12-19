"""The Sharpe of a blown-up account is not a Sharpe (qs-e6wi) -- it must not shape the null.

The second return value of `family_history` is the family's measured **trial dispersion**, which
DSR uses to estimate "after this many searches, how good can the best one be". It only holds when
every row is **one answer to the same question**.

Under the pessimistic cost tier, pod H's `long_vol` arm had its NAV beaten down to near zero, so
mean/vol reported **-118.22** -- near-zero NAV divided by near-zero vol. That one row stretched
sr_std from ~1 to **17.577** and the benchmark to **39.30**, so no strategy in that direction could
ever pass the gate. **Overcharging does not merely raise the bar, it destroys information**: the
family dies permanently and real can no longer be told from fake.

But the rule must be narrow. While designing this we tried "exclude paths with a different
definition": excluding `oi_slope` (-1.46) drops the `cn_fut_carry` benchmark from 1.287 to 0.242,
and `tranche4`'s 1.150 would **flip from REJECT to PASS**. **That is laundering trial counts** --
the researcher really did try three carry definitions and picked the best, which is exactly the fee
multiple testing charges. So what is pinned here is "**not a measurement**" (blown up / vol ~ 0 /
non-finite), and **not** "I feel this is a different question". The last test is that
counter-example, there to stop an implementation from loosening the rule.
"""

from __future__ import annotations

from pathlib import Path

from quant.experiment.ledger import LedgerRoot, family_history, record


def _row(
    root: Path, exp_id: str, family: str, sharpe: float, n_trials: int = 1, **extra: object
) -> None:
    record(
        {"exp_id": exp_id, "family": family, "sharpe": sharpe, "n_trials": n_trials, **extra},
        root=LedgerRoot.scratch(root),
    )


def test_a_ruined_book_does_not_shape_the_dispersion(tmp_path: Path) -> None:
    """Pod H's shape: one -118 row must not decide the whole family's null distribution."""
    for i, s in enumerate([0.4, 0.6, 0.5, 0.7]):
        _row(tmp_path, f"ok{i}", "fam", s)
    _row(tmp_path, "ruined", "fam", -118.22)

    _, sr_std = family_history(LedgerRoot.scratch(tmp_path), "fam")

    assert sr_std is not None
    assert sr_std < 1.0, f"a single ruined book still dominates the dispersion: {sr_std}"


def test_the_ruined_run_is_still_charged_as_a_trial(tmp_path: Path) -> None:
    """**This is the core of the contract**: a search that happened must be charged. Exclusion
    applies only to dispersion, never to charging -- otherwise fixing an overcharging bug would
    quietly create an undercharging one."""
    for i, s in enumerate([0.4, 0.6, 0.5]):
        _row(tmp_path, f"ok{i}", "fam", s)
    without = family_history(LedgerRoot.scratch(tmp_path), "fam")[0]

    _row(tmp_path, "ruined", "fam", -118.22)
    with_ruined = family_history(LedgerRoot.scratch(tmp_path), "fam")[0]

    assert with_ruined == without + 1


def test_a_non_finite_sharpe_is_treated_the_same(tmp_path: Path) -> None:
    """A NAV that goes to zero can also show up as inf/nan; same cause, same treatment."""
    for i, s in enumerate([0.4, 0.6, 0.5]):
        _row(tmp_path, f"ok{i}", "fam", s)
    _row(tmp_path, "blew_up", "fam", float("inf"))

    _, sr_std = family_history(LedgerRoot.scratch(tmp_path), "fam")

    assert sr_std is not None and sr_std < 1.0


def test_an_explicitly_ruined_row_is_excluded_even_at_a_plausible_sharpe(tmp_path: Path) -> None:
    """Magnitude is not the only criterion. The pod itself knows the book blew up
    (`ruined: True`), and a blown-up account is not a valid measurement even if its Sharpe looks
    normal -- the information already exists, it just was not used before."""
    for i, s in enumerate([0.40, 0.42, 0.41]):
        _row(tmp_path, f"ok{i}", "fam", s)
    tight = family_history(LedgerRoot.scratch(tmp_path), "fam")[1]

    _row(tmp_path, "ruined_but_plausible", "fam", 3.0, degenerate=True)
    after = family_history(LedgerRoot.scratch(tmp_path), "fam")[1]

    assert after == tight, "an explicitly ruined row still moved the dispersion"


def test_a_family_of_only_degenerate_rows_reports_no_dispersion(tmp_path: Path) -> None:
    """Fewer than three rows after exclusion => dispersion is not estimable; must be None, not a
    made-up number."""
    for i in range(4):
        _row(tmp_path, f"bad{i}", "fam", -118.0 - i)

    n, sr_std = family_history(LedgerRoot.scratch(tmp_path), "fam")

    assert n == 4  # still charged
    assert sr_std is None


def test_genuinely_different_attempts_must_still_count(tmp_path: Path) -> None:
    """**Counter-example, to stop an implementation from loosening the rule.**

    The shape of `cn_fut_carry`: three **different carry definitions**, one of which measured
    -1.46. That was a real attempt -- the researcher tried it and picked the better one, which is
    exactly the fee multiple testing charges. Excluding it would flip tranche4 from REJECT to PASS,
    which is laundering trial counts. So a negative Sharpe of normal magnitude **must** stay in the
    dispersion.
    """
    _row(tmp_path, "hist", "cn_fut_carry", 0.666)
    _row(tmp_path, "tranche", "cn_fut_carry", 1.151)
    _row(tmp_path, "slope", "cn_fut_carry", -1.460)

    _, sr_std = family_history(LedgerRoot.scratch(tmp_path), "cn_fut_carry")

    assert sr_std is not None
    assert sr_std > 1.0, (
        "the -1.46 alternative was excluded — that is laundering the trial count, not "
        "repairing a broken number"
    )
