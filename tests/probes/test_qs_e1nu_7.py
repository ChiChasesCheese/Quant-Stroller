"""qs-e1nu.7 — the CN public accessors reproduce the pod loaders they replaced, bit for bit.

Twelve pods plus seven e2e scripts each carried their own copy of "resolve ``~/dataset/cn_stock``,
pivot the PIT components, multiply close by factor" — twenty files. Fourteen of them hid the env
key behind ``"CN_" + "DATASET"`` so the layer-discipline AST scan saw no raw marker; the other six
named the raw path outright and were pinned in that gate's allowlist. Replacing them all with
:mod:`quant.data.cn_ashare` accessors is only safe if the numbers do not move: these are delivered
verdicts, and a silently different panel would rewrite history.

So every legacy loader body is **pinned below** (copied from the pod as it stood at ``6dc8e4a5``)
and asserted equal to the accessor that replaced it, on a synthetic archive that carries the shapes
the real one has: suspended bars, a code with no ``money`` column, a code with no parquet at all,
multi-index membership overlap, year-sharded axes. ``assert_frame_equal`` with ``check_exact=True``
— same values, same dtypes, same column order, same NaN mask, same PIT boundary.

**The only edits made to a pinned body**, applied uniformly and to nothing else:

1. module-global paths become parameters (``PRICE_DIR`` -> ``price_dir``), so one archive fixture
   can drive them all;
2. ``print(...)`` progress lines are dropped — they emit no value into any panel.

Nothing is deleted for convenience. In particular podD's ``comp["code"].map(_norm_code)`` is kept
(``legacy_norm_code`` below is podD's, verbatim) rather than assumed away: the accessor does not
normalize, so "``_norm_code`` is the identity on component files" is an assertion here, not a
comment. An earlier revision of this file had quietly dropped that line.

The real-archive counterpart (podB / podD / podI / podJ / podK against fornax's 5511 names) is
``research/qs_e1nu7_fornax_equivalence.py`` with its receipt under ``research/logs/``; this file is
the part that keeps working after that host is gone.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal, assert_series_equal

from quant.data.cn_ashare import (
    cn_adjusted_close,
    cn_archive_root,
    cn_axis,
    cn_axis_available,
    cn_axis_shards,
    cn_index_close,
    cn_index_components,
    cn_iter_price_frames,
    cn_pit_universe,
    cn_price_frames,
    cn_price_panels,
    cn_root,
)
from research.pods.podB_index_recon.index_reconstitution import membership_panel

REPO = Path(__file__).resolve().parents[2]

# The files that carried a hand-rolled raw-path expression before this ticket.
REWRITTEN = (
    "research/cn_industry_st_e2e.py",
    "research/alpha_zoo_e2e.py",
    "research/cn_ashare_smoke_e2e.py",
    "research/cn_factors_e2e.py",
    "research/cn_pead_strategy_e2e.py",
    "research/multi_asset_book_e2e.py",
    "research/multi_asset_combo_e2e.py",
    "research/pods/podA_cn_vrp/eval.py",
    "research/pods/podB_index_recon/eval.py",
    "research/pods/podD_margin_flow/eval.py",
    "research/pods/podE_billboard_flow/eval.py",
    "research/pods/podF_preannounce_drift/eval.py",
    "research/pods/podF2_preannounce_neutral/eval.py",
    "research/pods/podG_shareholder_count/eval.py",
    "research/pods/podH_cn_option_varharvest/eval.py",
    "research/pods/podI_lockup_supply/eval.py",
    "research/pods/podI_lockup_supply/lot_feasibility.py",
    "research/pods/podJ_call_auction/eval.py",
    "research/pods/podK_futures_member/eval.py",
    "research/pods/podL_preannounce_tail/eval.py",
)

CODES = ["000001.XSHE", "600000.XSHG", "300001.XSHE", "000002.XSHE"]
# 000002 gets no price parquet at all (an index member delisted before the price archive starts);
# 300001 gets no ``money`` column (the shape that made podD's turnover panel narrower than close).


# --------------------------------------------------------------------------- synthetic archive ---
@pytest.fixture(scope="module")
def archive(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A miniature jqdata CN zone with the shapes that make the loaders differ."""
    root = tmp_path_factory.mktemp("cn_stock")
    rng = np.random.default_rng(7)
    dates = pd.bdate_range("2020-01-01", periods=90)

    price_dir = root / "daily" / "price"
    price_dir.mkdir(parents=True)
    for i, code in enumerate(CODES[:3]):
        n = len(dates)
        close = 10.0 + np.cumsum(rng.normal(0, 0.2, n))
        factor = np.linspace(1.0, 1.0 + 0.1 * (i + 1), n)
        paused = np.zeros(n)
        paused[[5, 6, 40]] = 1.0  # suspended bars: must vanish from every panel at once
        frame = {
            "date": dates,
            "open": close * 0.99,
            "close": close,
            "high": close * 1.02,
            "low": close * 0.97,
            "volume": rng.uniform(1e5, 1e6, n),
            "high_limit": close * 1.1,
            "low_limit": close * 0.9,
            "paused": paused,
            "factor": factor,
        }
        if code != "300001.XSHE":  # the code with no yuan-turnover column
            frame["money"] = rng.uniform(1e7, 1e8, n)
        pd.DataFrame(frame).to_parquet(price_dir / f"{code}.parquet")

    index_dir = root / "index"
    index_dir.mkdir(parents=True)
    snaps = [d.strftime("%Y-%m-%d") for d in dates[::20]]
    pd.DataFrame(
        [{"date": d, "code": c} for d in snaps for c in ("000001.XSHE", "300001.XSHE")]
    ).to_parquet(index_dir / "components_zz1000.parquet")
    pd.DataFrame(
        # overlaps zz1000 on 000001 — the union must de-duplicate, not double-count
        [{"date": d, "code": c} for d in snaps for c in ("000001.XSHE", "600000.XSHG")]
    ).to_parquet(index_dir / "components_hs300.parquet")
    pd.DataFrame([{"date": d, "code": "000002.XSHE"} for d in snaps]).to_parquet(
        index_dir / "components_zz500.parquet"
    )

    for year in (2020, 2021):
        (root / "mtss").mkdir(exist_ok=True)
        pd.DataFrame(
            {
                "date": pd.bdate_range(f"{year}-01-01", periods=10),
                "sec_code": ["000001.XSHE"] * 10,
                "fin_value": rng.uniform(1e8, 2e8, 10),
                "sec_value": rng.uniform(1e6, 2e6, 10),
            }
        ).to_parquet(root / "mtss" / f"mtss_{year}.parquet")

    (root / "billboard").mkdir()
    for year in (2015, 2016, 2017):  # 2015 is outside podE's YEARS window on purpose
        pd.DataFrame(
            {
                "code": ["000001.XSHE"] * 4,
                "day": pd.bdate_range(f"{year}-03-01", periods=4),
                "net_value": rng.normal(0, 1e7, 4),
                "sales_depart_name": ["机构专用"] * 4,
            }
        ).to_parquet(root / "billboard" / f"billboard_{year}.parquet")

    (root / "locked_shares").mkdir()
    for year in (2020, 2021):
        pd.DataFrame(
            {
                "code": ["000001.XSHE"] * 3,
                "day": pd.bdate_range(f"{year}-06-01", periods=3),
                "rate1": rng.uniform(0, 0.5, 3),
                "rate2": rng.uniform(0, 2.0, 3),
            }
        ).to_parquet(root / "locked_shares" / f"locked_{year}.parquet")

    (root / "call_auction").mkdir()
    for year in (2020, 2021):
        pd.DataFrame(
            {
                "code": ["000001.XSHE"] * 5,
                "time": pd.bdate_range(f"{year}-02-03", periods=5),
                "current": rng.uniform(9, 11, 5),
                "volume": rng.uniform(1e4, 1e5, 5),
            }
        ).to_parquet(root / "call_auction" / f"call_auction_{year}.parquet")

    (root / "margin").mkdir()
    pd.DataFrame(
        {"date": snaps, "code": ["000001.XSHE"] * len(snaps), "kind": ["stock"] * len(snaps)}
    ).to_parquet(root / "margin" / "margin_universe.parquet")

    (root / "finance_extra").mkdir()
    pd.DataFrame(
        {
            "code": ["000001.XSHE"] * 4,
            "end_date": pd.bdate_range("2020-03-31", periods=4, freq="QE"),
            "pub_date": pd.bdate_range("2020-04-20", periods=4, freq="QE"),
            "share_holders": rng.uniform(1e5, 2e5, 4),
        }
    ).to_parquet(root / "finance_extra" / "holder_num.parquet")
    pd.DataFrame(
        {
            "code": ["000001.XSHE"] * 4,
            "pub_date": pd.bdate_range("2020-01-15", periods=4, freq="QE"),
            "end_date": pd.bdate_range("2019-12-31", periods=4, freq="QE"),
            "profit_ratio_min": rng.normal(0, 30, 4),
            "profit_ratio_max": rng.normal(0, 30, 4),
        }
    ).to_parquet(root / "finance_extra" / "fin_forecast.parquet")

    (root / "index_daily").mkdir()
    pd.DataFrame(
        {"date": dates, "close": 3000 + np.cumsum(rng.normal(0, 5, len(dates)))}
    ).to_parquet(root / "index_daily" / "000300.XSHG.parquet")
    return root


