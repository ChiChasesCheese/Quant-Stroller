"""Six DataSource contract inconsistencies, in executable form (qs-e1nu.21, ADR-0012).

The six claims come from the shared contract test of qs-e1nu.4
(``tests/data/test_datasource_contract.py``). That ticket was **tests-only**: it pinned each
inconsistency "as found" and asserted it in both directions, so any fix has to go back to that
file and flip the pin. This file is the **probe** face of the same findings: for each claim, one
"the defect no longer exists" assertion plus one positive control.

Why both files exist rather than keeping only the contract test: the contract test is
**fleet-level** (one test over 14 adapters, a registry guards against omissions) and its failure
message says "who is non-compliant"; a probe is **defect-level**, its failure message says
"does this claim still hold", and it **follows the ticket id** rather than drifting with
refactors of the contract test. ADR-0012 wants the latter.

The six (numbering follows the ticket):

1. **[P1] ``spliced_cn`` crashes on a duplicate ts.** ``cn_splice.splice_bars`` takes the anchor
   with ``float(j.loc[anchor, "close"])``; when the anchor day is duplicated, ``.loc`` returns a
   Series and ``float()`` raises ``TypeError``. Neither component (``cn_stock``/``akshare_cn``)
   dedups, so it is reachable, and the ``try/except`` in ``SplicedCnSource.fetch_bars`` only
   wraps the AkShare fetch while ``splice_bars`` sits outside it -- so the error goes straight
   through to the caller instead of degrading to jqdata-only like the seam's other failure modes.
2. ``npz_matrix`` never sorts (it returns rows in ``timestamps.npy`` file order), violating
   base.py's sorted ascending.
3. A foreign symbol silently returns empty (``cn_stock``/``akshare_cn``/``spliced_cn``/
   ``npz_matrix``) -- indistinguishable from "this name really has no data", which turns a
   routing error into a hole.
4. The empty frame is object dtype (14/14 consistent): ``df["ts"].dt`` raises
   ``AttributeError``, and ``pd.concat([empty, populated])`` triggers pandas 2's FutureWarning
   (buried in every per-symbol fan-in concat).
5. Dedup is not part of the contract (6/14 do not dedup). ``yahoo_chart`` is the only one that
   **creates** duplicates: ``_parse`` does not dedup, and then ``fetch_bars``'s
   ``.dt.normalize()`` squashes two v8 bars of the same day onto one date key.
6. volume passes the vendor dtype through (9/14 return int64). int64 cannot hold NaN, so "this
   bar has no volume" has **no representable value** in most adapters.

Also: ``NpzMatrixSource.supported_markets`` is set only as an instance attribute, so class-level
introspection cannot see it.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.base import DataSource

COLS = ["ts", "open", "high", "low", "close", "volume"]
_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 1, 31, tzinfo=UTC)
_VOL = 1000  # int throughout: "comes out float64" proves the adapter **converted**, not fed float


# ---------------------------------------------------------------------------
# 1 · [P1] spliced_cn crashes on a duplicate ts
# ---------------------------------------------------------------------------


def test_splice_bars_survives_a_duplicated_anchor_date() -> None:
    """qs-e1nu.21(1): a duplicated anchor day must not make ``splice_bars`` raise ``TypeError``.

    The anchor is "the latest day both sides share", which is also the day most likely to be
    duplicated (a repeated row in the jqdata parquet, a day AkShare re-sent). Either side
    duplicated is enough."""
    dup = ["2024-01-02", "2024-01-03", "2024-01-03"]
    clean = ["2024-01-02", "2024-01-03"]
    tail = ["2024-01-02", "2024-01-03", "2024-01-04"]

    from quant.data.cn_splice import splice_bars

    for case, jq, ak in (
        ("both sides duplicated", _bars_frame(dup), _bars_frame([*dup, "2024-01-04"])),
        ("increment side only", _bars_frame(clean), _bars_frame([*dup, "2024-01-04"])),
        ("history side only", _bars_frame(dup), _bars_frame(tail)),
    ):
        out = splice_bars(jq, ak)
        assert not out["ts"].duplicated().any(), f"{case}: spliced frame still carries duplicate ts"
        assert out["ts"].is_monotonic_increasing, f"{case}: spliced frame is out of order"


def test_spliced_cn_source_survives_duplicate_ts_end_to_end(tmp_path: Path) -> None:
    """The same claim, through the real ``SplicedCnSource`` (real jqdata parquet + real AkShare
    normalization).

    Testing ``splice_bars`` directly is not enough: the severity of the claim comes from
    **reachability** -- neither component dedups, and the ``splice_bars`` call site is outside
    the ``try/except``. This assertion walks exactly that path."""
    from quant.data.sources.akshare_cn_src import AksharedCNSource
    from quant.data.sources.cn_stock_src import CNStockSource
    from quant.data.sources.spliced_cn_src import SplicedCnSource

    dates = ["2024-01-02", "2024-01-03", "2024-01-03"]  # duplicated on the jqdata side
    _write_jqdata_parquet(tmp_path / "cn", "000001", dates)
    src = SplicedCnSource(
        jq=CNStockSource(root=tmp_path / "cn"),
        # AkShare increment: shared dates (the rebase anchor) + one day past the freeze (so the
        # tail is non-empty)
        ak=AksharedCNSource(hist_fn=_akshare_hist_fn([*dates, "2024-01-04"], close=15.0)),
    )
    out = src.fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)

    assert list(out.columns) == COLS
    assert not out["ts"].duplicated().any()
    # The increment really was spliced on -- otherwise this assertion would also be green under
    # "silently degrade to jqdata-only", and degrading is the half of the fix this ticket
    # **rejects**.
    assert out["ts"].max() == pd.Timestamp("2024-01-04", tz="UTC")


def test_splice_close_survives_a_duplicated_anchor_date() -> None:
    """The **close-series** face of the same defect (#653 F4).

    `splice_close` and `splice_bars` are two copies of the same anchor idiom
    (``float(jq.loc[anchor])``). The first round fixed both, but only the bars one was pinned --
    the mutation the re-review ran (rolling `splice_close` back to ``.dropna().sort_index()``)
    left 1223 tests **all green**. A fix no test is watching is no fix: the next refactor will
    delete it in passing and nothing will make a sound."""
    from quant.data.cn_splice import splice_close

    def series(dates: list[str], vals: list[float]) -> pd.Series:
        return pd.Series(vals, index=pd.to_datetime(dates, utc=True))

    dup_anchor = ["2026-06-25", "2026-06-26", "2026-06-26"]
    jq = series(dup_anchor, [100.0, 102.0, 102.0])
    ak = series(["2026-06-26", "2026-06-29"], [510.0, 515.1])  # a different adjustment base, x5

    out = splice_close(jq, ak)
    assert not out.index.duplicated().any(), f"spliced series still carries a duplicate: {out}"
    assert out.index.is_monotonic_increasing
    # The increment really was spliced on, with the correct rebase ratio (102/510), not a ratio
    # scrambled by the duplicated row
    assert out.loc[pd.Timestamp("2026-06-29", tz="UTC")] == pytest.approx(103.02)
    # ...symmetric: a duplicate on the increment side must not raise either
    out2 = splice_close(
        series(["2026-06-25", "2026-06-26"], [100.0, 102.0]),
        series(["2026-06-26", "2026-06-26", "2026-06-29"], [510.0, 510.0, 515.1]),
    )
    assert out2.loc[pd.Timestamp("2026-06-29", tz="UTC")] == pytest.approx(103.02)


def test_float_on_a_duplicated_loc_really_raises_positive_control() -> None:
    """Positive control: the claimed mechanism itself. ``float()`` on the Series that
    ``.loc[duplicated label]`` returns really does raise ``TypeError`` -- if pandas ever allows
    it, the two probes above stop measuring this thing."""
    frame = pd.DataFrame(
        {"close": [1.0, 2.0]}, index=pd.to_datetime(["2024-01-03", "2024-01-03"], utc=True)
    )
    with pytest.raises(TypeError, match="convert the series"):
        float(frame.loc[pd.Timestamp("2024-01-03", tz="UTC"), "close"])


# ---------------------------------------------------------------------------
# 2 · npz_matrix does not sort
# ---------------------------------------------------------------------------


def test_npz_matrix_sorts_a_non_monotonic_date_axis(tmp_path: Path) -> None:
    """qs-e1nu.21(2): with an out-of-order ``timestamps.npy``, ``fetch_bars`` must still return
    ascending."""
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    _write_npz_market(tmp_path, ["2024-01-04", "2024-01-02", "2024-01-03"])
    bars = NpzMatrixSource(tmp_path).fetch_bars(Symbol.parse("us.stock.AAA"), _START, _END)
    assert bars["ts"].is_monotonic_increasing, f"npz_matrix returned {bars['ts'].tolist()}"
    assert bars.index.tolist() == list(range(len(bars))), "must reset_index after sorting"


def test_the_axis_fixture_is_really_unsorted_positive_control(tmp_path: Path) -> None:
    """Positive control: if the date axis the fixture writes were already ascending, the probe
    above **could never answer wrong** -- exactly the trap qs-ge8a fell into when it was withdrawn
    (measuring liveness on a calendar-filled archive)."""
    _write_npz_market(tmp_path, ["2024-01-04", "2024-01-02", "2024-01-03"])
    axis = pd.to_datetime(pd.Index(np.load(tmp_path / "timestamps.npy", allow_pickle=True)))
    assert not axis.is_monotonic_increasing


# ---------------------------------------------------------------------------
# 3 · a foreign symbol silently returns empty
# ---------------------------------------------------------------------------

#: Four adapters that "neither check supports() nor map symbols" -- all are built against an
#: explicit local store (a jqdata parquet directory / a pairs.txt matrix), so an unknown code is
#: just a missing file, and a foreign market is indistinguishable from it.
_LOCAL_STORE_ADAPTERS: dict[str, tuple[Callable[[Path], DataSource], str]] = {
    "cn_stock": (lambda t: _cn_stock_src(t), "us.stock.AAPL"),
    "akshare_cn": (lambda t: _akshare_src(), "us.stock.AAPL"),
    "spliced_cn": (lambda t: _spliced_src(t), "us.stock.AAPL"),
    "npz_matrix": (lambda t: _npz_src(t), "cn.stock.000001"),
}


@pytest.mark.parametrize("adapter_id", sorted(_LOCAL_STORE_ADAPTERS))
def test_a_foreign_market_symbol_is_refused(adapter_id: str, tmp_path: Path) -> None:
    """qs-e1nu.21(3): a foreign symbol is a **routing bug at the call site** and must raise, not
    silently return empty.

    The cost of returning empty: it is indistinguishable from "legal but no data", so the caller
    records a hole as fact -- in a cross-sectional panel that is a constituent vanishing from a
    column, with nothing reporting an error."""
    make, foreign = _LOCAL_STORE_ADAPTERS[adapter_id]
    src = make(tmp_path)
    with pytest.raises(ValueError):
        src.fetch_bars(Symbol.parse(foreign), _START, _END)


@pytest.mark.parametrize("adapter_id", sorted(_LOCAL_STORE_ADAPTERS))
def test_the_adapters_own_market_still_works_positive_control(
    adapter_id: str, tmp_path: Path
) -> None:
    """Positive control: the guard must not be so wide that it blocks the adapter's own market.
    For a code with no data in a market the adapter **declares**, it must still return an empty
    frame (not raise) -- that is base.py's existing contract."""
    make, _ = _LOCAL_STORE_ADAPTERS[adapter_id]
    src = make(tmp_path)
    own = Symbol.parse(f"{src.supported_markets[0]}.ZZZZZZ")
    out = src.fetch_bars(own, _START, _END)
    assert out.empty
    assert list(out.columns) == COLS


# ---------------------------------------------------------------------------
# 4 · dtype of the empty frame
# ---------------------------------------------------------------------------


def test_empty_bars_helper_is_typed() -> None:
    """qs-e1nu.21(4): the shared empty bars frame carries dtypes -- fixed at a single seam, so the
    adapters' own ``pd.DataFrame(columns=...)`` idiom converges on this one place."""
    from quant.data.base import empty_bars

    df = empty_bars()
    assert list(df.columns) == COLS
    assert df.empty
    assert isinstance(df["ts"].dtype, pd.DatetimeTZDtype)
    assert str(df["ts"].dt.tz) == "UTC"  # with object dtype this very line raises AttributeError
    for col in COLS[1:]:
        assert df[col].dtype == np.float64, f"{col} is {df[col].dtype}"


def test_a_dataless_symbol_returns_a_typed_empty_frame(tmp_path: Path) -> None:
    """The same claim, through the adapters: the ``ts`` of an empty result must have the same dtype
    as a non-empty one.

    Two representatives: a local-store type (``cn_stock``, missing file) and a remote type
    (``ccxt``, vendor returns an empty batch) -- covering both ways of arriving at "no data".
    (The remote representative used to be ``yfinance``; that adapter was deleted as a
    zero-consumer in qs-6yyk.1 and replaced by ``ccxt``, also a remote paginated type -- the claim
    is unchanged.)"""
    from quant.data.sources.cn_stock_src import CNStockSource

    (tmp_path / "cn" / "daily" / "price").mkdir(parents=True, exist_ok=True)
    cn = CNStockSource(root=tmp_path / "cn").fetch_bars(
        Symbol.parse("cn.stock.000001"), _START, _END
    )
    remote = _f_ccxt([], tmp_path)

    for adapter_id, df in (("cn_stock", cn), ("ccxt", remote)):
        assert df.empty, adapter_id
        assert isinstance(df["ts"].dtype, pd.DatetimeTZDtype), f"{adapter_id}: {df['ts'].dtype}"
        assert str(df["ts"].dt.tz) == "UTC", adapter_id


def test_concatenating_an_empty_frame_is_warning_free_and_keeps_tz() -> None:
    """The empty frame being object dtype has a **downstream cost**, and that is the fuse of this
    claim: every per-symbol fan-in ``concat`` is waiting for pandas to turn the FutureWarning
    about "empty entries taking part in dtype resolution" into a behaviour change -- from that
    day ``ts`` goes back to object dtype, and nothing will report an error."""
    from quant.data.base import empty_bars

    populated = _bars_frame(["2024-01-02", "2024-01-03"])
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        out = pd.concat([empty_bars(), populated], ignore_index=True)
    assert isinstance(out["ts"].dtype, pd.DatetimeTZDtype)
    assert len(out) == 2


def test_an_object_dtype_empty_frame_really_poisons_the_concat_positive_control() -> None:
    """Positive control: the claimed cost is real. When the old idiom
    (``pd.DataFrame(columns=...)``) takes part in the same concat, pandas 2 really does warn --
    without this, the probe above might just be measuring "concat does not warn"."""
    legacy_empty = pd.DataFrame(columns=COLS)
    populated = _bars_frame(["2024-01-02"])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", FutureWarning)
        pd.concat([legacy_empty, populated], ignore_index=True)
    assert any(issubclass(w.category, FutureWarning) for w in caught), (
        "pandas no longer warns about empty entries taking part in dtype resolution -- the fuse "
        "of this claim has changed; reread the pandas changelog before deciding whether the "
        "probe still measures this"
    )


# ---------------------------------------------------------------------------
# 5 · dedup
# ---------------------------------------------------------------------------


def test_yahoo_chart_dedups_after_daily_normalization() -> None:
    """qs-e1nu.21(5): ``yahoo_chart`` is the only adapter that **creates** duplicates, and the
    place to fix it is the payload.

    The two v8 bars carry different times (14:30 / 20:00), so adding ``drop_duplicates`` in
    ``_parse`` **removes no row** -- the duplicate only **arises** downstream, when
    ``.dt.normalize()`` in ``fetch_bars`` squashes them onto one date key. So dedup has to come
    after normalize. This assertion measures that position directly."""
    from quant.data.sources.yahoo_chart_src import YahooChartSource

    payload = _yahoo_payload([_secs("2024-01-02 14:30"), _secs("2024-01-02 20:00")])
    with patch(
        "quant.data.sources.yahoo_chart_src.requests.get", return_value=_json_response(payload)
    ):
        daily = YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)

    assert len(daily) == 1, f"yahoo_chart kept {len(daily)} rows for one trading date"
    assert not daily["ts"].duplicated().any()


