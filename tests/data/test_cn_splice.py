"""cn_splice — chain the frozen jqdata skeleton (<=freeze) with the AkShare increment (>freeze).

The correctness that matters is the *seam*: jqdata's total-return series (anchored on its first raw
close) and akshare's hfq series (a different back-adjustment base) live on unrelated levels, so a
naive concat fabricates a huge return on the boundary day — the same class of bug as mixing an
unadjusted open with an adjusted close. The fix is a scalar rebase at the latest common date, which
preserves akshare's own internal returns while matching jqdata's level at the seam. These synthetic
tests pin "boundary daily return is akshare's true return, no jump".
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.cn_splice import SpliceError, splice_close, splice_guidance


def _series(dates: list[str], vals: list[float]) -> pd.Series:
    return pd.Series(vals, index=pd.to_datetime(dates, utc=True))


def test_splice_appends_increment_after_freeze() -> None:
    jq = _series(["2026-06-24", "2026-06-25", "2026-06-26"], [100.0, 101.0, 102.0])
    # akshare overlaps the freeze date and extends past it, on a DIFFERENT level (x10)
    ak = _series(
        ["2026-06-25", "2026-06-26", "2026-06-29", "2026-06-30"],
        [1010.0, 1020.0, 1030.0, 1040.0],
    )
    out = splice_close(jq, ak)
    # history is jqdata verbatim through the freeze date
    assert out.loc[: pd.Timestamp("2026-06-26", tz="UTC")].tolist() == [100.0, 101.0, 102.0]
    # tail dates appended
    assert list(out.index[-2:]) == list(pd.to_datetime(["2026-06-29", "2026-06-30"], utc=True))


def test_splice_seam_has_no_jump() -> None:
    """The boundary return equals akshare's own return there — no fabricated dividend/crash."""
    jq = _series(["2026-06-25", "2026-06-26"], [100.0, 102.0])
    ak = _series(["2026-06-26", "2026-06-29", "2026-06-30"], [1020.0, 1071.0, 1081.71])
    out = splice_close(jq, ak).sort_index()
    rets = out.pct_change().dropna()
    boundary = rets.loc[pd.Timestamp("2026-06-29", tz="UTC")]
    ak_true = ak.pct_change().dropna().loc[pd.Timestamp("2026-06-29", tz="UTC")]
    assert boundary == pytest.approx(ak_true)  # 1071/1020 - 1 = +5%, NOT 1071/102 - 1
    assert boundary == pytest.approx(0.05)


def test_splice_preserves_full_increment_return_path() -> None:
    """Every akshare increment return survives the rebase (scalar multiply is return-invariant)."""
    jq = _series(["2026-06-26"], [102.0])
    ak = _series(
        ["2026-06-26", "2026-06-29", "2026-06-30", "2026-07-01"],
        [51.0, 51.0 * 1.02, 51.0 * 1.02 * 0.99, 51.0 * 1.02 * 0.99 * 1.03],
    )
    out = splice_close(jq, ak).sort_index()
    spliced_ret = out.pct_change().dropna().to_numpy()
    ak_ret = ak.pct_change().dropna().to_numpy()
    assert np.allclose(spliced_ret, ak_ret)


def test_splice_rebases_level_to_jqdata_at_seam() -> None:
    jq = _series(["2026-06-26"], [102.0])
    ak = _series(["2026-06-26", "2026-06-29"], [51.0, 52.02])  # half the level
    out = splice_close(jq, ak).sort_index()
    # the appended point is rebased onto jqdata's level: 52.02 * (102/51) = 104.04
    assert out.loc[pd.Timestamp("2026-06-29", tz="UTC")] == pytest.approx(104.04)


def test_splice_raises_without_overlap() -> None:
    jq = _series(["2026-06-26"], [102.0])
    ak = _series(
        ["2026-06-29", "2026-06-30"], [200.0, 202.0]
    )  # starts after freeze, no common date
    with pytest.raises(SpliceError):
        splice_close(jq, ak)


def test_splice_empty_increment_returns_history() -> None:
    jq = _series(["2026-06-25", "2026-06-26"], [100.0, 102.0])
    out = splice_close(jq, pd.Series(dtype=float))
    pd.testing.assert_series_equal(out, jq)


def test_splice_empty_history_returns_increment() -> None:
    ak = _series(["2026-06-29"], [50.0])
    out = splice_close(pd.Series(dtype=float), ak)
    pd.testing.assert_series_equal(out, ak)


# --- guidance splice ----------------------------------------------------------------------


def _ff(code: str, end: str, pub: str, ratio: float) -> dict[str, object]:
    return {
        "code": code,
        "end_date": pd.Timestamp(end),
        "pub_date": pd.Timestamp(pub),
        "profit_ratio_min": ratio,
        "profit_ratio_max": ratio,
    }


def test_splice_guidance_appends_new_pubdates() -> None:
    jq = pd.DataFrame([_ff("600000.XSHG", "2026-03-31", "2026-04-20", 10.0)])
    ak = pd.DataFrame([_ff("000001.XSHE", "2026-06-30", "2026-07-08", 20.0)])
    out = splice_guidance(jq, ak, freeze=pd.Timestamp("2026-06-26"))
    assert len(out) == 2
    assert set(out["code"]) == {"600000.XSHG", "000001.XSHE"}


def test_splice_guidance_coerces_object_dates_to_datetime() -> None:
    """jqdata stores pub_date as object strings on disk — the output must be datetime (the .dt bug)."""
    jq = pd.DataFrame(
        {
            "code": ["600000.XSHG"],
            "end_date": ["2026-03-31"],  # object strings, as jqdata parquet carries them
            "pub_date": ["2026-04-20"],
            "profit_ratio_min": [10.0],
            "profit_ratio_max": [10.0],
        }
    )
    ak = pd.DataFrame([_ff("000001.XSHE", "2026-06-30", "2026-07-08", 20.0)])
    out = splice_guidance(jq, ak, freeze=pd.Timestamp("2026-06-26"))
    assert out["pub_date"].dtype.kind == "M"  # datetimelike -> .dt works downstream
    assert out["end_date"].dtype.kind == "M"


def test_splice_guidance_drops_increment_rows_at_or_before_freeze() -> None:
    """akshare re-reports old periods too; only pub_date strictly after the freeze is new."""
    jq = pd.DataFrame([_ff("600000.XSHG", "2026-03-31", "2026-04-20", 10.0)])
    ak = pd.DataFrame(
        [
            _ff("600000.XSHG", "2026-03-31", "2026-04-20", 10.0),  # already in jqdata, <= freeze
            _ff("000001.XSHE", "2026-06-30", "2026-07-08", 20.0),  # genuinely new
        ]
    )
    out = splice_guidance(jq, ak, freeze=pd.Timestamp("2026-06-26"))
    assert len(out) == 2  # the pre-freeze duplicate is not re-appended
    assert (out["pub_date"] > pd.Timestamp("2026-06-26")).sum() == 1
