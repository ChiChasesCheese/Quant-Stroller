"""stockanalysis.com IPO calendar → normalized listing records.

``GET /ipos/<year>/__data.json?page=<n>`` is the SvelteKit data payload behind the
public IPO-history table. It is used instead of the rendered HTML because the payload is
the same data the page renders, without the markup — and because it carries the one field
that makes the axis usable: a **delisted marker**, so names that have since been acquired,
merged, or wound up are still in the list. A calendar that only knows today's survivors
would silently define away the interesting half of any post-IPO study.

Coverage is 2019 → present; earlier years answer with a stub page (:data:`FIRST_YEAR`).

The payload is `devalue <https://github.com/Rich-Harris/devalue>`_-encoded: ``nodes[i].data``
is a *flat* array in which every composite value refers to its members by index, and small
negative integers are sentinels (``-1`` undefined, ``-2`` hole, ``-3`` NaN, ±Inf, -0).
:func:`parse_ipo_payload` rehydrates it (pure, no network) so the wire format is tested
without a socket.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import requests

from quant.data.ipo.base import RECORD_COLS, IPOCalendarSource, empty_records

_URL = "https://stockanalysis.com/ipos/{year}/__data.json"
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"

#: Earliest year the vendor serves an IPO table for. Anything earlier returns a ~400-byte
#: stub, which would rehydrate to zero rows — a silent empty year. The archiver refuses the
#: request outright instead, so "my sample starts in 2019" is a stated limit of the axis
#: rather than something a reader has to infer from a short parquet.
FIRST_YEAR = 2019

#: Rows per page in the vendor's payload (its own ``defaultCount``).
_PAGE_SIZE = 500

#: devalue's sentinel encodings for values JSON cannot carry. All of them mean "no value"
#: for our purposes; NaN/Inf would only ever appear in a numeric column, where None → NaN.
_SENTINELS = {-1: None, -2: None, -3: None, -4: None, -5: None, -6: None}


def _hydrate(flat: list[Any], index: int, _depth: int = 0) -> Any:
    """Rehydrate one devalue index into a plain Python value."""
    if index in _SENTINELS:
        return _SENTINELS[index]
    if _depth > 32:  # devalue graphs may be cyclic; our slice of it is not that deep
        return None
    value = flat[index]
    if isinstance(value, dict):
        return {k: _hydrate(flat, v, _depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [_hydrate(flat, v, _depth + 1) for v in value]
    return value


def parse_ipo_payload(payload: dict[str, Any], *, vendor: str = "stockanalysis") -> pd.DataFrame:
    """Normalize one ``__data.json`` page into RECORD_COLS (pure, no network).

    A delisted issuer is printed with a leading ``=`` on its ticker (``"=WKME"``); the
    marker is stripped into the ``delisted`` column rather than left on the symbol, so the
    ticker still joins to a bars source. A page whose payload carries no table (the
    pre-2019 stub, or a page index past the end) yields zero rows, not an exception —
    pagination stops on it.
    """
    node = _table_node(payload)
    if node is None:
        return empty_records()
    rows = node.get("data")
    if not rows:
        return empty_records()

    frame = pd.DataFrame(rows)
    symbol = frame.get("s", pd.Series(dtype="object")).astype("string").fillna("")
    delisted = symbol.str.startswith("=")
    out = pd.DataFrame(
        {
            "symbol": symbol.str.lstrip("=").str.strip().astype("object"),
            "company": frame.get("n", pd.Series(index=frame.index, dtype="object")),
            "ipo_date": pd.to_datetime(frame.get("ipoDate"), utc=True, errors="coerce"),
            "offer_price": pd.to_numeric(frame.get("ipoPrice"), errors="coerce"),
            "delisted": delisted.fillna(False).astype(bool),
            "vendor": vendor,
        }
    )
    # A row with no ticker or no listing date cannot be joined to prices or placed in time;
    # it is not a usable listing event.
    out = out[(out["symbol"].astype(str) != "") & out["ipo_date"].notna()]
    return out[RECORD_COLS].reset_index(drop=True)


def _table_node(payload: dict[str, Any]) -> dict[str, Any] | None:
    """The rehydrated page node that carries ``data`` (the listing rows).

    Scans the nodes rather than indexing a fixed position: the vendor's node layout differs
    between the year page and the screener page, and a hard-coded ``nodes[2]`` would turn a
    layout change into a wrong-shaped parse instead of an empty one.
    """
    for node in payload.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        flat = node.get("data")
        if not isinstance(flat, list) or not flat:
            continue
        try:
            root = _hydrate(flat, 0)
        except (IndexError, TypeError, KeyError):
            continue
        if isinstance(root, dict) and isinstance(root.get("data"), list):
            return root
    return None


class StockAnalysisIPOSource(IPOCalendarSource):
    name = "stockanalysis"

    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def fetch_year(self, year: int) -> pd.DataFrame:
        if year < FIRST_YEAR:
            raise ValueError(
                f"stockanalysis IPO history starts at {FIRST_YEAR}; {year} is not served"
            )
        pages: list[pd.DataFrame] = []
        page = 1
        while True:
            payload = self._get(year, page)
            frame = parse_ipo_payload(payload, vendor=self.name)
            if frame.empty:
                break
            pages.append(frame)
            if len(frame) < _PAGE_SIZE:
                break
            page += 1
        if not pages:
            return empty_records()
        out = pd.concat(pages, ignore_index=True)
        return out.drop_duplicates(subset=["symbol", "ipo_date"], keep="first").reset_index(
            drop=True
        )

    def _get(self, year: int, page: int) -> dict[str, Any]:
        resp = requests.get(
            _URL.format(year=year),
            params={"page": page},
            headers={"User-Agent": _UA},
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"stockanalysis IPO calendar {resp.status_code} for {year}p{page}")
        body: dict[str, Any] = resp.json()
        return body
