"""OpenBB fundamentals — must not be marked production PIT without filed_date."""

from __future__ import annotations

import pandas as pd
import pytest

from quant.data.openbb.fundamental_src import OpenBBFundamentalSource
from quant.data.openbb.to_fundamentals import (
    OpenBBPitForbiddenError,
    assert_not_production_pit,
    to_fundamentals,
)


def test_assert_not_production_pit_blocks_false_pit() -> None:
    with pytest.raises(OpenBBPitForbiddenError):
        assert_not_production_pit(pit=True, has_filed_date=False)


def test_source_constructor_rejects_pit_true() -> None:
    with pytest.raises(OpenBBPitForbiddenError):
        OpenBBFundamentalSource(pit=True)


def test_to_fundamentals_allows_missing_filed_date_for_exploration() -> None:
    raw = pd.DataFrame({"period_end": ["2024-03-31"], "value": [1.23]})
    out = to_fundamentals(raw, ticker="AAPL", concept="revenue")
    assert out["filed_date"].isna().all()
    assert out["value"].iloc[0] == 1.23