def test_parse_level_dedup_would_not_have_caught_it_positive_control() -> None:
    """Positive control, and also a **signpost**: the same payload has **no** duplicate at the
    ``_parse`` exit (the two times differ), so the most natural-looking fix -- "add a
    drop_duplicates next to sort_values" -- removes 0 rows. The point of this control is to expose
    that wrong fix on the spot, rather than leave the probe above red with no explanation."""
    from quant.data.sources.yahoo_chart_src import YahooChartSource

    parsed = YahooChartSource._parse(
        _yahoo_payload([_secs("2024-01-02 14:30"), _secs("2024-01-02 20:00")])
    )
    assert len(parsed) == 2
    assert not parsed["ts"].duplicated().any(), "no duplicate yet -- dedup at _parse is a no-op"


@pytest.mark.parametrize(
    "adapter_id", ["cn_stock", "akshare_cn", "npz_matrix", "ib", "yahoo_chart"]
)
def test_duplicate_vendor_timestamps_are_deduplicated(adapter_id: str, tmp_path: Path) -> None:
    """The other adapters that pass duplicates through. Dedup is not defensive: every consumer
    that does ``reindex``/join on ``ts`` assumes it, and the ``spliced_cn`` crash is exactly what
    "neither component dedups" cashes out to."""
    df = _FIXTURES[adapter_id](["2024-01-03", "2024-01-02", "2024-01-03"], tmp_path)
    assert not df["ts"].duplicated().any(), f"{adapter_id} emitted {df['ts'].tolist()}"
    assert len(df) == 2


