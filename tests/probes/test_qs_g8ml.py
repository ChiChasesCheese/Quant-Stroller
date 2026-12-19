"""The survivorship criterion carries no information on a calendar-padded archive (qs-g8ml).

This ticket is what was left behind **after qs-ge8a was withdrawn** -- that claim said "the
A-shares universe has survivorship bias", and its evidence was "sample 400 names at random, all
400 are still trading". The evidence itself was true, the conclusion false: fornax's cn_stock
archive pads **every** price file to the full calendar (uniformly 5,215 rows, pure NaN after
delisting), so "the date of the last bar" is the same for every name, **regardless of whether it
died**.

The survivorship criterion of `audit_universe` uses exactly that quantity:

    ends = {s: pd.to_datetime(df["ts"]).max() ...}
    early_enders = [s for s, e in ends.items() if (latest - e).days > 365]
    if not early_enders: -> WARN "universe likely excludes delisted/dead names"

So on a padded archive it is **constantly WARN**, while `cn_panel` is in fact free of
survivorship bias (it takes "all names that were ever in the index"). A check that is always lit
carries no information: it can neither prove bias nor prove its absence, and its long-term
presence trains readers to ignore it -- which is worse than having no check.

This probe makes that lesson executable: **the same set of names, the same delisted name**, and
changing only whether the archive is padded flips the criterion. That is precisely the proof that
it measures the padding policy, not the universe composition.

**Fixed (2026-08-02)**: the criterion changed from "the date of the last bar" to
`_last_traded_ts` -- "the last bar that **actually traded**" (falling back to close when volume
is missing; if both columns are absent the name carries no information and is excluded, rather
than being mixed into the statistics with "the last row's date"). On a padded archive it can now
also tell "died in 2019" from "still alive".

After the fix, the control below ("the same set of names, only the storage changed") **still
passes** -- but its meaning has changed: it now proves the criterion **no longer flips with the
storage format**, rather than that it does flip. The xfail marker has been removed accordingly.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.core.audit import Severity
from quant.data.quality import audit_universe

_SESSIONS = pd.date_range("2015-01-01", "2024-12-31", freq="B", tz="UTC")
_DIED = pd.Timestamp("2019-06-28", tz="UTC")


def _bars(ts: pd.DatetimeIndex, *, dead_after: pd.Timestamp | None = None) -> pd.DataFrame:
    """The bars of one name; after ``dead_after`` price and volume are all NaN (= delisted but
    still padded to the full calendar)."""
    df = pd.DataFrame(
        {
            "ts": ts,
            "open": 10.0,
            "high": 10.5,
            "low": 9.5,
            "close": 10.0,
            "volume": 1_000_000.0,
        }
    )
    if dead_after is not None:
        after = df["ts"] > dead_after
        df.loc[after, ["open", "high", "low", "close", "volume"]] = np.nan
    return df


def _universe(*, padded: bool) -> dict[str, pd.DataFrame]:
    """Five live names + one delisted in 2019.

    ``padded=True`` reproduces the shape of fornax's cn_stock archive (NaN-padded by calendar
    after delisting); ``padded=False`` is the truncated storage of the same universe. **The
    composition is identical**; only the storage differs.
    """
    frames = {f"cn.stock.LIVE{i}": _bars(_SESSIONS) for i in range(5)}
    frames["cn.stock.DEAD1"] = (
        _bars(_SESSIONS, dead_after=_DIED) if padded else _bars(_SESSIONS[_SESSIONS <= _DIED])
    )
    return frames


def _survivorship(frames: dict[str, pd.DataFrame]) -> tuple[str, dict[str, object]]:
    _reports, universe = audit_universe(frames)
    check = next(c for c in universe if c.name == "survivorship")
    return check.severity.value, dict(check.detail)


def test_a_delisted_name_is_recognised_even_in_a_padded_archive() -> None:
    """Core contract: the criterion must answer "is there a dead name in this universe", not
    "how was the archive stored"."""
    severity, _detail = _survivorship(_universe(padded=True))

    assert severity == Severity.OK.value


def test_the_very_same_universe_passes_when_stored_truncated_positive_control() -> None:
    """Positive control -- this **is** the argument of this ticket.

    The composition is identical (the same five live names + the same name delisted in 2019); only
    the storage changes from "padded" to "truncated". Before the fix the criterion would flip
    from WARN to OK because of that -- a criterion that flips with the storage format is not
    measuring what it claims to measure. After the fix both storages give **the same** answer,
    and this and the one above pin that down together.
    """
    severity, detail = _survivorship(_universe(padded=False))

    assert severity == Severity.OK.value
    assert detail["early_enders"] == ["cn.stock.DEAD1"]


def test_a_genuinely_survivorship_biased_universe_still_warns_positive_control() -> None:
    """Second positive control: the detector itself is not broken -- when everyone is really
    alive it **does** fire.

    Without this, the red above might just be because this check always returns WARN (in which
    case it could not even "flip"), and the probe would be measuring something else -- the lesson
    of qs-ge8a.
    """
    severity, _detail = _survivorship({f"cn.stock.LIVE{i}": _bars(_SESSIONS) for i in range(6)})

    assert severity == Severity.WARN.value


def test_the_dead_name_is_really_dead_in_the_padded_archive_positive_control() -> None:
    """Third positive control: the delisted name in the padded version **really** is dead -- no
    bar with volume after its death.

    This pins the feasibility of the fix: the information is still in the archive (in volume), the
    criterion just was not looking at it.
    """
    padded = _universe(padded=True)["cn.stock.DEAD1"]
    after_death = padded[padded["ts"] > _DIED]

    assert len(after_death) > 0  # the rows are still there (padded)
    assert after_death["volume"].notna().sum() == 0  # but none of them is alive
    assert padded["ts"].max() == _SESSIONS.max()  # ..."the last bar's date" cannot see it
