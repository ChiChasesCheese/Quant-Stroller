"""CFTC COT (Commitments of Traders) module — synthetic, zero-network.

The spec these tests pin down:

* ``normalize_cot`` turns vendor-verbatim Socrata rows (all strings) into the
  canonical typed frame keyed ``contract_code x report_date``.
* **Publication lag is modeled**: Tuesday data is released Friday 15:30 ET —
  ``cot_published_at`` computes the UTC publication timestamp, and every
  normalized row carries ``published_at``. Aligning on ``report_date`` is a
  3-day lookahead.
* ``as_of_daily`` projects weekly reports onto a daily index using
  ``published_at`` — a value visible before its publication is a violation.
* ``net_positioning_z`` is the trailing z-score feature (per contract, uses
  only reports at or before each row).
* ``fetch_cot`` pages through the Socrata API (mocked here).
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from quant.data.contract import load_contract, validate_contract
from quant.data.cot import (
    COT_DATASETS,
    as_of_daily,
    cot_published_at,
    fetch_cot,
    net_positioning_z,
    normalize_cot,
)


def _vendor_rows() -> list[dict[str, str]]:
    """Socrata legacy-endpoint shape: every value a string, vendor column names."""
    rows = []
    for i, (date, long, short) in enumerate(
        [
            ("2020-01-07T00:00:00.000", "1000", "400"),
            ("2020-01-14T00:00:00.000", "1100", "500"),
            ("2020-01-21T00:00:00.000", "900", "700"),
        ]
    ):
        rows.append(
            {
                "id": f"row{i}",
                "market_and_exchange_names": "E-MINI S&P 500 - CHICAGO MERCANTILE EXCHANGE",
                "contract_market_name": "E-MINI S&P 500",
                "cftc_contract_market_code": "13874A",
                "report_date_as_yyyy_mm_dd": date,
                "open_interest_all": "2000",
                "noncomm_positions_long_all": long,
                "noncomm_positions_short_all": short,
                "comm_positions_long_all": "600",
                "comm_positions_short_all": "800",
            }
        )
    return rows


# ---------------------------------------------------------------- published_at


def test_tuesday_report_publishes_friday_1530_et() -> None:
    """2020-01-07 is a Tuesday; release is Friday 2020-01-10 15:30 ET = 20:30 UTC."""
    pub = cot_published_at(pd.Timestamp("2020-01-07"))
    assert pub == pd.Timestamp("2020-01-10 20:30", tz="UTC")


def test_holiday_shifted_report_rolls_to_next_friday() -> None:
    """A Wednesday report date (holiday week) still publishes on a Friday, ≥3 days later."""
    pub = cot_published_at(pd.Timestamp("2020-01-08"))  # Wednesday
    assert pub.tz_convert("America/New_York").weekday() == 4
    assert pub - pd.Timestamp("2020-01-08", tz="UTC") >= pd.Timedelta(days=3)


def test_published_at_is_utc() -> None:
    assert str(cot_published_at(pd.Timestamp("2020-01-07")).tz) == "UTC"


# ------------------------------------------------------------------- normalize


def test_normalize_types_and_canonical_columns() -> None:
    df = normalize_cot(pd.DataFrame(_vendor_rows()))
    assert list(df.columns) == [
        "contract_code",
        "market_name",
        "report_date",
        "published_at",
        "open_interest",
        "noncomm_long",
        "noncomm_short",
        "comm_long",
        "comm_short",
        "net_noncomm",
        "net_noncomm_frac",
    ]
    assert df["report_date"].dt.tz is not None  # tz-aware UTC
    assert df["published_at"].dt.tz is not None
    assert df["open_interest"].dtype.kind == "f"


def test_normalize_net_positioning_math() -> None:
    df = normalize_cot(pd.DataFrame(_vendor_rows()))
    first = df.iloc[0]
    assert first["net_noncomm"] == 600.0  # 1000 - 400
    assert first["net_noncomm_frac"] == pytest.approx(0.3)  # 600 / 2000


def test_normalize_every_row_has_published_at_after_report_date() -> None:
    df = normalize_cot(pd.DataFrame(_vendor_rows()))
    assert (df["published_at"] > df["report_date"]).all()
    assert (df["published_at"] - df["report_date"] >= pd.Timedelta(days=3)).all()


def test_normalize_sorted_by_contract_then_date() -> None:
    df = normalize_cot(pd.DataFrame(_vendor_rows()).sample(frac=1, random_state=7))
    assert df["report_date"].is_monotonic_increasing


def test_normalize_zero_open_interest_yields_nan_frac() -> None:
    rows = _vendor_rows()
    rows[0]["open_interest_all"] = "0"
    df = normalize_cot(pd.DataFrame(rows))
    assert pd.isna(df.iloc[0]["net_noncomm_frac"])


# -------------------------------------------------------------- daily as-of alignment


def test_value_visible_before_published_at_is_a_violation() -> None:
    """The core PIT spec: a report's value must be NaN on every day before published_at."""
    df = normalize_cot(pd.DataFrame(_vendor_rows()[:1]))  # one report: 2020-01-07, pub 01-10
    index = pd.date_range("2020-01-06", "2020-01-15", freq="D", tz="UTC")
    panel = as_of_daily(df, index, "net_noncomm_frac")
    visible = panel["13874A"].dropna()
    assert visible.index.min() >= df["published_at"].iloc[0]
    # report_date (01-07) through publication eve (01-10 00:00 < 15:30 ET) must be blank
    assert panel["13874A"].loc[: pd.Timestamp("2020-01-10", tz="UTC")].isna().all()


