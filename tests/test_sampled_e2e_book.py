"""Book-level execution-drift aggregation for the sampled e2e gate.

sampled_e2e reports a per-name gap and their unweighted median — but a book's realized
execution drift is dominated by its LARGEST positions, not the median name. book_weighted_gap
weights each sampled leg's gap by its share of book gross exposure, giving a portfolio-level
(整书) drift number. Pure aggregation — testable without Nautilus.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.experiment.sampled_e2e import book_weighted_gap


def _weights() -> pd.DataFrame:
    idx = pd.date_range("2022-01-03", periods=4, freq="B")
    # AAA carries most of the book gross; BBB a sliver.
    return pd.DataFrame({"AAA": [0.9, 0.9, 0.9, 0.9], "BBB": [0.1, 0.1, 0.1, 0.1]}, index=idx)


def test_book_gap_is_weighted_by_book_gross() -> None:
    table = pd.DataFrame(
        [
            {"code": "AAA", "side": "long", "gap_bps": 100.0},
            {"code": "BBB", "side": "long", "gap_bps": -300.0},
        ]
    )
    # 0.9*100 + 0.1*(-300) = 90 - 30 = 60, normalized by gross (1.0) -> 60
    assert book_weighted_gap(table, _weights()) == pytest.approx(60.0)


def test_unweighted_median_would_mislead() -> None:
    # median of {100, -300} = -100; the book number (dominated by the 0.9 name) is +60.
    table = pd.DataFrame([{"code": "AAA", "gap_bps": 100.0}, {"code": "BBB", "gap_bps": -300.0}])
    assert np.median(table["gap_bps"]) == -100.0
    assert book_weighted_gap(table, _weights()) == pytest.approx(60.0)


def test_empty_table_is_nan() -> None:
    assert np.isnan(book_weighted_gap(pd.DataFrame(columns=["code", "gap_bps"]), _weights()))


def test_names_absent_from_book_ignored() -> None:
    table = pd.DataFrame([{"code": "GHOST", "gap_bps": 999.0}, {"code": "AAA", "gap_bps": 100.0}])
    # GHOST has no book weight -> contributes nothing; result is AAA's gap.
    assert book_weighted_gap(table, _weights()) == pytest.approx(100.0)