def test_a_duplicated_archive_row_does_not_move_any_adjusted_close(tmp_path: Path) -> None:
    """The **value** criterion of qs-e1nu.21(5), not the shape criterion -- the seventh problem
    the re-review (#653) caught sat exactly on this seam.

    Under fornax's real schema `CNStockSource._adjust` takes the ``pre_close`` branch:
    ``close/pre_close - 1`` is **cumulatively multiplied** backwards into a total-return index.
    A duplicated row therefore puts that day's return into the cumprod chain **twice** -- for an
    archive 10 -> 11 (+10%) -> 12.1 (+10%), writing the middle day twice makes the output
    10.00 / 12.10 / 13.31: that day becomes +21% and **the whole tail** is lifted with it.

    The nastiest thing about this breakage is that it is **perfect in shape**: sorted, no
    duplicate ts, columns and dtypes all correct. No test that asserts only shape can catch it,
    and `splice_bars` would take this inflated anchor and rebase the entire AkShare tail on it.
    So dedup must happen **before** `_adjust`; this assertion pins "deduped price == clean
    archive's price", and goes red if the position is wrong.

    The fixture deliberately uses fornax's real schema (``pre_close`` populated, ``factor``
    constantly 1.0): that is exactly why the first round missed it -- the original fixture wrote
    only ``factor``, and the ``factor`` branch multiplies row by row and is immune to duplicates,
    so the probe never walked the branch production data actually takes."""
    from quant.data.sources.cn_stock_src import CNStockSource

    dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
    closes = [10.0, 11.0, 12.1]  # +10% each day

    _write_fornax_jqdata_parquet(tmp_path / "clean", "000001", dates, closes)
    _write_fornax_jqdata_parquet(tmp_path / "dup", "000001", dates, closes, duplicate="2024-01-03")

    sym = Symbol.parse("cn.stock.000001")
    clean = CNStockSource(root=tmp_path / "clean").fetch_bars(sym, _START, _END)
    dup = CNStockSource(root=tmp_path / "dup").fetch_bars(sym, _START, _END)

    pd.testing.assert_frame_equal(dup, clean)
    # ...and spelled out, so a failure names the corruption rather than dumping a frame diff:
    assert dup["close"].tolist() == pytest.approx([10.0, 11.0, 12.1]), (
        "the duplicated archive row went into the cumprod -- dedup happens after _adjust"
    )
    assert dup["close"].pct_change().dropna().tolist() == pytest.approx([0.1, 0.1])


