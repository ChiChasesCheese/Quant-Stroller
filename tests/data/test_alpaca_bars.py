"""alpaca_bars — event-driven SIP minute archive (qs-ovou). Offline: a fake getter stands in
for the API, so these pin request shape, paging, idempotence and the ticker mapping."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from quant.data.alpaca_bars import (
    BAR_COLS,
    alpaca_minute_bars,
    alpaca_symbol,
    archive_symbol_days,
    archived_requests,
    fetch_day,
)


def _bar(t: str, px: float) -> dict[str, Any]:
    return {"t": t, "o": px, "h": px + 1, "l": px - 1, "c": px + 0.5, "v": 100, "n": 3, "vw": px}


class FakeAPI:
    """Serves two pages for whatever symbols are asked; records every call."""

    def __init__(self, known: set[str]) -> None:
        self.known = known
        self.calls: list[dict[str, Any]] = []

    def __call__(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(dict(params))
        syms = [s for s in params["symbols"].split(",") if s in self.known]
        if "page_token" not in params:
            bars = {s: [_bar("2024-06-10T13:30:00Z", 10.0)] for s in syms}
            return {"bars": bars, "next_page_token": "p2"}
        return {
            "bars": {s: [_bar("2024-06-10T13:31:00Z", 11.0)] for s in syms},
            "next_page_token": None,
        }


def test_symbol_mapping() -> None:
    assert alpaca_symbol("BRK-B") == "BRK.B"
    assert alpaca_symbol("PL_old") == "PL"
    assert alpaca_symbol("AAPL") == "AAPL"


def test_fetch_day_pages_and_pins_the_request() -> None:
    api = FakeAPI({"AAA", "BBB"})
    got = fetch_day(["BBB", "AAA"], date(2024, 6, 10), getter=api)
    assert {s: len(b) for s, b in got.items()} == {"AAA": 2, "BBB": 2}
    first = api.calls[0]
    assert first["symbols"] == "AAA,BBB"
    assert first["timeframe"] == "1Min" and first["feed"] == "sip"
    assert first["adjustment"] == "raw" and first["asof"] == "2024-06-10"
    # regular session in UTC, DST-correct (EDT in June): 13:30Z .. 20:00Z
    assert first["start"] == "2024-06-10T13:30:00Z" and first["end"] == "2024-06-10T20:00:00Z"
    assert api.calls[1]["page_token"] == "p2"


def test_winter_session_bounds_follow_est() -> None:
    api = FakeAPI({"AAA"})
    fetch_day(["AAA"], date(2024, 1, 10), getter=api)
    assert api.calls[0]["start"] == "2024-01-10T14:30:00Z"


def test_archive_is_idempotent_records_empties_and_maps_codes(tmp_path: Path) -> None:
    api = FakeAPI({"PL", "BRK.B"})
    day = date(2024, 6, 10)
    stats = archive_symbol_days({day: ["PL_old", "BRK-B", "GONE"]}, getter=api, root=tmp_path)
    assert stats == {"days_written": 1, "codes_fetched": 2, "codes_empty": 1, "codes_skipped": 0}
    bars = alpaca_minute_bars(day, root=tmp_path)
    assert list(bars.columns) == BAR_COLS
    assert set(bars["code"]) == {"PL_old", "BRK-B"}
    assert set(bars["symbol"]) == {"PL", "BRK.B"}
    assert bars["ts"].dt.tz is not None and len(bars) == 4

    n_calls = len(api.calls)
    again = archive_symbol_days({day: ["PL_old", "BRK-B", "GONE"]}, getter=api, root=tmp_path)
    assert again["codes_skipped"] == 3 and len(api.calls) == n_calls  # nothing re-fetched

    api.known.add("NEW")
    archive_symbol_days({day: ["NEW"]}, getter=api, root=tmp_path)  # appends, keeps the rest
    assert set(alpaca_minute_bars(day, root=tmp_path)["code"]) == {"PL_old", "BRK-B", "NEW"}
    assert archived_requests(tmp_path) == {day: {"PL_old", "BRK-B", "GONE", "NEW"}}


def test_reader_subset_and_missing_day(tmp_path: Path) -> None:
    api = FakeAPI({"AAA", "BBB"})
    day = date(2024, 6, 10)
    archive_symbol_days({day: ["AAA", "BBB"]}, getter=api, root=tmp_path)
    sub = alpaca_minute_bars("2024-06-10", ["BBB"], root=tmp_path)
    assert set(sub["code"]) == {"BBB"}
    assert sub["ts"].is_monotonic_increasing
    assert alpaca_minute_bars(date(2024, 6, 11), root=tmp_path).empty
    assert isinstance(sub["close"].iloc[0], float) or pd.api.types.is_float(sub["close"].iloc[0])


def test_resolution_order_session_date_then_last_ticker_then_pre_bankruptcy(
    tmp_path: Path,
) -> None:
    """Most names resolve on the session date in one batch; only the misses pay extra calls."""

    class Renamed(FakeAPI):
        def __call__(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
            hide = {"CTRA"} if params["asof"] == "2016-03-01" else set()  # COG back then
            self.known -= hide
            try:
                return super().__call__(url, params)
            finally:
                self.known |= hide

    api = Renamed({"CTRA", "AAA", "SAVE"})
    day = date(2016, 3, 1)
    stats = archive_symbol_days(
        {day: ["CTRA", "AAA", "SAVEQ"]},
        getter=api,
        root=tmp_path,
        asof={"CTRA": date(2026, 7, 2), "SAVEQ": date(2025, 3, 12)},
    )
    assert stats["codes_fetched"] == 3 and stats["codes_empty"] == 0
    firsts = [(c["asof"], c["symbols"]) for c in api.calls if "page_token" not in c]
    assert firsts[0] == ("2016-03-01", "AAA,CTRA,SAVEQ")
    assert ("2025-03-12", "SAVEQ") in firsts and ("2026-07-02", "CTRA") in firsts
    assert firsts[-1] == ("2016-03-01", "SAVE")
    bars = alpaca_minute_bars(day, root=tmp_path)
    by_code = bars.groupby("code")[["symbol", "asof"]].first().to_dict("index")
    assert by_code["AAA"] == {"symbol": "AAA", "asof": "2016-03-01"}
    assert by_code["CTRA"] == {"symbol": "CTRA", "asof": "2026-07-02"}
    assert by_code["SAVEQ"] == {"symbol": "SAVE", "asof": "2016-03-01"}


def test_workers_archive_dates_concurrently(tmp_path: Path) -> None:
    api = FakeAPI({"AAA"})
    days = {date(2024, 6, d): ["AAA"] for d in (10, 11, 12, 13)}
    stats = archive_symbol_days(days, getter=api, root=tmp_path, workers=3)
    assert stats["days_written"] == 4 and stats["codes_fetched"] == 4
    assert set(archived_requests(tmp_path)) == set(days)
