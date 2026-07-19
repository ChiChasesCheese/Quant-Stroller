from __future__ import annotations

from unittest.mock import patch

from quant.data.fundamentals.edgar import EdgarFundamentalSource, parse_companyfacts

# Minimal companyfacts shape: same period reported by a 10-Q and later a 10-K.
_PAYLOAD = {
    "facts": {
        "us-gaap": {
            "Assets": {
                "units": {
                    "USD": [
                        {"end": "2023-12-31", "val": 100, "filed": "2024-02-01", "form": "10-K"},
                        {"end": "2024-03-31", "val": 110, "filed": "2024-05-01", "form": "10-Q"},
                    ]
                }
            },
            "Liabilities": {
                "units": {
                    "USD": [{"end": "2023-12-31", "val": 40, "filed": "2024-02-01", "form": "10-K"}]
                }
            },
        }
    }
}


def test_parse_preserves_filed_dates_and_schema() -> None:
    df = parse_companyfacts(_PAYLOAD, "AAA", "0000000001", ["Assets"])
    assert list(df.columns) == [
        "ticker",
        "cik",
        "concept",
        "period_start",
        "period_end",
        "filed_date",
        "value",
        "form",
        "unit",
    ]
    assert df["period_start"].isna().all()  # instant facts (no "start") → NaT
    assert len(df) == 2  # both as-reported versions kept
    assert set(df["filed_date"].astype(str).str[:10]) == {"2024-02-01", "2024-05-01"}
    assert df["filed_date"].dt.tz is not None
    assert df["value"].tolist() == [100.0, 110.0]


def test_parse_keeps_period_start_for_flow_facts() -> None:
    payload = {
        "facts": {
            "us-gaap": {
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            # same period_end, two durations (quarter vs annual)
                            {
                                "start": "2024-01-01",
                                "end": "2024-03-31",
                                "val": 5,
                                "filed": "2024-05-01",
                                "form": "10-Q",
                            },
                            {
                                "start": "2023-04-01",
                                "end": "2024-03-31",
                                "val": 20,
                                "filed": "2024-05-01",
                                "form": "10-Q",
                            },
                        ]
                    }
                }
            }
        }
    }
    df = parse_companyfacts(payload, "AAA", "1", ["NetIncomeLoss"])
    dur = (df["period_end"] - df["period_start"]).dt.days
    assert sorted(dur.tolist()) == [90, 365]  # both durations preserved, distinguishable


def test_parse_only_requested_concepts() -> None:
    df = parse_companyfacts(_PAYLOAD, "AAA", "0000000001", ["Assets"])
    assert set(df["concept"]) == {"Assets"}  # Liabilities not requested


def test_fetch_maps_ticker_to_cik_and_concats() -> None:
    src = EdgarFundamentalSource(cik_map={"AAA": "0000000001"})
    with patch.object(src, "_fetch_companyfacts", return_value=_PAYLOAD):
        df = src.fetch(["AAA"], ["Assets"])
    assert len(df) == 2
    assert set(df["ticker"]) == {"AAA"}


def test_fetch_skips_unknown_ticker() -> None:
    src = EdgarFundamentalSource(cik_map={})
    df = src.fetch(["NOPE"], ["Assets"])
    assert df.empty


def test_fetch_skips_companyfacts_404() -> None:
    import requests

    src = EdgarFundamentalSource(cik_map={"ETF": "0001041130", "AAA": "0000000001"})

    def fake(cik: str) -> dict:  # type: ignore[type-arg]
        if cik == "0001041130":
            raise requests.HTTPError("404")  # ETF/trust has no companyfacts
        return _PAYLOAD

    with patch.object(src, "_fetch_companyfacts", side_effect=fake):
        df = src.fetch(["ETF", "AAA"], ["Assets"])
    assert set(df["ticker"]) == {"AAA"}  # the 404 ticker is skipped, not a crash
