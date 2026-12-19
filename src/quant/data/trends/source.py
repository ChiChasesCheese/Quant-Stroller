"""Google Trends interest-over-time → normalized as-of snapshot records.

Primary source: the community ``pytrends`` client (optional ``[trends]`` extra,
lazily imported so the hermetic tests and the rest of the repo never need it).
``pytrends`` returns a wide ``interest_over_time`` frame (index = date, one
column per keyword, plus an ``isPartial`` flag column); ``normalize_iot`` turns
it into long ``RECORD_COLS`` tagged with the pull ``as_of`` and drops the
in-progress ``isPartial`` tail (that last bucket is revised upward as the period
completes — keeping it is a small lookahead of its own).

Google re-normalizes interest per pull, so every fetch is a *snapshot*: the
store keeps all of them keyed by ``as_of`` and a signal reads only ``as_of <= t``
(see ``store`` / ``pit``). Google also rate-limits datacenter IPs aggressively
(HTTP 429); the archiver is expected to run from a residential/proxied path and
snapshot forward over time — deep clean history is not available, which the
contract states plainly.

Signal #3 of the top-escape (bull-top) family — "search volume of the sector heat keywords starts to fall": concept-keyword
search interest (HBM / storage / optical interconnect …) rolling over means attention has saturated and the
marginal buyer is thinning. The hard part is PIT: Google Trends returns interest
**normalized 0-100 within the requested window**, and it **re-normalizes on every pull** —
the same historical date's value differs between a pull made in 2024 and one made in 2026.
So a value is only honest *as of the day it was pulled*. Each record therefore carries an
``as_of`` (the pull date); a signal at time ``t`` may read only snapshots with
``as_of <= t`` (see ``store.read_as_of`` / ``pit.saturation_state``). Using today's
re-normalized series on history is lookahead and is forbidden — hence the snapshot store
rather than a single mutable series.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

RECORD_COLS = [
    "keyword",  # the search term (concept word, e.g. "HBM")
    "date",  # the observation date (UTC midnight) the interest value is for
    "interest",  # Google's 0-100 normalized interest for that date, within the pull window
    "as_of",  # the pull date (UTC midnight) — the PIT anchor; the value is honest only as-of this
]


def empty_records() -> pd.DataFrame:
    return pd.DataFrame(columns=RECORD_COLS)


def normalize_iot(iot: pd.DataFrame, keywords: list[str], as_of: pd.Timestamp) -> pd.DataFrame:
    """Normalize a pytrends ``interest_over_time`` frame into RECORD_COLS (pure, no network).

    Drops the ``isPartial`` flag column and any row flagged partial (the trailing
    in-progress bucket), keeps the requested ``keywords`` that are present, and
    tags every observation with the pull ``as_of``. Returns an empty frame if
    nothing usable remains.
    """
    if iot is None or iot.empty:
        return empty_records()
    df = iot.copy()
    partial = df["isPartial"].astype(bool) if "isPartial" in df.columns else None
    df = df.drop(columns=[c for c in ("isPartial",) if c in df.columns])
    if partial is not None:
        df = df.loc[~partial.to_numpy()]
    cols = [k for k in keywords if k in df.columns]
    if df.empty or not cols:
        return empty_records()
    dates = pd.DatetimeIndex(pd.to_datetime(df.index, utc=True))
    as_of = pd.Timestamp(as_of)
    if as_of.tzinfo is None:
        as_of = as_of.tz_localize("UTC")
    records: list[dict[str, object]] = []
    for kw in cols:
        vals = pd.to_numeric(df[kw], errors="coerce")
        for d, v in zip(dates, vals, strict=True):
            if pd.isna(v):
                continue
            records.append({"keyword": kw, "date": d, "interest": float(v), "as_of": as_of})
    if not records:
        return empty_records()
    return pd.DataFrame(records, columns=RECORD_COLS)


class PytrendsSource:
    name = "pytrends"

    def __init__(self, *, hl: str = "en-US", tz: int = 0, timeout: float = 30.0) -> None:
        self.hl = hl
        self.tz = tz
        self.timeout = timeout

    def _client(self) -> Any:
        try:
            from pytrends.request import TrendReq
        except ModuleNotFoundError as exc:  # pragma: no cover - exercised only off the extra
            raise RuntimeError(
                "PytrendsSource needs the optional `pytrends` client: `uv sync --extra trends`."
            ) from exc
        return TrendReq(hl=self.hl, tz=self.tz, timeout=(self.timeout, self.timeout))

    def fetch(
        self, keywords: list[str], as_of: pd.Timestamp, *, timeframe: str = "today 5-y"
    ) -> pd.DataFrame:
        """Pull interest-over-time for ``keywords`` and tag it with the pull ``as_of``.

        Google caps a request at 5 keywords; callers with more should batch.
        Raises on transport error (429 rate-limit is the common datacenter case).
        """
        client = self._client()
        client.build_payload(keywords, timeframe=timeframe)
        iot = client.interest_over_time()
        return normalize_iot(iot, keywords, as_of)