# ------------------------------------------------------- legacy loader bodies, pinned verbatim ---
def legacy_norm_code(code: str) -> str:
    """podD ``_norm_code`` — the suffix rule podD applied to component codes before pivoting."""
    s = str(code)
    if "." in s:
        return s
    return f"{s}.XSHG" if s.startswith("6") else f"{s}.XSHE"


def legacy_pit_universe_single(path: Path) -> pd.DataFrame:
    """podF / podF2 / podI / podJ / podL ``_pit_universe`` — single component file."""
    comp = pd.read_parquet(path)
    comp["date"] = pd.to_datetime(comp["date"], utc=True)
    return (
        comp.assign(member=True)
        .pivot_table(index="date", columns="code", values="member", fill_value=False)
        .sort_index()
        .astype(bool)
    )


def legacy_pit_universe_union(index_dir: Path, indices: tuple[str, ...]) -> pd.DataFrame:
    """podD ``_pit_universe`` — union across index component files, ``_norm_code`` included."""
    frames = []
    for name in indices:
        fp = index_dir / f"components_{name}.parquet"
        if not fp.exists():
            continue
        comp = pd.read_parquet(fp, columns=["date", "code"])
        comp["date"] = pd.to_datetime(comp["date"], utc=True)
        comp["code"] = comp["code"].map(legacy_norm_code)
        frames.append(comp)
    if not frames:
        return pd.DataFrame()
    allc = pd.concat(frames, ignore_index=True).drop_duplicates(["date", "code"])
    wide = (
        allc.assign(member=True)
        .pivot_table(index="date", columns="code", values="member", fill_value=False)
        .sort_index()
        .astype(bool)
    )
    return wide