def test_as_of_daily_carries_value_forward_until_next_release() -> None:
    df = normalize_cot(pd.DataFrame(_vendor_rows()))
    index = pd.date_range("2020-01-06", "2020-01-31", freq="D", tz="UTC")
    panel = as_of_daily(df, index, "net_noncomm_frac")
    # week between first (pub 01-10) and second (pub 01-17) release holds the first value
    assert panel["13874A"].loc[pd.Timestamp("2020-01-13", tz="UTC")] == pytest.approx(0.3)
    assert panel["13874A"].loc[pd.Timestamp("2020-01-16", tz="UTC")] == pytest.approx(0.3)
    # after the second release, the second value
    assert panel["13874A"].loc[pd.Timestamp("2020-01-20", tz="UTC")] == pytest.approx(0.3)


def test_as_of_daily_multiple_contracts_are_columns() -> None:
    rows = _vendor_rows()
    other = dict(rows[0], cftc_contract_market_code="098662", contract_market_name="USD INDEX")
    df = normalize_cot(pd.DataFrame([*rows, other]))
    index = pd.date_range("2020-01-06", "2020-01-31", freq="D", tz="UTC")
    panel = as_of_daily(df, index, "net_noncomm_frac")
    assert set(panel.columns) == {"13874A", "098662"}


# ---------------------------------------------------------------- z-score feature


def test_net_positioning_z_is_trailing_and_causal() -> None:
    """z at report r uses only reports ≤ r: constant history then a jump → positive z."""
    n = 30
    dates = pd.date_range("2020-01-07", periods=n, freq="7D", tz="UTC")
    df = pd.DataFrame(
        {
            "contract_code": "13874A",
            "report_date": dates,
            "net_noncomm_frac": [0.1] * (n - 1) + [0.5],
        }
    )
    z = net_positioning_z(df, window=26, min_periods=10)
    assert z["13874A"].iloc[-1] > 3.0  # the jump is a fat positive z
    # constant stretch has zero std -> z undefined (NaN), never inf
    assert not z["13874A"].iloc[:-1].dropna().abs().gt(1e6).any()


def test_net_positioning_z_warmup_is_nan() -> None:
    dates = pd.date_range("2020-01-07", periods=8, freq="7D", tz="UTC")
    df = pd.DataFrame(
        {"contract_code": "13874A", "report_date": dates, "net_noncomm_frac": range(8)}
    )
    z = net_positioning_z(df, window=26, min_periods=10)
    assert z["13874A"].isna().all()  # below min_periods everywhere


def test_net_positioning_z_known_value() -> None:
    """Alternating ±1 series: mean 0, population std 1 → z of the last (+1) report is 1."""
    n = 20
    dates = pd.date_range("2020-01-07", periods=n, freq="7D", tz="UTC")
    df = pd.DataFrame(
        {
            "contract_code": "13874A",
            "report_date": dates,
            "net_noncomm_frac": [1.0, -1.0] * (n // 2),
        }
    )
    z = net_positioning_z(df, window=n, min_periods=n)
    assert z["13874A"].iloc[-1] == pytest.approx(-1.0, abs=0.06)  # last obs is -1


# ------------------------------------------------------------------------ fetch


def _page(rows: list[dict[str, str]]) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = rows
    return resp


def test_fetch_cot_pages_until_short_page() -> None:
    rows = _vendor_rows()
    with patch("quant.data.cot.requests.get") as get:
        get.side_effect = [_page(rows[:2]), _page(rows[2:])]  # full page then short page
        df = fetch_cot("legacy", page_size=2)
    assert len(df) == 3
    assert get.call_count == 2
    # vendor columns kept verbatim (raw discipline)
    assert "cftc_contract_market_code" in df.columns
    url = get.call_args_list[0].args[0]
    assert COT_DATASETS["legacy"] in url


def test_fetch_cot_filters_by_dates_and_codes() -> None:
    with patch("quant.data.cot.requests.get") as get:
        get.side_effect = [_page(_vendor_rows())]
        fetch_cot(
            "legacy",
            start=pd.Timestamp("2020-01-01"),
            end=pd.Timestamp("2020-02-01"),
            contract_codes=["13874A"],
            page_size=1000,
        )
    params: dict[str, Any] = get.call_args_list[0].kwargs["params"]
    where = params["$where"]
    assert "2020-01-01" in where and "2020-02-01" in where and "13874A" in where


def test_fetch_cot_unknown_dataset_rejected() -> None:
    with pytest.raises(KeyError):
        fetch_cot("nope")


# --------------------------------------------------------------------- contract


def test_cftc_cot_contract_validates_archived_sample() -> None:
    """The committed contract's declared schema matches what the archiver writes."""
    contract = load_contract("config/data_contracts/cftc_cot.yaml")
    assert contract.grain == "contract_code x report_date"
    assert "published_at" in contract.schema  # the lag column is contractual
    assert contract.pit is True

    raw = pd.DataFrame(_vendor_rows())
    archived = raw.assign(
        report_date_as_yyyy_mm_dd=pd.to_datetime(raw["report_date_as_yyyy_mm_dd"]),
        published_at=pd.to_datetime(raw["report_date_as_yyyy_mm_dd"]).map(cot_published_at),
        **{
            c: pd.to_numeric(raw[c])
            for c in raw.columns
            if c.endswith("_all") or c == "open_interest_all"
        },
    )
    verdict = validate_contract(
        contract, archived, asof=archived["report_date_as_yyyy_mm_dd"].max()
    )
    failed = [c for c in verdict.checks if c.severity.value == "fail"]
    assert not failed, failed