def test_the_duplicate_really_double_compounds_when_it_reaches_adjust_positive_control(
    tmp_path: Path,
) -> None:
    """Positive control: the assertion above measures something real. Feed the archive with the
    duplicated row straight into ``_adjust`` (i.e. bypass the fixed dedup position) and the middle
    day really does become 12.1 instead of 11.0 -- so if dedup comes one step late, the
    corruption happens.

    This also pins that the fixture takes the ``pre_close`` branch: if the fixture ever falls
    back to writing only ``factor``, this gets 11.0 and the control fails on the spot, saying
    why."""
    from quant.data.sources.cn_stock_src import _adjust

    _write_fornax_jqdata_parquet(
        tmp_path / "dup",
        "000001",
        ["2024-01-02", "2024-01-03", "2024-01-04"],
        [10.0, 11.0, 12.1],
        duplicate="2024-01-03",
    )
    raw = pd.read_parquet(tmp_path / "dup" / "daily" / "price" / "000001.parquet")
    assert "pre_close" in raw.columns, "the fixture must take the pre_close branch (production's)"
    adj, _scale = _adjust(raw.sort_values("date", kind="stable").reset_index(drop=True))
    assert adj.tolist() == pytest.approx([10.0, 11.0, 12.1, 13.31]), (
        "the duplicated row did not double-compound -- this control has lost its power; "
        "reread _adjust"
    )


