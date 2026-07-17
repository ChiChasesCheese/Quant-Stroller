"""JKPFactorSource: bucket-listing discovery, schema-tolerant parse, and the
entitlement wall (403 -> JKPUnavailableError). Network is mocked."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pandas as pd
import pytest

from quant.data.factors.base import FACTOR_COLS
from quant.data.factors.sources.jkp_src import JKPFactorSource, JKPUnavailableError

_LIST_XML = """<?xml version="1.0"?>
<ListBucketResult>
  <Key>analysis/[usa]_[ret_12_1]_[monthly]_[vw_cap].csv</Key>
  <Key>analysis/[usa]_[qmj]_[monthly]_[vw_cap].csv</Key>
  <Key>analysis/[usa]_[value]_[daily]_[vw_cap].csv</Key>
  <Key>analysis/[usa]_[value]_[monthly]_[vw_cap].csv</Key>
  <Key>analysis/[usa]_[size]_[monthly]_[ew].csv</Key>
</ListBucketResult>"""

_ANALYSIS_CSV = """location,name,freq,weighting,date,ret
usa,ret_12_1,monthly,vw_cap,1965-01-31,0.0123
usa,ret_12_1,monthly,vw_cap,1965-02-28,-0.0045
"""


def _resp(status: int, text: str) -> Mock:
    m = Mock()
    m.status_code = status
    m.text = text
    m.raise_for_status = Mock()
    return m


def test_list_characteristics_filters_country_freq_weighting() -> None:
    src = JKPFactorSource(country="usa", weighting="vw_cap")
    with patch.object(src, "_get", return_value=_resp(200, _LIST_XML)):
        chars = src.list_characteristics()
    # only monthly + vw_cap + usa -> ret_12_1, qmj, value (daily value & ew size excluded)
    assert chars == ["qmj", "ret_12_1", "value"]


def test_fetch_parses_decimal_returns_month_end() -> None:
    src = JKPFactorSource()
    with patch.object(src, "_get", return_value=_resp(200, _ANALYSIS_CSV)):
        df = src.fetch(
            ["ret_12_1"], datetime(1965, 1, 1, tzinfo=UTC), datetime(2022, 12, 31, tzinfo=UTC)
        )
    assert list(df.columns) == FACTOR_COLS
    assert df["factor_id"].unique().tolist() == ["ret_12_1"]
    assert df["ret"].tolist() == pytest.approx([0.0123, -0.0045])
    assert df["date"].iloc[0] == pd.Timestamp("1965-01-31", tz="UTC")  # month-end UTC


def test_fetch_raises_typed_error_on_entitlement_wall() -> None:
    src = JKPFactorSource()
    with (
        patch.object(src, "_get", return_value=_resp(403, "AccessDenied")),
        pytest.raises(JKPUnavailableError, match="entitlement-gated"),
    ):
        src.fetch(
            ["ret_12_1"], datetime(1965, 1, 1, tzinfo=UTC), datetime(2022, 12, 31, tzinfo=UTC)
        )


def test_fetch_skips_unknown_characteristic_404() -> None:
    src = JKPFactorSource()
    with patch.object(src, "_get", return_value=_resp(404, "not found")):
        df = src.fetch(["nope"], datetime(1965, 1, 1, tzinfo=UTC), datetime(2022, 1, 1, tzinfo=UTC))
    assert df.empty
