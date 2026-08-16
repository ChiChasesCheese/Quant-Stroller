"""qs-e0dc: the PIT borrowable-names panel that feeds ``borrow_availability_gate``.

Mirrors the other cn_ashare axis tests: a synthetic jqdata ``margin_universe`` shard on a
tmp root, no network and no fornax. The properties pinned here are the ones that decide
whether a short leg was fillable, and each has a matching failure mode we have actually seen:

* keep ``kind == 'sec'`` only — ``'cash'`` is the margin-BUY list, and treating it as a locate
  would grant borrows that never existed (roughly doubling the apparent shortable universe);
* forward-fill from publication dates, never backfill — a name listed in 2023 was not
  borrowable in 2018, the same lookahead class as a terminal-survivor universe;
* unlisted codes come back all-False, not missing, so the gate reads "not borrowable" rather
  than "no data";
* no margin axis on this host -> all-False, i.e. the conservative direction.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.data.cn_ashare import cn_shortable_panel

CODES = ["000001.XSHE", "600000.XSHG", "300750.XSHE"]


def _write_axis(root: Path, rows: list[tuple[str, str, str]]) -> None:
    d = root / "margin"
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=["date", "code", "kind"]).assign(
        date=lambda f: pd.to_datetime(f["date"])
    ).to_parquet(d / "margin_universe.parquet", index=False)


def _index(days: list[str]) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.to_datetime(days))


def test_only_the_securities_lending_list_grants_a_locate(tmp_path: Path) -> None:
    _write_axis(
        tmp_path,
        [
            ("2020-01-01", "000001.XSHE", "sec"),
            ("2020-01-01", "600000.XSHG", "cash"),  # margin-buy only: NOT borrowable
        ],
    )
    out = cn_shortable_panel(_index(["2020-01-02"]), CODES, root=tmp_path)
    assert bool(out.loc[out.index[0], "000001.XSHE"]) is True
    assert bool(out.loc[out.index[0], "600000.XSHG"]) is False


def test_listing_does_not_apply_retroactively(tmp_path: Path) -> None:
    _write_axis(tmp_path, [("2023-01-01", "300750.XSHE", "sec")])
    out = cn_shortable_panel(_index(["2018-06-01", "2023-06-01"]), CODES, root=tmp_path)
    assert bool(out.loc[out.index[0], "300750.XSHE"]) is False  # five years too early
    assert bool(out.loc[out.index[1], "300750.XSHE"]) is True


def test_membership_persists_between_publication_dates(tmp_path: Path) -> None:
    """The list is published as of-dates, not daily, so a bar between two publications must
    inherit the latest one rather than dropping to False."""
    _write_axis(tmp_path, [("2020-01-01", "000001.XSHE", "sec")])
    out = cn_shortable_panel(
        _index(["2020-01-01", "2020-03-15", "2020-09-30"]), CODES, root=tmp_path
    )
    assert out["000001.XSHE"].tolist() == [True, True, True]


def test_codes_the_venue_never_listed_are_false_not_missing(tmp_path: Path) -> None:
    _write_axis(tmp_path, [("2020-01-01", "000001.XSHE", "sec")])
    out = cn_shortable_panel(_index(["2020-06-01"]), CODES, root=tmp_path)
    assert list(out.columns) == CODES
    assert out.notna().all().all()
    assert bool(out.loc[out.index[0], "600000.XSHG"]) is False


def test_host_without_the_margin_axis_reports_nothing_borrowable(tmp_path: Path) -> None:
    """Off-fornax there is no margin zone. All-False makes the gate treat the short leg as
    unfillable, which is the conservative direction — the alternative (all-True) would grant
    a blanket locate on exactly the hosts that cannot verify one."""
    out = cn_shortable_panel(_index(["2020-06-01"]), CODES, root=tmp_path)
    assert out.shape == (1, 3)
    assert not out.to_numpy().any()


def test_timezone_aware_index_is_supported(tmp_path: Path) -> None:
    """Backtest panels carry UTC-aware indices; a naive-vs-aware mismatch would raise rather
    than silently mis-align, but the panel has to accept the aware case in the first place."""
    _write_axis(tmp_path, [("2020-01-01", "000001.XSHE", "sec")])
    idx = pd.date_range("2020-06-01", periods=2, freq="D", tz="UTC")
    out = cn_shortable_panel(idx, CODES, root=tmp_path)
    assert out.index.tz is not None
    assert out["000001.XSHE"].tolist() == [True, True]