def test_the_dedup_fixtures_really_feed_a_duplicate_positive_control(tmp_path: Path) -> None:
    """Positive control: the payload fed in really carries a duplicate. If some fixture ate the
    duplicate **before it reached the adapter** (e.g. the parquet write dedups, hist_fn dedups
    itself), the probe above would turn green on an adapter that did nothing."""
    dates = ["2024-01-03", "2024-01-02", "2024-01-03"]
    _write_jqdata_parquet(tmp_path / "cn", "000001", dates)
    on_disk = pd.read_parquet(tmp_path / "cn" / "daily" / "price" / "000001.parquet")
    assert on_disk["date"].duplicated().sum() == 1
    assert _akshare_hist_fn(dates)("000001", "daily", "", "", "hfq")["日期"].duplicated().sum() == 1


def test_raw_bars_and_raw_adjustment_scale_pick_the_same_duplicate_row(tmp_path: Path) -> None:
    """#653 F2: ``raw_bars`` and ``raw_adjustment_scale`` must pick the same row among duplicate
    rows whose **contents differ**.

    The reason these two functions exist (qs-spuj section 2.2) is "the adjustment multiplier is
    computed in exactly one place, never re-derived" -- the ``raw_adjustment_scale`` docstring
    says so verbatim. But ``raw_bars`` uses pandas' default ``keep="first"`` while
    ``raw_adjustment_scale`` uses ``keep="last"``: same helper, different rows, so that guarantee
    has long been false **on duplicates that differ**.

    And duplicate rows in the raw stage really can differ: it is a local archive, and re-ingest
    brings EODHD revisions to ``adjusted_close``. In the first round I listed raw in base.py as a
    named exception to "re-sent closed candles have identical content, so which copy is kept is
    unobservable" -- **that sentence is wrong for raw**, and this assertion is the counter-
    evidence."""
    from quant.data.raw import raw_adjustment_scale, raw_bars

    d = tmp_path / "raw" / "eodhd" / "eod" / "US"
    d.mkdir(parents=True, exist_ok=True)
    # 2024-01-03 appears twice with different adjusted_close -- the later row is a vendor revision
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03", "2024-01-03"],
            "open": [10.0, 10.0, 10.0],
            "high": [10.0, 10.0, 10.0],
            "low": [10.0, 10.0, 10.0],
            "close": [10.0, 10.0, 10.0],
            "adjusted_close": [10.0, 5.0, 8.0],  # 5.0 = stale, 8.0 = revised
            "volume": [_VOL] * 3,
        }
    ).to_parquet(d / "AAPL.parquet", index=False)

    bars = raw_bars("US", "AAPL", root=str(tmp_path))
    scale = raw_adjustment_scale("US", "AAPL", root=str(tmp_path))
    at = pd.Timestamp("2024-01-03", tz="UTC")

    assert bars.loc[bars["ts"] == at, "close"].tolist() == [8.0], "raw_bars kept the stale row"
    # same day, same multiplier: the two functions must line up, otherwise section 2.2's "computed
    # in one place" is only words
    assert scale.loc[at] == pytest.approx(0.8)
    assert bars.loc[bars["ts"] == at, "close"].iloc[0] / 10.0 == pytest.approx(float(scale.loc[at]))