def legacy_pit_membership_e(index_dir: Path, indices: tuple[str, ...]) -> pd.DataFrame:
    """podE ``_pit_membership`` — union, dedup before the tz conversion."""
    frames = []
    for name in indices:
        fp = index_dir / f"components_{name}.parquet"
        if fp.exists():
            frames.append(pd.read_parquet(fp)[["date", "code"]])
    comp = pd.concat(frames, ignore_index=True).drop_duplicates()
    comp["date"] = pd.to_datetime(comp["date"], utc=True)
    return (
        comp.assign(member=True)
        .pivot_table(index="date", columns="code", values="member", fill_value=False)
        .sort_index()
        .astype(bool)
    )


def legacy_adjusted_close_panel(price_dir: Path, codes: list[str]) -> pd.DataFrame:
    """podE / podF ``_adjusted_close_panel``."""
    cols: dict[str, pd.Series] = {}
    for code in codes:
        fp = price_dir / f"{code}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp, columns=["date", "close", "factor", "paused"])
        df = df[df["paused"] == 0.0]
        if df.empty:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        cols[code] = pd.Series((df["close"] * df["factor"]).to_numpy(), index=ts)
    return pd.DataFrame(cols).sort_index()


def legacy_adjusted_close_panel_smoke(
    price_dir: Path, codes: list[str]
) -> tuple[pd.DataFrame, float, float]:
    """``cn_ashare_smoke_e2e._adjusted_close_panel``.

    One declared deviation beyond the two blanket ones: the loop's ``fac_lo`` / ``fac_hi``
    diagnostics are RETURNED rather than printed, because the rewrite computes them from the
    ``factor`` panel instead of the loop and that arithmetic is what has to be compared.
    """
    cols: dict[str, pd.Series] = {}
    fac_lo, fac_hi = 1.0, 1.0
    for code in codes:
        fp = price_dir / f"{code}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp, columns=["date", "close", "factor", "paused"])
        df = df[df["paused"] == 0.0]  # drop suspended days (no real trading)
        if df.empty:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        adj = (df["close"] * df["factor"]).to_numpy()
        cols[code] = pd.Series(adj, index=ts)
        fac_lo, fac_hi = (
            min(fac_lo, float(df["factor"].min())),
            max(fac_hi, float(df["factor"].max())),
        )
    panel = pd.DataFrame(cols).sort_index()
    return panel, fac_lo, fac_hi


