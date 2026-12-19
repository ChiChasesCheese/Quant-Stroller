"""Within one module, "undefined Sharpe" has two different values (qs-bzon).

qs-pbbj (#555) changed the zero-variance column of `_col_sharpe` from `0.0` to `-inf`, for a
reason written in its own docstring: filling an undefined Sharpe with 0 makes the **"cash"
column simultaneously the IS and the OOS best on every split**, so IS-argmax picks that
non-strategy and pbo degenerates into the ranking stability of cash (a pure-loss sweep reports
`pbo = 0.0`).

The same kind of misleading value is still in `_series_sharpe` (the Sharpe of the CPCV
reconstruction path): a zero-variance path returns `0.0`. It goes only into the **report**, not
into selection, so #555 did not change it (the diff contains only what the task needs). But a
flat path shown in the report with Sharpe **0.0** rather than "undefined" will be read as a real
measurement -- and `path_sharpe` is a paths x configs table; if anyone sorts it by `.mean()`,
`0.0` ranks an inert configuration **above every losing configuration**. This is exactly the
failure mode #555 already killed once, on the neighbouring column.

**Why align to `-inf` and not `NaN`**: `NaN` is **silently skipped** by things like `.mean()` /
`.max()`, so the inert path simply vanishes from the ranking -- that is the **lenient**
direction. `-inf` has the same meaning as in `_col_sharpe` and is the conservative direction
here: a path that never moves should not beat any path that really took risk. Within one
module, "undefined Sharpe" should have exactly one meaning.

The probe goes through the **public API** (`cpcv_pbo`) instead of calling the private function
directly, so what it pins is the table users can see.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment.overfitting import _col_sharpe, _series_sharpe, cpcv_pbo

_N = 1200
_GROUPS = 6
_TEST_GROUPS = 2


def _matrix_with_an_inert_config() -> pd.DataFrame:
    """Three configurations that really move + one that **never moves** ("hold cash").

    The "inert column" is not a constructed extreme: a grid point whose parameter squeezes the
    position to zero, a book vetoed by risk control throughout, and a signal that never
    triggered in this window all have this shape.
    """
    idx = pd.date_range("2020-01-01", periods=_N, freq="B", tz="UTC")
    rng = np.random.default_rng(11)
    cols = {f"live{i}": rng.normal(-0.0004, 0.01, _N) for i in range(3)}  # three that truly lose
    cols["cash"] = np.zeros(_N)  # zero variance => Sharpe undefined
    return pd.DataFrame(cols, index=idx)


def test_a_flat_path_is_not_reported_as_sharpe_zero() -> None:
    """Core contract: the Sharpe of a flat path is **undefined**, not 0.0."""
    rep = cpcv_pbo(_matrix_with_an_inert_config(), n_groups=_GROUPS, n_test_groups=_TEST_GROUPS)
    path_sharpe = rep["path_sharpe"]
    assert isinstance(path_sharpe, pd.DataFrame)

    cash = path_sharpe["cash"]

    assert not (cash == 0.0).any(), (
        f"the inert configuration was reported as a real measured value 0.0:\n{cash}"
    )


def test_the_inert_config_would_outrank_real_losses_positive_control() -> None:
    """Positive control 1: this **does** change the ranking -- it is not a harmless cosmetic.

    All three real configurations lose in this window, so as long as cash is recorded as 0.0 it
    is the head of `path_sharpe.mean()`: a path that never takes risk ranks above every path
    that really took risk.
    """
    rep = cpcv_pbo(_matrix_with_an_inert_config(), n_groups=_GROUPS, n_test_groups=_TEST_GROUPS)
    path_sharpe = rep["path_sharpe"]
    assert isinstance(path_sharpe, pd.DataFrame)

    live = path_sharpe[[c for c in path_sharpe.columns if c != "cash"]]

    assert (live.mean() < 0).all(), (
        "the three real configurations should all have negative Sharpe; the fixture is not set up right"
    )
    # This is a statement about **the number 0.0**, not about `_series_sharpe` -- so it holds
    # both before and after the fix, and what it proves is that the consequence of "filling 0.0"
    # is real: that never-moving column ranks above every truly losing one.
    assert float(live.mean().max()) < 0.0, (
        "fixture not set up right: 0.0 should beat every real loss"
    )


def test_the_neighbouring_column_scorer_already_says_undefined_positive_control() -> None:
    """Positive control 2: **the same module**'s neighbouring yardstick already answered correctly
    long ago.

    `_col_sharpe` gives `-inf` for the same zero-variance column. This also proves: (1)
    "undefined" already has ready-made semantics here, (2) so the red above is **two yardsticks
    that disagree**, not "Sharpe simply cannot be defined".
    """
    block = _matrix_with_an_inert_config()

    scored = _col_sharpe(block)

    assert scored["cash"] == -np.inf
    assert np.isfinite(scored.drop("cash")).all()


def test_a_moving_path_is_untouched_positive_control() -> None:
    """Positive control 3: non-degenerate paths are unchanged bit for bit -- this is not a change
    that "rewrites all the numbers".
    """
    x = pd.Series([0.01, -0.02, 0.03, 0.005, -0.001])

    assert _series_sharpe(x) == float(x.mean() / x.std(ddof=0))