# ---------------------------------------------------------------------------
# 6 · volume dtype
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("adapter_id", ["cn_stock", "akshare_cn", "yahoo_chart", "ccxt", "openbb"])
def test_volume_is_float64_even_for_an_integer_vendor_field(
    adapter_id: str, tmp_path: Path
) -> None:
    """qs-e1nu.21(6): ``volume`` is always float64.

    This is not fussiness: int64 **cannot hold NaN**, so in adapters that pass the vendor dtype
    through, "this bar has no volume" has no representable value -- you can only write 0, and 0
    means "zero volume" (halted / no trades), a completely different thing from "unknown".
    Downstream liquidity filters, the cost model and the capacity upper bound all read this
    column.

    The fixture always feeds an **int** volume, so a float64 coming out can only be the adapter
    converting."""
    df = _FIXTURES[adapter_id](["2024-01-02", "2024-01-03"], tmp_path)
    assert df["volume"].dtype == np.float64, f"{adapter_id}: volume is {df['volume'].dtype}"


def test_spliced_cn_volume_follows_its_history_leg(tmp_path: Path) -> None:
    """``spliced_cn`` does no conversion itself -- ``splice_bars`` carries volume through as-is,
    so its dtype is ``cn_stock``'s dtype. A separate test because it is a **composite** adapter:
    if cn_stock is fixed and this is still int64, a second place on the splice path is changing
    the dtype."""
    from quant.data.sources.akshare_cn_src import AksharedCNSource
    from quant.data.sources.cn_stock_src import CNStockSource
    from quant.data.sources.spliced_cn_src import SplicedCnSource

    dates = ["2024-01-02", "2024-01-03"]
    _write_jqdata_parquet(tmp_path / "cn", "000001", dates)
    src = SplicedCnSource(
        jq=CNStockSource(root=tmp_path / "cn"),
        ak=AksharedCNSource(hist_fn=_akshare_hist_fn([*dates, "2024-01-04"], close=15.0)),
    )
    out = src.fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)
    assert out["volume"].dtype == np.float64
    assert np.isnan(pd.Series([np.nan], dtype=out["volume"].dtype)).all()  # NaN is representable


def test_an_int64_column_cannot_hold_nan_positive_control() -> None:
    """Positive control: the claimed cost is real -- an int64 column has **no** NaN representation.
    This sentence is the **reason** for the whole volume contract, written as an assertion rather
    than prose (ADR-0012).

    Both ways it cashes out are measured: construction raises outright; on in-place assignment
    pandas 2 **silently upcasts to float64** -- the latter is sneakier, because a volume column's
    dtype would then differ between symbols depending on "whether it hit a no-volume day", and
    nothing would say a word."""
    with pytest.raises(ValueError, match="cannot convert float NaN to integer"):
        pd.Series([np.nan], dtype=np.int64)

    col = pd.Series([1, 2], dtype=np.int64)
    col.iloc[0] = np.nan
    assert col.dtype == np.float64, (
        "an int64 column holding NaN stayed int64 -- reread pandas changelog"
    )


# ---------------------------------------------------------------------------
# Addendum: NpzMatrixSource's class-level supported_markets
# ---------------------------------------------------------------------------


def test_npz_matrix_declares_its_market_on_the_class() -> None:
    """When ``supported_markets`` is set only as an instance attribute, class-level introspection
    cannot see it: any class scan for "which adapters serve us.stock" comes up empty here, and
    building an instance needs a root path the scan cannot know."""
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    assert NpzMatrixSource.supported_markets == ("us.stock",)
    # An instance can still override it -- one instance serves one market directory, which is the
    # shape this adapter exists in.
    assert NpzMatrixSource("/nonexistent", market_full="fx.spot").supported_markets == ("fx.spot",)


# ---------------------------------------------------------------------------
# fixture helpers -- deliberately independent of tests/data/test_datasource_contract.py: a probe
# follows the **ticket**, and must not drift with refactors of the fleet-level contract test
# (ADR-0012: "probes stay in the repo, they do not vanish when the ticket closes").
# ---------------------------------------------------------------------------