def legacy_price_panels_d(price_dir: Path, codes: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """podD ``_price_panels`` — adjusted close plus the yuan-turnover panel."""
    close_cols: dict[str, pd.Series] = {}
    money_cols: dict[str, pd.Series] = {}
    for code in codes:
        fp = price_dir / f"{code}.parquet"
        if not fp.exists():
            continue
        cols = ["date", "close", "factor", "paused"]
        df = pd.read_parquet(fp)
        have_money = "money" in df.columns
        df = df[[c for c in cols + (["money"] if have_money else []) if c in df.columns]]
        df = df[df["paused"] == 0.0]
        if df.empty:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        close_cols[code] = pd.Series((df["close"] * df["factor"]).to_numpy(), index=ts)
        if have_money:
            money_cols[code] = pd.Series(df["money"].to_numpy(), index=ts)
    close = pd.DataFrame(close_cols).sort_index()
    money = pd.DataFrame(money_cols).sort_index() if money_cols else pd.DataFrame(index=close.index)
    return close, money


def legacy_price_frames_g(price_dir: Path, codes: list[str]) -> dict[str, pd.DataFrame]:
    """podG ``_price_frames`` — per-code adjusted close + share volume."""
    out: dict[str, pd.DataFrame] = {}
    for code in codes:
        fp = price_dir / f"{code}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp, columns=["date", "close", "factor", "paused", "volume"])
        df = df[df["paused"] == 0.0]
        if df.empty:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        out[code] = pd.DataFrame(
            {"close": (df["close"] * df["factor"]).to_numpy(), "volume": df["volume"].to_numpy()},
            index=ts,
        ).sort_index()
    return out


_PRICE_FIELDS_J = ("open", "close", "factor", "high_limit", "low_limit")


def legacy_price_panels_j(frames: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """podJ ``_price_panels`` — adjusted open/close plus the raw limit-price fields."""
    cols: dict[str, dict[str, pd.Series]] = {
        k: {} for k in ("open_adj", "close_adj", *_PRICE_FIELDS_J)
    }
    for code, df in frames.items():
        if not {"date", "paused", *_PRICE_FIELDS_J}.issubset(df.columns):
            continue
        d = df[df["paused"] == 0.0]
        if d.empty:
            continue
        ts = pd.to_datetime(d["date"], utc=True)
        factor = d["factor"].astype(float).to_numpy()
        cols["open_adj"][code] = pd.Series(d["open"].astype(float).to_numpy() * factor, index=ts)
        cols["close_adj"][code] = pd.Series(d["close"].astype(float).to_numpy() * factor, index=ts)
        for field in _PRICE_FIELDS_J:
            cols[field][code] = pd.Series(d[field].astype(float).to_numpy(), index=ts)
    return {k: pd.DataFrame(v).sort_index() for k, v in cols.items()}


def legacy_price_panels_i(
    price_dir: Path, codes: list[str]
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """podI ``_price_panels`` — adjusted close, an ``at_limit`` mask, median turnover."""
    close_cols: dict[str, pd.Series] = {}
    limit_cols: dict[str, pd.Series] = {}
    liq: dict[str, float] = {}
    for code in codes:
        fp = price_dir / f"{code}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp)
        if not {"date", "close", "factor", "paused"}.issubset(df.columns):
            continue
        df = df[df["paused"] == 0.0]
        if df.empty:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        close_cols[code] = pd.Series((df["close"] * df["factor"]).to_numpy(), index=ts)
        if {"high_limit", "low_limit"}.issubset(df.columns):
            hi = pd.to_numeric(df["high_limit"], errors="coerce").to_numpy()
            lo = pd.to_numeric(df["low_limit"], errors="coerce").to_numpy()
            raw = pd.to_numeric(df["close"], errors="coerce").to_numpy()
            limit_cols[code] = pd.Series(
                np.isclose(raw, hi, rtol=1e-4) | np.isclose(raw, lo, rtol=1e-4), index=ts
            )
        vol_col = next((c for c in ("money", "amount") if c in df.columns), None)
        if vol_col is not None:
            liq[code] = float(pd.to_numeric(df[vol_col], errors="coerce").median())
        elif "volume" in df.columns:
            liq[code] = float((df["close"] * df["volume"]).median())
    close = pd.DataFrame(close_cols).sort_index()
    at_limit = (
        pd.DataFrame(limit_cols).reindex(index=close.index, columns=close.columns).fillna(False)
        if limit_cols
        else pd.DataFrame(False, index=close.index, columns=close.columns)
    )
    return close, at_limit.astype(bool), pd.Series(liq, dtype=float)


def legacy_load_components_b(component_files: dict[str, Path], index_dir: Path) -> pd.DataFrame:
    """podB ``_load_components`` — the long ``[date, code]`` union, de-duplicated.

    podB is the one consumer of the LONG frame (``membership_panel`` pivots it downstream), so the
    de-duplication shows up as a row count, not as a cell — which is why this is asserted on
    ``len`` as well as on values.
    """
    frames: list[pd.DataFrame] = []
    for name, fp in component_files.items():  # noqa: B007 - `name` fed the dropped print()
        if not fp.exists():
            continue
        df = pd.read_parquet(fp, columns=["date", "code"])
        frames.append(df)
    if not frames:
        raise FileNotFoundError(f"no component files under {index_dir}")
    return pd.concat(frames, ignore_index=True).drop_duplicates(["date", "code"])


def legacy_index_close(index_daily: Path, code: str) -> pd.Series:
    """podH ``_index_close``."""
    fp = index_daily / f"{code}.parquet"
    if not fp.exists():
        return pd.Series(dtype=float)
    df = pd.read_parquet(fp, columns=["date", "close"])
    ts = pd.to_datetime(df["date"], utc=True)
    return pd.Series(df["close"].to_numpy(dtype=float), index=ts).sort_index()


def legacy_ashare_index_k(ashare_index: Path) -> pd.Series:
    """podK ``_load_ashare_index`` — same file as podH's, a DIFFERENT numeric rule.

    podH cast with ``to_numpy(dtype=float)`` (a non-numeric close raises); podK used
    ``pd.to_numeric(errors="coerce")`` (a non-numeric close becomes NaN). The accessor kept podH's
    rule, so podK's contract is the one that had to be checked rather than assumed — see
    ``test_index_close_raises_on_a_non_numeric_close``.
    """
    if not ashare_index.exists():
        return pd.Series(dtype=float)
    d = pd.read_parquet(ashare_index)
    ts = pd.to_datetime(d["date"], utc=True)
    s = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=ts).sort_index()
    return s.pct_change(fill_method=None)


def legacy_concat_shards(directory: Path, pattern: str) -> pd.DataFrame:
    """podI ``_locked_frame`` / podD ``_fin_sec_panels`` shard walk / cn_ashare ``_concat_years``."""
    fs = sorted(directory.glob(pattern))
    return pd.concat([pd.read_parquet(f) for f in fs], ignore_index=True) if fs else pd.DataFrame()


@pytest.fixture(scope="module")
def archive_missing_factor(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A price zone whose one code carries ``money`` but NOT ``factor``.

    The shape the accessor's merged column rule could have moved: the receipt-era
    ``cn_adjusted_close`` fetched turnover in a second pass needing only ``{date, paused, money}``,
    so such a code reached the money panel; today one pass needs ``{date, paused, close, factor}``
    and it reaches neither. ``CODES`` cannot carry it — podD's own loader *crashes* on it — so it
    gets its own archive, and the difference is stated rather than smoothed over.
    """
    root = tmp_path_factory.mktemp("cn_stock_nofactor")
    price_dir = root / "daily" / "price"
    price_dir.mkdir(parents=True)
    dates = pd.bdate_range("2020-01-01", periods=10)
    pd.DataFrame(
        {
            "date": dates,
            "close": np.linspace(10.0, 11.0, 10),
            "paused": np.zeros(10),
            "money": np.full(10, 1e7),
        }
    ).to_parquet(price_dir / "900001.XSHE.parquet")
    return root


def test_a_code_missing_a_required_column_is_skipped_from_every_panel(
    archive_missing_factor: Path,
) -> None:
    """Required columns gate the whole code; optional ones gate only their own panel.

    Two claims in one, because they are the same rule seen from both sides: ``money`` is optional
    (300001 keeps its close column and merely misses from turnover — asserted above), while
    ``factor`` is required and its absence removes the code everywhere. Without this, dropping
    ``*adjust`` from ``need`` passes the whole suite.
    """
    codes = ["900001.XSHE"]
    panels = cn_price_panels(
        codes, root=archive_missing_factor, adjust=("close",), optional_fields=("money",)
    )
    assert panels["close_adj"].empty, "a code with no `factor` cannot yield an adjusted close"
    assert panels["money"].empty, "and must not sneak into the turnover panel on its own"
    close, turnover = cn_adjusted_close(codes, root=archive_missing_factor, volume_field="money")
    assert close.empty and turnover.empty

    # podD's own loader never survived this shape either, so excluding it is not a regression —
    # and the fornax census (`column_census.money_no_factor`) records that it is 0 names anyway.
    with pytest.raises(KeyError):
        legacy_price_panels_d(archive_missing_factor / "daily" / "price", codes)


# ------------------------------------------------------------------------------ equivalence ------
def test_pit_universe_matches_single_index_loader(archive: Path) -> None:
    old = legacy_pit_universe_single(archive / "index" / "components_zz1000.parquet")
    new = cn_pit_universe("zz1000", root=archive)
    assert_frame_equal(old, new, check_exact=True)


def test_pit_universe_matches_pod_d_union_loader(archive: Path) -> None:
    old = legacy_pit_universe_union(archive / "index", ("hs300", "zz500"))
    new = cn_pit_universe(("hs300", "zz500"), root=archive)
    assert_frame_equal(old, new, check_exact=True)


def test_pod_d_norm_code_is_the_identity_on_component_files(archive: Path) -> None:
    """The one line podD's loader had and the accessor does not — asserted, not assumed.

    jqdata writes component codes exchange-suffixed, so ``_norm_code`` cannot fire; podD needed it
    for mtss ``sec_code``, which arrives bare. If a future component file ships bare codes this
    goes red and podD's universe silently changing is caught here instead of in a verdict.
    """
    comp = cn_index_components(("hs300", "zz500", "zz1000"), root=archive)
    assert not comp.empty
    unnormalized = [c for c in comp["code"] if legacy_norm_code(c) != c]
    assert not unnormalized, f"_norm_code is NOT the identity on these: {unnormalized[:10]}"


def test_index_components_matches_pod_b_long_loader(archive: Path) -> None:
    """podB consumes the LONG frame, so the union's row count is the assertion (qs-e1nu.7 R4).

    The pivoted mask cannot see a de-duplication bug — ``pivot_table`` folds duplicate rows into
    one cell — so dropping ``drop_duplicates`` moves nothing there. It moves ``len`` here.
    """
    names = ("hs300", "zz500", "zz1000")
    index_dir = archive / "index"
    old = legacy_load_components_b(
        {n: index_dir / f"components_{n}.parquet" for n in names}, index_dir
    )
    new = cn_index_components(names, root=archive)

    assert len(new) == len(old), "the long union changed row count — de-duplication moved"
    per_file = sum(
        len(pd.read_parquet(archive / "index" / f"components_{n}.parquet")) for n in names
    )
    assert len(new) < per_file, "fixture has no cross-index overlap — this assertion is vacuous"

    # podB read the vendor's own ``date``; the accessor normalizes it to UTC. Same rows either way,
    # and ``membership_panel`` (podB's only consumer) converts to UTC itself, so the panel is
    # identical — which is the claim that actually protects podB's delivered verdict.
    old_utc = old.assign(date=pd.to_datetime(old["date"], utc=True))
    assert_frame_equal(
        old_utc.sort_values(["date", "code"]).reset_index(drop=True),
        new.sort_values(["date", "code"]).reset_index(drop=True),
        check_exact=True,
    )
    dates = pd.DatetimeIndex(sorted(new["date"].unique()))
    assert_frame_equal(membership_panel(old, dates), membership_panel(new, dates), check_exact=True)


def test_pit_universe_matches_pod_e_union_loader(archive: Path) -> None:
    """podE deduped before the tz conversion; the accessor dedups after. Same rows either way."""
    old = legacy_pit_membership_e(archive / "index", ("hs300", "zz1000"))
    new = cn_pit_universe(("hs300", "zz1000"), root=archive)
    assert_frame_equal(old, new, check_exact=True)


def test_pit_universe_is_empty_off_host(tmp_path: Path) -> None:
    assert cn_pit_universe("zz1000", root=tmp_path).empty
    assert cn_index_components(("hs300", "zz500"), root=tmp_path).empty


def test_adjusted_close_matches_pod_e_and_f_loader(archive: Path) -> None:
    old = legacy_adjusted_close_panel(archive / "daily" / "price", CODES)
    new, _ = cn_adjusted_close(CODES, root=archive)
    assert_frame_equal(old, new, check_exact=True)
    assert "000002.XSHE" not in new.columns  # no parquet on this host -> absent, not NaN column


def test_adjusted_close_drops_suspended_bars(archive: Path) -> None:
    close, _ = cn_adjusted_close(CODES, root=archive)
    raw = pd.read_parquet(archive / "daily" / "price" / "000001.XSHE.parquet")
    paused_days = pd.to_datetime(raw.loc[raw["paused"] != 0.0, "date"], utc=True)
    assert not close.index.intersection(pd.DatetimeIndex(paused_days)).size


def test_price_panels_matches_pod_d_close_and_money(archive: Path) -> None:
    old_close, old_money = legacy_price_panels_d(archive / "daily" / "price", CODES)
    new_close, new_money = cn_adjusted_close(CODES, root=archive, volume_field="money")
    assert_frame_equal(old_close, new_close, check_exact=True)
    assert_frame_equal(old_money, new_money, check_exact=True)
    # the money panel is narrower than close: 300001 has no yuan-turnover column
    assert set(new_close.columns) - set(new_money.columns) == {"300001.XSHE"}


def test_adjusted_close_matches_pod_g_close_and_volume(archive: Path) -> None:
    frames = legacy_price_frames_g(archive / "daily" / "price", CODES)
    old_close = pd.DataFrame({c: f["close"] for c, f in frames.items()}).sort_index()
    old_volume = pd.DataFrame({c: f["volume"] for c, f in frames.items()}).sort_index()
    new_close, new_volume = cn_adjusted_close(CODES, root=archive, volume_field="volume")
    assert_frame_equal(old_close, new_close, check_exact=True)
    assert_frame_equal(old_volume, new_volume, check_exact=True)


def test_price_panels_matches_pod_j_loader(archive: Path) -> None:
    frames = cn_price_frames(CODES, root=archive)
    old = legacy_price_panels_j(frames)
    new = cn_price_panels(frames=frames, fields=_PRICE_FIELDS_J, adjust=("open", "close"))
    assert set(old) == set(new)
    for key in old:
        assert_frame_equal(old[key], new[key], check_exact=True, obj=key)


def test_price_frames_matches_pod_j_raw_reader(archive: Path) -> None:
    price_dir = archive / "daily" / "price"
    old = {
        code: pd.read_parquet(price_dir / f"{code}.parquet")
        for code in CODES
        if (price_dir / f"{code}.parquet").exists()
    }
    new = cn_price_frames(CODES, root=archive)
    assert list(old) == list(new)
    for code in old:
        assert_frame_equal(old[code], new[code], check_exact=True, obj=code)


def test_price_frames_feed_pod_i_loader_unchanged(archive: Path) -> None:
    """podI keeps its ``at_limit`` / liquidity logic; only the path resolution moved."""
    old_close, old_limit, old_liq = legacy_price_panels_i(archive / "daily" / "price", CODES)
    frames = cn_price_frames(CODES, root=archive)
    new_close = cn_price_panels(frames=frames, adjust=("close",))["close_adj"]
    assert_frame_equal(old_close, new_close, check_exact=True)
    assert old_limit.shape == old_close.shape and old_liq.notna().any()


def test_smoke_e2e_single_pass_matches_the_two_diagnostics_and_the_panel(archive: Path) -> None:
    """``cn_ashare_smoke_e2e`` was the one caller whose arithmetic moved, not just its I/O.

    It needed the adjusted panel AND the factor range, and the eager rewrite got the range by
    holding every frame. Asking ``cn_price_panels`` for the ``factor`` panel alongside
    ``close_adj`` gets both from one streaming pass — but only if the two panels cover exactly the
    same bars, which is what this asserts (``need`` is unchanged: ``factor`` was already required
    by ``adjust=("close",)``, so no code enters or leaves the universe either).
    """
    old_panel, old_lo, old_hi = legacy_adjusted_close_panel_smoke(
        archive / "daily" / "price", CODES
    )
    panels = cn_price_panels(CODES, root=archive, fields=("factor",), adjust=("close",))
    factor, new_panel = panels["factor"], panels["close_adj"]

    assert_frame_equal(old_panel, new_panel, check_exact=True)
    assert min(1.0, float(factor.min().min())) == old_lo
    assert max(1.0, float(factor.max().max())) == old_hi
    # asking for the extra panel must not change which codes survive the column requirement
    assert list(factor.columns) == list(new_panel.columns)
    assert_frame_equal(
        cn_price_panels(CODES, root=archive, adjust=("close",))["close_adj"],
        new_panel,
        check_exact=True,
    )


def test_iter_price_frames_yields_exactly_what_the_dict_holds(archive: Path) -> None:
    streamed = list(cn_iter_price_frames(CODES, root=archive))
    eager = cn_price_frames(CODES, root=archive)
    assert [code for code, _ in streamed] == list(eager)
    for code, frame in streamed:
        assert_frame_equal(frame, eager[code], check_exact=True, obj=code)


def test_iter_price_frames_holds_one_frame_at_a_time(
    archive: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The point of the streaming seam: reading is lazy, so podB/podI/podF2 hold one frame.

    Before qs-e1nu.7's follow-up those three pods each read one file per loop iteration on ``main``;
    routing them through the eager ``cn_price_frames`` would have made a 2000-name universe
    materialize ~1GB of vendor columns at once — on a **borrowed** host. Counting reads is how that
    stays true: a mutation that makes the iterator eager (``return iter(list(...))``) fails here.
    """
    import quant.data.cn_ashare as mod

    reads: list[str] = []
    real = mod.pd.read_parquet

    def counted(path, *args, **kwargs):  # type: ignore[no-untyped-def]
        reads.append(str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(mod.pd, "read_parquet", counted)

    stream = cn_iter_price_frames(CODES, root=archive)
    assert reads == [], "creating the iterator must not touch the disk"
    next(stream)
    assert len(reads) == 1, f"one pull, one file — got {len(reads)}"
    reads.clear()
    cn_price_frames(CODES, root=archive)
    assert len(reads) == 3, "the eager form reads every existing code up front"


def test_index_close_matches_pod_h_loader(archive: Path) -> None:
    old = legacy_index_close(archive / "index_daily", "000300.XSHG")
    new = cn_index_close("000300.XSHG", root=archive)
    assert_series_equal(old, new, check_exact=True)
    assert cn_index_close("999999.XSHG", root=archive).empty


def test_index_close_matches_pod_k_loader(archive: Path) -> None:
    """podK read the same file through a different numeric rule; on clean data they agree."""
    daily = archive / "index_daily"
    old = legacy_ashare_index_k(daily / "000300.XSHG.parquet")
    new = cn_index_close("000300.XSHG", root=archive).pct_change(fill_method=None)
    assert_series_equal(old, new, check_exact=True)
    assert legacy_ashare_index_k(daily / "999999.XSHG.parquet").empty


def test_index_close_raises_on_a_non_numeric_close(tmp_path: Path) -> None:
    """The one place the two legacy rules disagree, pinned rather than left to be discovered.

    podK coerced a dirty close to NaN and carried on; podH (and now the accessor) refuses. Refusing
    is the right rule for an index level — a silent NaN propagates into ``pct_change`` and then into
    a beta estimate — but it IS a behaviour change for podK, so it is stated here. The fornax
    receipt records that ``000300.XSHG``'s close is float on the real archive, i.e. the rules agree
    on every byte podK ever ran on.
    """
    daily = tmp_path / "index_daily"
    daily.mkdir(parents=True)
    pd.DataFrame(
        {"date": pd.bdate_range("2020-01-01", periods=3), "close": ["1.0", "n/a", "3.0"]}
    ).to_parquet(daily / "000300.XSHG.parquet")

    coerced = legacy_ashare_index_k(daily / "000300.XSHG.parquet")
    assert bool(coerced.isna().any()), "podK's rule was to coerce, not to raise"
    with pytest.raises(ValueError, match="could not convert string to float"):
        cn_index_close("000300.XSHG", root=tmp_path)


@pytest.mark.parametrize(
    ("axis", "subdir", "pattern"),
    [
        ("mtss", "mtss", "mtss_*.parquet"),
        ("locked_shares", "locked_shares", "locked_*.parquet"),
        ("call_auction", "call_auction", "call_auction_*.parquet"),
        ("billboard", "billboard", "billboard_*.parquet"),
    ],
)
def test_axis_matches_legacy_shard_concat(
    archive: Path, axis: str, subdir: str, pattern: str
) -> None:
    old = legacy_concat_shards(archive / subdir, pattern)
    assert_frame_equal(old, cn_axis(axis, root=archive), check_exact=True)  # type: ignore[arg-type]


def test_axis_year_filter_matches_pod_e_year_loop(archive: Path) -> None:
    """podE read ``billboard_{y}.parquet`` for y in ``range(2016, 2026)`` — 2015 stays out."""
    years = range(2016, 2026)
    frames = [
        pd.read_parquet(archive / "billboard" / f"billboard_{y}.parquet")
        for y in years
        if (archive / "billboard" / f"billboard_{y}.parquet").exists()
    ]
    old = pd.concat(frames, ignore_index=True)
    assert_frame_equal(old, cn_axis("billboard", root=archive, years=years), check_exact=True)
    assert len(old) < len(cn_axis("billboard", root=archive))  # the 2015 shard really is excluded


def test_axis_shards_prune_columns_like_pod_j(archive: Path) -> None:
    cols = ["code", "current"]
    old = [
        pd.read_parquet(fp, columns=cols)
        for fp in sorted((archive / "call_auction").glob("call_auction_*.parquet"))
    ]
    new = list(cn_axis_shards("call_auction", root=archive, columns=cols))
    assert len(old) == len(new) == 2
    for a, b in zip(old, new, strict=True):
        assert_frame_equal(a, b, check_exact=True)


def test_single_file_axes_match_direct_reads(archive: Path) -> None:
    for axis, rel in (
        ("margin", "margin/margin_universe.parquet"),
        ("holder_num", "finance_extra/holder_num.parquet"),
        ("fin_forecast", "finance_extra/fin_forecast.parquet"),
    ):
        old = pd.read_parquet(archive / rel)
        assert_frame_equal(old, cn_axis(axis, root=archive), check_exact=True)  # type: ignore[arg-type]
        assert cn_axis_available(axis, root=archive)  # type: ignore[arg-type]


def test_axes_report_unavailable_off_host(tmp_path: Path) -> None:
    for axis in ("margin", "mtss", "call_auction", "locked_shares", "holder_num"):
        assert not cn_axis_available(axis, root=tmp_path)  # type: ignore[arg-type]
        assert cn_axis(axis, root=tmp_path).empty  # type: ignore[arg-type]


def test_cn_root_reads_the_env_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CN_DATASET", str(tmp_path))
    assert cn_root() == tmp_path
    assert cn_root("/explicit") == Path("/explicit")  # an explicit root still wins
    monkeypatch.delenv("CN_DATASET")
    assert cn_root() == Path.home() / "dataset" / "cn_stock"


def test_both_roots_expand_a_literal_tilde(monkeypatch: pytest.MonkeyPatch) -> None:
    """The deploy commands pass ``CN_DATASET=~/dataset/cn_stock``; an unexpanded ``~`` would
    resolve to a directory that does not exist rather than failing loudly."""
    monkeypatch.setenv("CN_DATASET", "~/dataset/cn_stock")
    monkeypatch.setenv("FORNAX_DATASET", "~/dataset")
    assert cn_root() == Path.home() / "dataset" / "cn_stock"
    assert cn_archive_root() == Path.home() / "dataset"


# ------------------------------------------------------------------------- the rewritten files ---
def test_every_cn_ashare_import_in_the_repo_resolves() -> None:
    """Promoting ``_root`` to ``cn_root`` broke ``top_cn_issuance_e2e``, which imported the
    private name — a runtime ImportError no linter reports, because ruff checks names inside a
    file and mypy does not follow ``research/``. So the suite checks the edge itself."""
    import ast as _ast

    module = _ast.parse((REPO / "src/quant/data/cn_ashare.py").read_text(encoding="utf-8"))
    exported: set[str] = set()
    for node in module.body:
        if isinstance(node, _ast.FunctionDef | _ast.AsyncFunctionDef | _ast.ClassDef):
            exported.add(node.name)
        elif isinstance(node, _ast.Assign):
            exported.update(t.id for t in node.targets if isinstance(t, _ast.Name))
        elif isinstance(node, _ast.AnnAssign) and isinstance(node.target, _ast.Name):
            exported.add(node.target.id)

    broken: list[str] = []
    for root in ("src", "research", "tests", "scripts"):
        for path in sorted((REPO / root).rglob("*.py")):
            for node in _ast.walk(_ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, _ast.ImportFrom) and node.module == "quant.data.cn_ashare":
                    broken += [
                        f"{path.relative_to(REPO)}:{node.lineno}: no such name {a.name!r}"
                        for a in node.names
                        if a.name not in exported
                    ]
    assert not broken, "\n".join(broken)


def test_rewritten_files_resolve_the_cn_root_through_the_data_layer() -> None:
    """No pod re-derives the archive path: every one imports the accessors instead."""
    offenders = []
    for rel in REWRITTEN:
        src = (REPO / rel).read_text(encoding="utf-8")
        if "quant.data.cn_ashare" not in src:
            offenders.append(f"{rel}: no cn_ashare import")
        for needle in ('"dataset"', "'dataset'", '"cn_stock"', "'cn_stock'", 'daily" / "price'):
            if needle in src:
                offenders.append(f"{rel}: still builds a raw path ({needle})")
    assert not offenders, "\n".join(offenders)
