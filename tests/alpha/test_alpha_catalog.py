"""Spec for quant.alpha.catalog — the unified factor catalog (normalization + tag + ledger join).

Every factor source in the repo (public alpha zoos via ta_cn, the in-house generator
pool, web-scouted candidates) is normalized into one CatalogEntry schema with style
tags and provenance, then joined against the experiment ledger for an honest per-factor
status. Sources that cannot load (missing optional extra) are reported, never silently
dropped — mirroring compute_library's skipped contract.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from quant.alpha import catalog as cat
from quant.alpha.catalog import (
    CatalogEntry,
    build_entries,
    catalog_table,
    generator_entries,
    library_entries,
    qlib_entries,
    scouted_entries,
    style_tags,
)

# ------------------------------------------------------------------ style tags


def test_style_tags_momentum_keyword() -> None:
    assert "momentum" in style_tags("momentum_12_1", "过去12月动量延续")


def test_style_tags_reversal_and_volatility_from_mechanism() -> None:
    tags = style_tags("bollinger_z", "布林 z 分(波动标准化的偏离):均值回归")
    assert "reversal" in tags
    assert "volatility" in tags


def test_style_tags_volume_from_formula() -> None:
    assert "volume" in style_tags("gen_x", "", "volume.rolling(20).mean() / volume")


def test_style_tags_composite_family() -> None:
    assert "composite" in style_tags("mad_ratio+vol_ratio", "复合:rank 平均")


def test_style_tags_unknown_is_empty_and_deterministic() -> None:
    assert style_tags("zzz", "no keywords here") == ()
    a = style_tags("bollinger_z", "波动 均值回归 动量")
    assert a == tuple(sorted(a))


# ------------------------------------------------------------------ generator source


def test_generator_entries_carry_provenance_and_tags() -> None:
    entries = generator_entries()

    assert len(entries) > 100  # 70 singles + 91 pairwise composites
    ids = [e.id for e in entries]
    assert len(ids) == len(set(ids))
    e = entries[0]
    assert e.origin == "generator"
    assert e.license == "in-house"
    assert e.formula
    assert e.markets == ("us.stock", "cn.stock", "crypto.spot", "fx.spot")
    assert any("composite" in x.tags for x in entries)  # pairwise blends are tagged


# ------------------------------------------------------------------ scouted source


def _write_candidates(path: Path) -> None:
    payload = [
        {
            "id": "drif_daily_seq_21d",
            "name": "Daily-return-sequence factor",
            "source": "https://ssrn.com/abstract=6005614 (Cakici et al., 2026)",
            "published": "2026-01",
            "kind": "cross_sectional",
            "markets": ["equity"],
            "horizon_days": 21,
            "formula_py": "((close.shift(5) / close.shift(21) - 1)).rank(axis=1)",
            "mechanism": "recent week reverses while earlier weeks continue",
        },
        {
            "id": "vol_of_vol",
            "name": "Vol-of-vol",
            "source": "arXiv:2601.00001",
            "published": "2026-02",
            "kind": "cross_sectional",
            "markets": ["equity", "crypto"],
            "horizon_days": 5,
            "formula_py": "-close.pct_change().rolling(21).std().rolling(21).std().rank(axis=1)",
            "mechanism": "uncertainty about risk is priced",
        },
    ]
    path.write_text(json.dumps(payload))


def test_scouted_entries_map_candidate_schema(tmp_path: Path) -> None:
    p = tmp_path / "candidates.json"
    _write_candidates(p)

    entries = scouted_entries(p)

    assert [e.id for e in entries] == ["drif_daily_seq_21d", "vol_of_vol"]
    e = entries[0]
    assert e.origin == "scouted"
    assert e.formula.startswith("((close.shift(5)")
    assert e.markets == ("equity",)
    assert e.horizon == 21
    assert e.published == "2026-01"
    assert "ssrn.com" in e.source
    assert "volatility" in entries[1].tags


def test_scouted_entries_missing_file_is_empty(tmp_path: Path) -> None:
    assert scouted_entries(tmp_path / "nope.json") == []


# ------------------------------------------------------------------ qlib expression source


def _write_qlib_exprs(path: Path) -> None:
    payload = {
        "meta": {
            "generator": "qlib_lab/scripts/export_expressions.py",
            "qlib_version": "0.9.7",
            "license": "MIT (Microsoft qlib)",
        },
        "alpha158": [
            {"name": "KMID", "expression": "($close-$open)/$open"},
            {"name": "STD5", "expression": "Std($close, 5)/$close"},
        ],
        "alpha360": [{"name": "CLOSE59", "expression": "Ref($close, 59)/$close"}],
    }
    path.write_text(json.dumps(payload))


def test_qlib_entries_map_expression_sets(tmp_path: Path) -> None:
    p = tmp_path / "qlib_expressions.json"
    _write_qlib_exprs(p)

    entries = qlib_entries(p)

    assert [e.id for e in entries] == ["qlib158_KMID", "qlib158_STD5", "qlib360_CLOSE59"]
    e = entries[0]
    assert e.origin == "qlib_alpha158"
    assert e.family == "alpha158"
    assert e.license == "MIT (Microsoft qlib)"
    assert "qlib" in e.source
    assert e.formula == "($close-$open)/$open"
    assert "candle" in e.tags  # KMID is a K-bar body feature
    assert "volatility" in entries[1].tags  # Std(...) expression
    assert entries[2].origin == "qlib_alpha360"


def test_qlib_entries_missing_file_is_empty(tmp_path: Path) -> None:
    assert qlib_entries(tmp_path / "nope.json") == []


# ------------------------------------------------------------------ library source (ta_cn)


def test_library_entries_degrade_when_extra_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> dict[str, object]:
        raise ImportError("uv sync --extra alphas")

    monkeypatch.setattr(cat.library, "load_alpha101", boom)
    monkeypatch.setattr(cat.library, "load_alpha191", boom)
    monkeypatch.setattr(cat.library, "load_ta", boom)
    monkeypatch.setattr(cat.library, "load_tsfresh", boom)

    entries, skipped = library_entries()

    assert entries == []
    assert set(skipped) == {"alpha101", "alpha191", "ta", "tsfresh"}
    assert "alphas" in skipped["alpha101"]


def test_library_entries_wrap_factor_specs(monkeypatch: pytest.MonkeyPatch) -> None:
    from quant.alpha.library import FactorSpec

    spec = FactorSpec(
        name="wq101_alpha_003",
        fn=lambda close: close,
        inputs=("open_", "volume"),
        family="alpha101",
        source="ta_cn 0.5.x (wukan1986, MIT) / Kakushadze 2016",
        license="MIT",
        formula="(-1 * correlation(rank(open), rank(volume), 10))",
    )
    monkeypatch.setattr(cat.library, "load_alpha101", lambda: {spec.name: spec})
    monkeypatch.setattr(cat.library, "load_alpha191", lambda: {})
    monkeypatch.setattr(cat.library, "load_ta", lambda: {})
    monkeypatch.setattr(cat.library, "load_tsfresh", lambda: {})

    entries, skipped = library_entries()

    assert skipped == {}
    assert len(entries) == 1
    e = entries[0]
    assert e.id == "wq101_alpha_003"
    assert e.origin == "alpha101"
    assert e.license == "MIT"
    assert e.inputs == ("open_", "volume")
    assert "correlation" in e.formula


# ------------------------------------------------------------------ build + ledger join


def _entry(id_: str, family: str) -> CatalogEntry:
    return CatalogEntry(
        id=id_,
        name=id_,
        family=family,
        origin="generator",
        formula="close.rank(axis=1)",
    )


def test_catalog_table_joins_best_ledger_row_per_family() -> None:
    entries = [_entry("gen_bollinger_z_20", "bollinger_z"), _entry("gen_mad_5", "mad_ratio")]
    ledger = pd.DataFrame(
        [
            {"exp_id": "a", "family": "bollinger_z", "verdict": "REJECT", "sharpe": 0.3},
            {"exp_id": "b", "family": "bollinger_z", "verdict": "REJECT", "sharpe": 0.7},
        ]
    )

    table = catalog_table(entries, ledger)

    assert list(table["id"]) == ["gen_bollinger_z_20", "gen_mad_5"]
    row = table.set_index("id").loc["gen_bollinger_z_20"]
    assert row["status"] == "REJECT"
    assert row["sharpe"] == 0.7
    assert row["n_runs"] == 2
    untested = table.set_index("id").loc["gen_mad_5"]
    assert untested["status"] == "untested"
    assert pd.isna(untested["sharpe"])


def test_catalog_table_matches_ledger_family_by_entry_id_too() -> None:
    entries = [_entry("drif_daily_seq_21d", "drif")]
    ledger = pd.DataFrame(
        [{"exp_id": "x", "family": "drif_daily_seq_21d", "verdict": "PASS", "sharpe": 1.1}]
    )

    table = catalog_table(entries, ledger)

    assert table.iloc[0]["status"] == "PASS"


def test_catalog_table_matches_vault_prefixed_ledger_family() -> None:
    """gate_vault_factor records family as vault_<family> — the join must see through
    that prefix, or every battery-gated library factor reads untested."""
    entries = [_entry("ta_volatility_keltner_channel_wband", "ta_volatility")]
    ledger = pd.DataFrame(
        [{"exp_id": "x", "family": "vault_ta_volatility", "verdict": "REJECT", "sharpe": 0.85}]
    )

    table = catalog_table(entries, ledger)

    assert table.iloc[0]["status"] == "REJECT"


def test_catalog_table_dedupes_ids_and_serializes_tuples() -> None:
    entries = [_entry("dup", "f1"), _entry("dup", "f2")]

    table = catalog_table(entries, None)

    assert len(table) == 1
    assert isinstance(table.iloc[0]["tags"], str)  # tuple columns flattened for the web tier
    assert isinstance(table.iloc[0]["markets"], str)


def test_build_entries_unions_sources_and_reports_skips(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def boom() -> dict[str, object]:
        raise ImportError("uv sync --extra alphas")

    monkeypatch.setattr(cat.library, "load_alpha101", boom)
    monkeypatch.setattr(cat.library, "load_alpha191", boom)
    monkeypatch.setattr(cat.library, "load_ta", boom)
    monkeypatch.setattr(cat.library, "load_tsfresh", boom)
    p = tmp_path / "candidates.json"
    _write_candidates(p)

    entries, skipped = build_entries(candidates_path=p)

    origins = {e.origin for e in entries}
    assert "generator" in origins
    assert "scouted" in origins
    assert set(skipped) == {"alpha101", "alpha191", "ta", "tsfresh"}
    ids = [e.id for e in entries]
    assert len(ids) == len(set(ids))


def test_build_entries_includes_uncovered_ledger_families() -> None:
    """Every family ever gated appears in the catalog — hand-written research rounds
    live only in the ledger, so uncovered ledger families become origin='ledger' rows."""
    ledger = pd.DataFrame(
        [
            {"exp_id": "x", "family": "fx_carry", "verdict": "REJECT", "sharpe": 0.1},
            {"exp_id": "y", "family": "bollinger_z", "verdict": "REJECT", "sharpe": 0.2},
        ]
    )

    entries, _ = build_entries(ledger=ledger)

    by_id = {e.id: e for e in entries}
    assert "fx_carry" in by_id
    assert by_id["fx_carry"].origin == "ledger"
    assert "carry" in by_id["fx_carry"].tags
    # bollinger_z is already covered by a generator family — no duplicate ledger row
    assert not any(e.origin == "ledger" and e.family == "bollinger_z" for e in entries)


def test_build_entries_accepts_multiple_candidate_files(tmp_path: Path) -> None:
    p1 = tmp_path / "a.json"
    _write_candidates(p1)
    p2 = tmp_path / "b.json"
    p2.write_text(
        json.dumps(
            [
                {
                    "id": "r2_seed",
                    "name": "r2",
                    "source": "arXiv:2607.00001",
                    "markets": ["equity"],
                    "formula_py": "close.rank(axis=1)",
                    "mechanism": "",
                }
            ]
        )
    )

    entries, _ = build_entries(candidates_path=[p1, p2])

    ids = {e.id for e in entries}
    assert {"drif_daily_seq_21d", "vol_of_vol", "r2_seed"} <= ids


def test_vault_entries_list_mined_factors(tmp_path: Path) -> None:
    """Mined factor objects in the vault (qlib lab / factory survivors) appear in the
    catalog with origin='vault', the recipe as formula, and vault metrics preserved."""
    import pandas as pd

    from quant import vault
    from quant.alpha.catalog import vault_entries

    long_fmt = pd.DataFrame(
        {
            "datetime": pd.date_range("2024-01-01", periods=3),
            "instrument": ["A", "A", "A"],
            "value": [0.1, 0.2, 0.3],
        }
    )
    vault.save_factor(
        long_fmt,
        vault.FactorMeta(
            factor_id="qm_vol20",
            name="vol20",
            family="qlib_expr",
            source="qlib",
            recipe="Std($close, 20)/$close",
            metrics={"rank_ic": 0.03},
        ),
        root=tmp_path,
    )

    entries = vault_entries(tmp_path)

    assert len(entries) == 1
    e = entries[0]
    assert e.id == "qm_vol20"
    assert e.origin == "vault"
    assert e.formula == "Std($close, 20)/$close"
    assert "volatility" in e.tags


def test_vault_entries_missing_root_is_empty(tmp_path: Path) -> None:
    from quant.alpha.catalog import vault_entries

    assert vault_entries(tmp_path / "nope") == []


def test_ledger_entries_see_through_vault_prefix() -> None:
    """A battery-gated library family (vault_ta_volatility) is already represented by
    its ta entries — no duplicate origin='ledger' row for the vault_-prefixed family."""
    ledger = pd.DataFrame(
        [{"exp_id": "x", "family": "vault_bollinger_z", "verdict": "REJECT", "sharpe": 0.5}]
    )

    entries, _ = build_entries(ledger=ledger)

    assert not any(e.origin == "ledger" and "bollinger_z" in e.family for e in entries)


# ------------------------------------------------------------------ entries/ledger split


def test_entries_table_never_joins_ledger() -> None:
    """entries_table emits entity columns only, with status always untested -- this is the
    persisted half (deps-heavy, verdict-free); ledger verdicts must be computed fresh at read
    time by join_ledger_status (deps-light, never stale)."""
    from quant.alpha.catalog import entries_table

    entries = [_entry("gen_x", "bollinger_z")]

    table = entries_table(entries)

    assert list(table["status"]) == ["untested"]
    assert pd.isna(table.iloc[0]["sharpe"])


def test_join_ledger_status_matches_catalog_table_composition() -> None:
    """catalog_table = entries_table + join_ledger_status combined, bit-for-bit identical."""
    from quant.alpha.catalog import entries_table, join_ledger_status

    entries = [_entry("gen_bollinger_z_20", "bollinger_z")]
    ledger = pd.DataFrame(
        [{"exp_id": "a", "family": "bollinger_z", "verdict": "REJECT", "sharpe": 0.7}]
    )

    composed = join_ledger_status(entries_table(entries), ledger)
    direct = catalog_table(entries, ledger)

    pd.testing.assert_frame_equal(composed, direct)


def test_catalog_table_forwards_the_candidate_pool() -> None:
    """``catalog_table`` is the last entry point that could still project status without the
    candidate criterion (qs-e1nu.23).

    It has no production caller, but it is public, tested, and the module docstring once pointed
    at it ("the web endpoint serves this table as-is") -- the next person wiring a surface will
    reach for it and quietly get the lenient version back. So it must pass the candidate pool
    through: omitting the pool is now a **visible** choice at the call site, not a default this
    function makes for you.
    """
    from quant.experiment.ledger import candidate_rows

    entries = [_entry("gen_rig", "top_overlay_rig")]
    ledger = pd.DataFrame(
        [
            {
                "exp_id": "rig_ctrl",
                "family": "top_overlay_rig",
                "verdict": "REJECT",
                "sharpe": 0.61,
                "stack": "overlay",
                "arm": "control",
            },
            {  # the row that stays silent in a declared family = stale, not legacy
                "exp_id": "rig_oracle",
                "family": "top_overlay_rig",
                "verdict": "PASS",
                "sharpe": 1.010,
                "stack": "overlay",
                "arm": None,
            },
        ]
    )

    lenient = catalog_table(entries, ledger).set_index("id")
    assert lenient.loc["gen_rig", "status"] == "PASS"  # no pool = old criterion, kept

    strict = catalog_table(entries, ledger, candidates=candidate_rows(ledger)).set_index("id")
    assert strict.loc["gen_rig", "status"] == cat.UNDECLARED_STATUS
    assert pd.isna(strict.loc["gen_rig", "sharpe"]), (
        "1.010 is the oracle's number; must not leak through here"
    )
    assert int(strict.loc["gen_rig", "n_runs"]) == 2, "honest N must not shrink"


def test_join_ledger_status_honours_an_injected_candidate_pool() -> None:
    """The factor catalog must not keep reporting PASS on the same ledger the scoreboard marks
    UNDECLARED (qs-e1nu.23).

    Measured: before unification, on the live ledger the catalog reported **8 PASS** while the
    scoreboard reported 4, and headlined the look-ahead oracle ``top_overlay_rig`` at **1.010**
    -- same parquet, same site, two pages.
    The candidate criterion is injected by the caller rather than imported here: the
    ``.importlinter`` layer order puts ``quant.alpha`` **below** ``quant.experiment``, so this
    module cannot reach that rule and has to be handed it by a caller that can.
    """
    from quant.alpha.catalog import UNDECLARED_STATUS, entries_table, join_ledger_status
    from quant.experiment.ledger import VERDICT_UNDECLARED, candidate_rows

    assert UNDECLARED_STATUS == VERDICT_UNDECLARED, "the two projections must use the same word"

    entries = [_entry("gen_rig", "top_overlay_rig"), _entry("gen_mom", "xs_mom")]
    ledger = pd.DataFrame(
        [
            # undeclared overlay: a comparative claim that takes no side -> not a candidate
            {
                "exp_id": "rig_oracle",
                "family": "top_overlay_rig",
                "verdict": "PASS",
                "sharpe": 1.010,
                "stack": "overlay",
                "arm": None,
            },
            {
                "exp_id": "mom_a",
                "family": "xs_mom",
                "verdict": "PASS",
                "sharpe": 0.6,
                "stack": "alpha",
                "arm": "strategy",
            },
        ]
    )
    table = entries_table(entries)

    lenient = join_ledger_status(table, ledger).set_index("id")
    assert (
        lenient.loc["gen_rig", "status"] == "PASS"
    )  # old behaviour: catalog judges alone, disagrees with scoreboard

    joined = join_ledger_status(table, ledger, candidates=candidate_rows(ledger)).set_index("id")
    rig = joined.loc["gen_rig"]
    assert rig["status"] == UNDECLARED_STATUS, (
        "scoreboard downgraded it; catalog page must not report PASS"
    )
    assert pd.isna(rig["sharpe"]), "1.010 is the oracle's number; must not stay on the catalog page"
    assert int(rig["n_runs"]) == 1, "honest N must not shrink: a search that happened stays counted"
    assert joined.loc["gen_mom", "status"] == "PASS"  # positive control: declared one unchanged
    assert joined.loc["gen_mom", "sharpe"] == 0.6


def test_join_ledger_status_survives_a_candidate_pool_with_no_comparable_score() -> None:
    """Injecting the candidate pool moves ``idxmax`` onto a subset, and the catalog page inherited
    the scoreboard's all-NA defect (qs-e1nu.23).

    ``_headline_index`` got a guard on the scoreboard side, but here
    ``pool.groupby("family")["sharpe"].idxmax()`` has none: an all-NA group returns NaN and
    ``pool.loc[...]`` then raises ``KeyError``. Before tightening, ``pool`` was the whole
    ledger, and a non-candidate row's score would incidentally rescue the family; after
    tightening, "candidate rows have no sharpe, non-candidate rows do" is reachable for the
    first time -- the exact shape of the scoreboard bug, except a failure on this path turns
    the whole ``/api/reports/factor-catalog`` into a 500.
    """
    from quant.alpha.catalog import UNDECLARED_STATUS, entries_table, join_ledger_status
    from quant.experiment.ledger import candidate_rows

    entries = [_entry("gen_x", "fam"), _entry("gen_y", "other")]
    ledger = pd.DataFrame(
        [
            # Candidate (declared a strategy) but this row has no sharpe -- union_by_name reads
            # an old parquet with the column missing as NULL, so hand-written/legacy files can
            # produce such a row.
            {
                "exp_id": "cand",
                "family": "fam",
                "verdict": "REJECT",
                "sharpe": None,
                "stack": "alpha",
                "arm": "strategy",
            },
            # non-candidate yet scored -- before tightening, this is what rescued the family from
            # NaN.
            {
                "exp_id": "stale",
                "family": "fam",
                "verdict": "PASS",
                "sharpe": 0.7,
                "stack": "alpha",
                "arm": "control",
            },
            {
                "exp_id": "ok",
                "family": "other",
                "verdict": "PASS",
                "sharpe": 0.6,
                "stack": "alpha",
                "arm": "strategy",
            },
        ]
    )
    table = entries_table(entries)

    joined = join_ledger_status(table, ledger, candidates=candidate_rows(ledger)).set_index("id")

    row = joined.loc["gen_x"]
    assert row["status"] == "REJECT", "它有候选,只是候选没分 —— 不是「未申报」"
    assert pd.isna(row["sharpe"]), "候选没有分数就是没有分数,不许借对照臂的 0.7"
    assert row["status"] != UNDECLARED_STATUS
    assert int(row["n_runs"]) == 2, "诚实 N 数的是全部 run,不看候选与否"
    # positive control: a normal family in the same call is unchanged, proving the above is not an
    # empty pass bought by the whole table failing.
    assert joined.loc["gen_y", "status"] == "PASS"
    assert joined.loc["gen_y", "sharpe"] == 0.6


def test_join_ledger_status_empty_table_is_noop() -> None:
    from quant.alpha.catalog import entries_table, join_ledger_status

    empty = entries_table([])
    out = join_ledger_status(empty, pd.DataFrame([{"family": "x", "sharpe": 1.0}]))

    assert out.empty


# ------------------------------------------------------------------ export (materialized snapshot)


def test_export_catalog_writes_entries_csv_and_meta(tmp_path: Path) -> None:
    """Materialized catalog table: entities only (no ledger join; the reader computes verdicts,
    never stale) + meta (counts / missing sources)."""
    from quant.alpha.catalog import export_catalog

    out = export_catalog(tmp_path / "catalog")

    assert out.name == "entries.csv"
    df = pd.read_csv(out)
    assert len(df) > 100  # the generator pool alone exceeds 100
    assert {"id", "origin", "status", "formula", "tags"} <= set(df.columns)
    assert (df["status"] == "untested").all()  # not joined, honestly unknown
    meta = json.loads((tmp_path / "catalog" / "meta.json").read_text())
    assert meta["total"] == len(df)
    assert "skipped_sources" in meta and "generated_from" in meta and "origins" in meta


def test_load_catalog_snapshot_roundtrip_and_missing_is_empty(tmp_path: Path) -> None:
    from quant.alpha.catalog import export_catalog, load_catalog_meta, load_catalog_snapshot

    assert load_catalog_snapshot(tmp_path / "nope").empty
    assert load_catalog_meta(tmp_path / "nope") == {}

    export_catalog(tmp_path / "catalog")
    df = load_catalog_snapshot(tmp_path / "catalog")
    meta = load_catalog_meta(tmp_path / "catalog")

    assert len(df) > 100
    assert meta["total"] == len(df)


def test_snapshot_plus_fresh_ledger_join_shows_current_judgment(tmp_path: Path) -> None:
    """Typical read: entities from disk (may lack the alphas sources but at least has the
    generator) + the ledger read fresh in memory -- verdicts always reflect the current ledger
    and never show a stale conclusion just because the snapshot was generated yesterday."""
    from quant.alpha.catalog import (
        export_catalog,
        join_ledger_status,
        load_catalog_snapshot,
    )

    export_catalog(tmp_path / "catalog")
    snapshot = load_catalog_snapshot(tmp_path / "catalog")
    any_family = snapshot.iloc[0]["family"]
    ledger = pd.DataFrame([{"exp_id": "z", "family": any_family, "verdict": "PASS", "sharpe": 1.5}])

    joined = join_ledger_status(snapshot, ledger)

    row = joined[joined["family"] == any_family].iloc[0]
    assert row["status"] == "PASS"
    assert row["sharpe"] == 1.5


# ------------------------------------------------------------------ snapshot-preferring reader


def test_load_or_build_prefers_snapshot_over_live_build(tmp_path: Path) -> None:
    """Standard read for routes / the docs site: prefer the on-disk snapshot (full entities
    without the alphas extra), while ledger-only families (ledger-dependent, deps-light) are
    always computed fresh and appended -- so reading the snapshot never misses a hand-written
    research family that was written to the ledger today."""
    from quant.alpha.catalog import export_catalog, load_or_build_entries_table

    export_catalog(tmp_path / "catalog")
    ledger = pd.DataFrame(
        [{"exp_id": "x", "family": "fx_carry", "verdict": "REJECT", "sharpe": 0.1}]
    )

    table, skipped = load_or_build_entries_table(tmp_path / "catalog", ledger=ledger)

    assert len(table) > 100
    assert "fx_carry" in set(table["id"])  # ledger-only families computed fresh and appended
    assert isinstance(skipped, dict)


def test_load_or_build_falls_back_to_live_when_snapshot_missing(tmp_path: Path) -> None:
    from quant.alpha.catalog import load_or_build_entries_table

    table, skipped = load_or_build_entries_table(tmp_path / "no-such-snapshot", ledger=None)

    assert len(table) > 100  # the generator pool is still there (independent of the snapshot)
    assert isinstance(skipped, dict)


def test_load_catalog_snapshot_preserves_dtypes_across_csv_roundtrip(tmp_path: Path) -> None:
    """CSV cannot tell "empty string" from "missing": fields like published that default to an
    empty string come back from CSV misread by pandas as NaN/float64, and readers that treat
    them as strings (e.g. .str.contains) blow up. The snapshot reader must repair them to
    string columns and horizon to a numeric column, matching the dtypes entries_table()
    produces directly."""
    from quant.alpha.catalog import entries_table, load_catalog_snapshot

    live = entries_table([_entry("x", "f1")])  # published="" by default in _entry/CatalogEntry
    export_catalog_root = tmp_path / "catalog"
    export_catalog_root.mkdir()
    live.to_csv(export_catalog_root / "entries.csv", index=False)

    snapshot = load_catalog_snapshot(export_catalog_root)

    assert snapshot["published"].dtype == object
    assert snapshot.iloc[0]["published"] == ""  # not NaN
    assert pd.api.types.is_numeric_dtype(snapshot["horizon"])
    assert snapshot["tags"].dtype == object