def _bars_frame(dates: Sequence[str], *, close: float = 1.5) -> pd.DataFrame:
    n = len(dates)
    return pd.DataFrame(
        {
            "ts": pd.to_datetime(list(dates), utc=True),
            "open": [1.0] * n,
            "high": [2.0] * n,
            "low": [0.5] * n,
            "close": [close] * n,
            "volume": [float(_VOL)] * n,
        }
    )


def _secs(ts: str) -> int:
    return int(pd.Timestamp(ts, tz="UTC").timestamp())


def _json_response(payload: object) -> Mock:
    resp = Mock(status_code=200)
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


def _yahoo_payload(timestamps: list[int]) -> dict[str, Any]:
    n = len(timestamps)
    return {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "AAPL"},
                    "timestamp": timestamps,
                    "indicators": {
                        "quote": [
                            {
                                "open": [1.0] * n,
                                "high": [2.0] * n,
                                "low": [0.5] * n,
                                "close": [1.5] * n,
                                "volume": [_VOL] * n,
                            }
                        ]
                    },
                }
            ],
            "error": None,
        }
    }


def _write_fornax_jqdata_parquet(
    root: Path,
    code: str,
    dates: Sequence[str],
    closes: Sequence[float],
    *,
    duplicate: str | None = None,
) -> None:
    """The **fornax** jqdata schema: ``pre_close`` populated, ``factor`` a 1.0 no-op.

    Distinct from :func:`_write_jqdata_parquet` on purpose. That one writes ``factor`` only, so
    ``_adjust`` takes its per-row-multiply branch — which is immune to duplicated rows and
    therefore could never have caught the cumprod corruption (#653 F1). Production data takes
    the ``pre_close`` branch, so a probe about *values* has to write ``pre_close``.

    ``duplicate=<date>`` writes that date's row twice, in place (the archive artifact being
    modelled), leaving the ``pre_close`` chain otherwise intact."""
    pdir = root / "daily" / "price"
    pdir.mkdir(parents=True, exist_ok=True)
    # pre_close[i] = the previous row's close; the first bar anchors on itself (zero return).
    rows = [
        (d, c, closes[i - 1] if i else c)
        for i, (d, c) in enumerate(zip(dates, closes, strict=True))
    ]
    if duplicate is not None:
        at = next(i for i, (d, _c, _p) in enumerate(rows) if d == duplicate)
        rows.insert(at + 1, rows[at])
    n = len(rows)
    pd.DataFrame(
        {
            "date": pd.to_datetime([d for d, _c, _p in rows]),
            "open": [c * 0.99 for _d, c, _p in rows],
            "high": [c * 1.01 for _d, c, _p in rows],
            "low": [c * 0.98 for _d, c, _p in rows],
            "close": [c for _d, c, _p in rows],
            "pre_close": [p for _d, _c, p in rows],
            "volume": [_VOL] * n,
            "factor": [1.0] * n,  # fornax: factor is a no-op, pre_close is what adjusts
            "paused": [0.0] * n,
        }
    ).to_parquet(pdir / f"{code}.parquet")


def _write_jqdata_parquet(root: Path, code: str, dates: Sequence[str]) -> None:
    pdir = root / "daily" / "price"
    pdir.mkdir(parents=True, exist_ok=True)
    if not dates:
        return
    n = len(dates)
    pd.DataFrame(
        {
            "date": pd.to_datetime(list(dates)),
            "open": [1.0] * n,
            "high": [2.0] * n,
            "low": [0.5] * n,
            "close": [1.5] * n,
            "volume": [_VOL]
            * n,  # int: the volume dtype probe relies on it to prove the adapter **converted**
            "factor": [1.0] * n,
            "paused": [0.0] * n,
        }
    ).to_parquet(pdir / f"{code}.parquet")


def _akshare_hist_fn(dates: Sequence[str], *, close: float = 1.5) -> Callable[..., pd.DataFrame]:
    def hist_fn(
        symbol: str, period: str, start_date: str, end_date: str, adjust: str
    ) -> pd.DataFrame:
        n = len(dates)
        if not n:
            return pd.DataFrame()
        return pd.DataFrame(
            {
                "日期": list(dates),
                "股票代码": [symbol] * n,
                "开盘": [1.0] * n,
                "收盘": [close] * n,
                "最高": [2.0] * n,
                "最低": [0.5] * n,
                "成交量": [_VOL] * n,
                "成交额": [1e7] * n,
            }
        )

    return hist_fn


