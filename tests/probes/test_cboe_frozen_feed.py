"""``PCR_TOTAL`` / ``CBOE_OPT_VOL`` served by ``CBOEVolumeSource`` read a **CSV frozen on
2019-10-04**, and it answers any window silently -- seven years of blank that no layer flags.
(Found incidentally in PR #633; no ticket filed.)

**No ticket number.** This recon round ran in a read-only container and could not write to bd,
so the file is named after the defect rather than a ticket id; once a ticket is filed, rename it
to `test_<ticket>.py` per `probe_path`. The content needs no change.

## Measured (2026-08-30, `research/data_recon/probe_sources.py`)

`https://cdn.cboe.com/resources/options/volume_and_call_put_ratios/totalpc.csv` answers **HTTP
200**, 3253 rows, well-formed -- only the last row is **2019-10-04**, 2522 days ago. **Status
code and usability are two different things here**: a probe that only looks at the status would
record it as ALIVE, which is exactly why it went unnoticed for seven years.

CBOE's own **daily** endpoint (`.../market_statistics/daily/<YYYY-MM-DD>_daily_options`) is alive
(same measurement, 200, contains `TOTAL PUT/CALL RATIO`), and `parse_cboe_daily_options` is
already written in the repo -- **no source calls it**. So this is not "the data is gone"; it is
"the reader points at a dead mirror".

## Two claims

1. **A frozen feed must be called out at read time**, instead of handing a series that stopped
   in 2019 over as a current observation. When the window lies entirely **inside** the frozen
   span the data is fine (history is history), so the assertion targets only the case "the
   request goes past the last observation" -- the only case that is silently truncated.
2. **The same CSV is also the numerator of `US_DERIV_SPOT_VOL_RATIO`**
   (`USStructureRatioSource._default_cboe`). The numerator is frozen in 2019 while the
   denominator (SPY volume) runs to today, so the ratio **structurally cannot** have
   observations after 2019; if the numerator were ever swapped to another source while the
   denominator stays, it would quietly compute a series of wrong ratios. Both readers share one
   gate.

Zero network: the CSV text is a constant in this file and `_get_text` is monkeypatched away. The
assertions are about the **reader's behaviour**, not about what CBOE publishes today."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from quant.data.macro.base import StaleFeedError
from quant.data.macro.sources import cboe_volume_src, structure_ratio_src
from quant.data.macro.sources.cboe_volume_src import CBOEVolumeSource
from quant.data.macro.sources.structure_ratio_src import USStructureRatioSource

_HEADER = (
    "Volume and Put/Call Ratio data is compiled for the convenience of site visitors.,,,,\n"
    ", PRODUCT: TOTAL,,EXCHANGE: Cboe,\n"
    "DATE,CALLS,PUTS,TOTAL,P/C Ratio\n"
)

#: Shape of the real archive: starts 2006, ends 2019-10-04. Rows minimised, dates are real.
FROZEN_CSV = _HEADER + (
    "11/1/2006,1401036,1271445,2672481,0.91\n"
    "09/30/2019, 1554467, 1812353, 3366820, 1.17\n"
    "10/01/2019, 2031626, 2215232, 4246858, 1.09\n"
    "10/04/2019, 2175006, 2289715, 4464721, 1.05\n"
)


def _fresh_csv() -> str:
    """Same shape, but the last row is yesterday -- the other half of the positive control."""
    y = datetime.now(tz=UTC) - timedelta(days=1)
    return _HEADER + (
        f"11/1/2006,1401036,1271445,2672481,0.91\n{y:%m/%d/%Y},2175006,2289715,4464721,1.05\n"
    )


def _wire(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr(cboe_volume_src, "_get_text", lambda url, timeout=20.0: text)


def test_frozen_totalpc_is_refused_for_a_window_past_its_last_observation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Claim 1: request goes past the freeze point => the reader must raise, not hand over a series
    stuck in 2019.
    """
    _wire(monkeypatch, FROZEN_CSV)
    with pytest.raises(StaleFeedError) as excinfo:
        CBOEVolumeSource().fetch(
            ["PCR_TOTAL", "CBOE_OPT_VOL"],
            datetime(2019, 1, 1, tzinfo=UTC),
            datetime.now(tz=UTC),
        )
    # The error must say which day it froze on, or the reader has to download that CSV themselves.
    assert "2019-10-04" in str(excinfo.value)


def test_structure_ratio_shares_the_same_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Claim 2: the numerator of ``US_DERIV_SPOT_VOL_RATIO`` reads the same CSV and must hit the
    same gate.

    The SPY leg is injected as a series alive to today -- exactly the real shape of "numerator
    frozen, denominator not".
    """
    _wire(monkeypatch, FROZEN_CSV)
    monkeypatch.setattr(
        structure_ratio_src.cboe_volume_src,  # the same module object, spelled out explicitly
        "_get_text",
        lambda url, timeout=20.0: FROZEN_CSV,
    )
    idx = pd.date_range("2019-01-31", periods=90, freq="D", tz="UTC")
    src = USStructureRatioSource(
        cme_es_vol=lambda: pd.Series(dtype=float),
        spy_volume=lambda: pd.Series(1.0e9, index=idx),
    )
    with pytest.raises(StaleFeedError):
        src.fetch(
            ["US_DERIV_SPOT_VOL_RATIO"],
            datetime(2019, 1, 1, tzinfo=UTC),
            datetime.now(tz=UTC),
        )


def test_a_window_inside_the_frozen_span_still_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The gate targets only requests that **would be truncated**. A historical window entirely
    inside the frozen span is good data and must be answered as usual -- otherwise the gate would
    also seal off a perfectly good 2006-2019 archive.
    """
    _wire(monkeypatch, FROZEN_CSV)
    out = CBOEVolumeSource().fetch(
        ["PCR_TOTAL"],
        datetime(2019, 9, 1, tzinfo=UTC),
        datetime(2019, 10, 2, tzinfo=UTC),
    )
    assert not out.empty
    assert set(out["series_id"]) == {"PCR_TOTAL"}


def test_gate_does_not_fire_on_a_fresh_feed_positive_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Positive control: give it a same-shape CSV that was updated **yesterday**; the gate must stay
    quiet.

    Without this, an implementation that "always raises StaleFeedError" would also keep the three
    above green -- such a gate tests "does it raise", not "is it frozen".
    """
    _wire(monkeypatch, _fresh_csv())
    out = CBOEVolumeSource().fetch(
        ["PCR_TOTAL"],
        datetime(2019, 1, 1, tzinfo=UTC),
        datetime.now(tz=UTC),
    )
    assert not out.empty
