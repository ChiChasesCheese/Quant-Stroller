"""Post-IPO event-time factors — causality and cohort-window spec (family ``ipo_first_month``).

The single property that matters: at event age ``a`` a factor may read the offer price and
bars up to age ``a``, and nothing else. The "day one anchor" (:func:`_at_first_age` behind
``pop`` / ``drift`` / ``turnover_decay``) is where a lookahead would hide — a forward-fill
that reached backwards would hand every date the whole cohort's future.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.ipo_event import (
    cohort_rank,
    discount_to_offer,
    drift,
    pop,
    turnover_decay,
)

DATES = pd.DatetimeIndex(
    pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"], utc=True)
)


def _frame(values: list[list[float | None]], columns: tuple[str, ...] = ("A", "B")) -> pd.DataFrame:
    return pd.DataFrame(values, index=DATES, columns=list(columns))


def _age() -> pd.DataFrame:
    """A listed on date 0 (ages 1..4); B lists one date later (NaN, then ages 1..3)."""
    return _frame([[1.0, np.nan], [2.0, 1.0], [3.0, 2.0], [4.0, 3.0]])


def _close() -> pd.DataFrame:
    return _frame([[20.0, None], [22.0, 50.0], [24.0, 45.0], [30.0, 40.0]])


def _offer() -> pd.DataFrame:
    return _frame([[10.0, 10.0], [10.0, 10.0], [10.0, 10.0], [10.0, 10.0]])


def test_pop_holds_the_first_observable_close_over_offer() -> None:
    out = pop(_close(), _offer(), _age())

    assert out["A"].tolist() == [1.0, 1.0, 1.0, 1.0]  # 20/10 - 1, held forward
    assert pd.isna(out["B"].iloc[0])
    assert out["B"].iloc[1:].tolist() == [4.0, 4.0, 4.0]  # 50/10 - 1 from B's own age 1


def test_pop_is_nan_before_a_name_joins_the_cohort() -> None:
    """The forward-fill anchor must never reach backwards: B's age-1 close is a *future*
    observation on date 0, and a factor that leaked it would be trading tomorrow's price."""
    out = pop(_close(), _offer(), _age())

    assert pd.isna(out.loc[DATES[0], "B"])


def test_drift_is_zero_at_age_one_and_measures_return_since_then() -> None:
    out = drift(_close(), _age())

    assert out["A"].tolist() == pytest.approx([0.0, 0.1, 0.2, 0.5])
    assert out["B"].iloc[1] == pytest.approx(0.0)
    assert out["B"].iloc[3] == pytest.approx(40.0 / 50.0 - 1.0)


def test_discount_to_offer_is_negative_for_a_broken_deal() -> None:
    close = _frame([[8.0, None], [9.0, 12.0], [11.0, 12.0], [11.0, 12.0]])

    out = discount_to_offer(close, _offer(), _age())

    assert out.loc[DATES[0], "A"] == pytest.approx(-0.2)
    assert out.loc[DATES[2], "A"] == pytest.approx(0.1)


def test_turnover_decay_compares_recent_dollar_volume_to_day_one() -> None:
    close = _frame([[10.0, None], [10.0, 10.0], [10.0, 10.0], [10.0, 10.0]])
    volume = _frame([[100.0, None], [100.0, 200.0], [25.0, 200.0], [25.0, 200.0]])

    out = turnover_decay(close, volume, _age(), window=1)

    assert out.loc[DATES[0], "A"] == pytest.approx(0.0)
    assert out.loc[DATES[2], "A"] == pytest.approx(np.log(0.25))
    assert out.loc[DATES[3], "B"] == pytest.approx(0.0)


def test_turnover_decay_reads_nan_not_minus_inf_on_a_zero_volume_day() -> None:
    """A no-trade day is a missing reading. As -inf it would sort to the bottom of every
    cross-section and turn a data hole into a deliberate position."""
    close = _frame([[10.0, 10.0], [10.0, 10.0], [10.0, 10.0], [10.0, 10.0]])
    volume = _frame([[100.0, 100.0], [0.0, 100.0], [0.0, 100.0], [0.0, 100.0]])

    out = turnover_decay(close, volume, _age(), window=1)

    assert pd.isna(out.loc[DATES[3], "A"])
    assert not np.isinf(out.to_numpy(dtype="float64")[~pd.isna(out.to_numpy())]).any()


def test_factors_never_produce_a_value_outside_the_cohort_window() -> None:
    """``age`` is NaN outside the visible window; every factor must inherit that mask, or
    the "young listings" cross-section quietly becomes the whole market."""
    age = _frame([[1.0, np.nan], [2.0, np.nan], [np.nan, 1.0], [np.nan, 2.0]])
    close, offer = _close(), _offer()
    volume = _frame([[1.0, 1.0], [1.0, 1.0], [1.0, 1.0], [1.0, 1.0]])

    for out in (
        pop(close, offer, age),
        drift(close, age),
        discount_to_offer(close, offer, age),
        turnover_decay(close, volume, age),
    ):
        assert out.isna()[age.isna()].all().all()


def test_cohort_rank_is_a_percentile_among_the_eligible_names_only() -> None:
    factor = _frame([[1.0, 5.0], [2.0, 6.0], [3.0, 7.0], [4.0, 8.0]])
    eligible = _frame([[True, True], [True, False], [True, True], [False, False]]).astype(bool)

    out = cohort_rank(factor, eligible)

    assert out.loc[DATES[0]].tolist() == [0.5, 1.0]
    assert out.loc[DATES[1], "A"] == 1.0  # alone → top of its own cross-section
    assert pd.isna(out.loc[DATES[1], "B"])
    assert out.loc[DATES[3]].isna().all()