def _write_npz_market(root: Path, dates: Sequence[str]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    n = len(dates)
    (root / "pairs.txt").write_text("AAA\n")
    np.save(root / "timestamps.npy", np.array(list(dates), dtype="datetime64[ns]"))
    np.savez(root / "adjusted_close.npz", data=np.array([[1.5] * n]))
    np.savez(root / "open.npz", data=np.array([[1.0] * n]))
    np.savez(root / "high.npz", data=np.array([[2.0] * n]))
    np.savez(root / "low.npz", data=np.array([[0.5] * n]))
    np.savez(root / "volume.npz", data=np.array([[_VOL] * n]))


def _cn_stock_src(tmp: Path) -> DataSource:
    from quant.data.sources.cn_stock_src import CNStockSource

    (tmp / "cn" / "daily" / "price").mkdir(parents=True, exist_ok=True)
    return CNStockSource(root=tmp / "cn")


def _akshare_src() -> DataSource:
    from quant.data.sources.akshare_cn_src import AksharedCNSource

    return AksharedCNSource(hist_fn=_akshare_hist_fn(()))


def _spliced_src(tmp: Path) -> DataSource:
    from quant.data.sources.akshare_cn_src import AksharedCNSource
    from quant.data.sources.cn_stock_src import CNStockSource
    from quant.data.sources.spliced_cn_src import SplicedCnSource

    root = tmp / "cn_spliced"
    (root / "daily" / "price").mkdir(parents=True, exist_ok=True)
    return SplicedCnSource(
        jq=CNStockSource(root=root), ak=AksharedCNSource(hist_fn=_akshare_hist_fn(()))
    )


def _npz_src(tmp: Path) -> DataSource:
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    root = tmp / "npz_bare"
    _write_npz_market(root, ["2024-01-02"])
    return NpzMatrixSource(root)


# --- one pipe per adapter: "feed these dates, get bars back" (no network anywhere) ------


def _f_cn_stock(dates: Sequence[str], tmp: Path) -> pd.DataFrame:
    from quant.data.sources.cn_stock_src import CNStockSource

    _write_jqdata_parquet(tmp / "cn", "000001", dates)
    return CNStockSource(root=tmp / "cn").fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)


def _f_akshare_cn(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.akshare_cn_src import AksharedCNSource

    return AksharedCNSource(hist_fn=_akshare_hist_fn(dates)).fetch_bars(
        Symbol.parse("cn.stock.000001"), _START, _END
    )


def _f_npz_matrix(dates: Sequence[str], tmp: Path) -> pd.DataFrame:
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    root = tmp / "npz"
    _write_npz_market(root, dates)
    return NpzMatrixSource(root).fetch_bars(Symbol.parse("us.stock.AAA"), _START, _END)


def _f_ib(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from types import SimpleNamespace

    from quant.data.sources.ib_source import IBSource

    raw = [
        SimpleNamespace(
            ts_event=int(pd.Timestamp(d, tz="UTC").value),
            ts_init=int(
                pd.Timestamp(d, tz="UTC").value
            ),  # adapter reads ts_init (bar close, qs-3jxz)
            open=1.0,
            high=2.0,
            low=0.5,
            close=1.5,
            volume=_VOL,
        )
        for d in dates
    ]
    return IBSource(fetch_fn=lambda **_kw: raw, min_request_interval=0.0).fetch_bars(
        Symbol.parse("us.stock.AAPL"), _START, _END
    )


def _f_yahoo_chart(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.yahoo_chart_src import YahooChartSource

    payload = _yahoo_payload([_secs(f"{d} 14:30") for d in dates])
    with patch(
        "quant.data.sources.yahoo_chart_src.requests.get", return_value=_json_response(payload)
    ):
        return YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)


def _f_ccxt(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from unittest.mock import MagicMock

    from quant.data.sources.ccxt_src import CCXTSource

    rows = [
        [int(pd.Timestamp(d, tz="UTC").value // 1_000_000), 1.0, 2.0, 0.5, 1.5, _VOL] for d in dates
    ]
    with patch("ccxt.binance") as ex_cls:
        ex = MagicMock()
        ex.fetch_ohlcv.side_effect = [rows, []]  # the adapter paginates until an empty batch
        ex_cls.return_value = ex
        return CCXTSource(exchange="binance").fetch_bars(
            Symbol.parse("crypto.spot.BTC/USDT"), _START, _END
        )


def _f_openbb(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.openbb.source import OpenBBSource

    n = len(dates)
    frame = pd.DataFrame(
        {
            "date": list(dates),
            "open": [1.0] * n,
            "high": [2.0] * n,
            "low": [0.5] * n,
            "close": [1.5] * n,
            "volume": [_VOL] * n,
        }
    )
    return OpenBBSource(fetch_fn=lambda **_kw: frame).fetch_bars(
        Symbol.parse("us.stock.AAPL"), _START, _END
    )


_FIXTURES: dict[str, Callable[[Sequence[str], Path], pd.DataFrame]] = {
    "cn_stock": _f_cn_stock,
    "akshare_cn": _f_akshare_cn,
    "npz_matrix": _f_npz_matrix,
    "ib": _f_ib,
    "yahoo_chart": _f_yahoo_chart,
    "ccxt": _f_ccxt,
    "openbb": _f_openbb,
}
