"""Net-share-issuance factor: the cross-sectional expression of the 逃顶 supply axis.

The market-level issuance state REJECTed as a timing overlay (see
`research/rejected/top_attention_flow_overlay.md`); the literature's effect
(Daniel-Titman 2006 / Pontiff-Woodgate 2008) is per-firm and slow. This is that
factor: trailing change in PIT shares outstanding, signed so that *shrinking*
float scores high.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.net_share_issuance import net_issuance_score, share_change_panel
from quant.data.fundamentals.base import RECORD_COLS


def _dates(n: int = 400) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")


def _facts(rows: list[tuple[str, str, float]]) -> pd.DataFrame:
    """rows = [(ticker, filed_date, shares)] -> a companyfacts-shaped record frame."""
    return pd.DataFrame(
        {
            "ticker": [t for t, _, _ in rows],
            "cik": "0",
            "concept": "CommonStockSharesOutstanding",
            "period_start": pd.NaT,
            "period_end": pd.to_datetime([d for _, d, _ in rows], utc=True),
            "filed_date": pd.to_datetime([d for _, d, _ in rows], utc=True),
            "value": [v for _, _, v in rows],
            "form": "10-Q",
            "unit": "shares",
        },
        columns=RECORD_COLS,
    )


def test_issuer_scores_negative_and_repurchaser_scores_positive() -> None:
    dates = _dates()
    facts = _facts(
        [
            ("DILUTE", "2020-01-02", 100e6),
            ("DILUTE", "2021-01-04", 130e6),  # +30% float
            ("BUYBACK", "2020-01-02", 100e6),
            ("BUYBACK", "2021-01-04", 80e6),  # -20% float
        ]
    )
    score = net_issuance_score(facts, dates, window_days=252)
    last = score.iloc[-1]
    assert last["DILUTE"] < 0  # issuing dilutes -> low score
    assert last["BUYBACK"] > 0  # shrinking float -> high score
    assert last["BUYBACK"] > last["DILUTE"]


def test_share_change_is_pit_invisible_before_its_filing_date() -> None:
    dates = _dates()
    filed = dates[300]
    facts = _facts([("X", str(dates[0].date()), 100e6), ("X", str(filed.date()), 200e6)])
    panel = share_change_panel(facts, dates, window_days=252)
    # the doubling is filed at `filed`; the day before must not know about it
    assert pd.isna(panel.loc[dates[299], "X"]) or panel.loc[dates[299], "X"] == 0.0
    assert panel.loc[filed, "X"] > 0.5  # log(2) ~ 0.69, visible from the filing day


def test_warmup_is_nan_not_zero_so_it_is_never_ranked() -> None:
    dates = _dates()
    facts = _facts([("X", "2020-01-02", 100e6)])
    score = net_issuance_score(facts, dates, window_days=252)
    assert score["X"].iloc[:200].isna().all()


def test_non_positive_share_counts_are_dropped_not_logged() -> None:
    dates = _dates()
    facts = _facts(
        [("X", "2020-01-02", 0.0), ("X", "2020-06-01", -5.0), ("Y", "2020-01-02", 100e6)]
    )
    score = net_issuance_score(facts, dates, window_days=252)
    assert not np.isinf(score.to_numpy()).any()
    assert score["X"].isna().all()


def test_names_without_facts_are_absent_rather_than_zero() -> None:
    dates = _dates()
    score = net_issuance_score(_facts([("X", "2020-01-02", 100e6)]), dates, window_days=252)
    assert "GHOST" not in score.columns
