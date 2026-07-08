"""Serialize DataFrames to Arrow IPC for the data-lab endpoints.

Separate from :mod:`quant.web.serialize` on purpose: that module's concern is
chart-ready JSON for report pages; this one feeds Perspective's WASM client,
which ingests Arrow IPC streams natively (no ``apache-arrow`` needed browser-side).
"""

from __future__ import annotations

import pandas as pd
import pyarrow as pa
from fastapi import Response

ARROW_MEDIA_TYPE = "application/vnd.apache.arrow.stream"


def df_to_ipc(df: pd.DataFrame) -> bytes:
    """A frame -> Arrow IPC stream bytes; a DatetimeIndex becomes a ``date`` column."""
    if isinstance(df.index, pd.DatetimeIndex):
        out = df.reset_index(names="date")
    else:
        out = df.reset_index(drop=True)
    if "date" in out.columns and pd.api.types.is_datetime64_any_dtype(out["date"]):
        out = out.assign(date=pd.to_datetime(out["date"]).dt.tz_localize(None).dt.date)
    table = pa.Table.from_pandas(out, preserve_index=False)
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    return bytes(sink.getvalue().to_pybytes())


def arrow_response(df: pd.DataFrame) -> Response:
    """Wrap a frame as an Arrow IPC HTTP response."""
    return Response(content=df_to_ipc(df), media_type=ARROW_MEDIA_TYPE)
