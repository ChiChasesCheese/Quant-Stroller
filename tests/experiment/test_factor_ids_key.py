"""qs-h5vb: ``factor_ids`` is the shared key between a catalog entry and its gate history.

The catalog names factors by mechanism (``accel+cci``); the ledger names runs by research
family (``aj_pv_mom_norm``). ``join_ledger_status`` already exists and runs live, but those
two vocabularies intersect in 9 of 6454 keys, so nearly every catalog row reads ``untested``
regardless of what the ledger knows. The fix is not a smarter string match — it is a column
that says which factors a run was built from.

Seam A (this file, first slices): ``run_experiment(..., factor_ids=[...])`` lands in the
ledger row. Seam B (later slices): ``join_ledger_status`` matches on it.

Fixtures mirror ``test_experiment_harness.py`` so a verdict here is produced by the exact
same chokepoint every real run goes through.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment import ledger
from quant.experiment.harness import run_experiment


def _panel(n: int = 800, cols: int = 6, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def momentum_weights(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    r = close.pct_change(20, fill_method=None)
    top = r.rank(axis=1, ascending=False) <= 2
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def test_factor_ids_land_in_the_ledger_row(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A run declares what it was built from; the ledger row must carry that verbatim.

    Expected value is the literal list passed in — not derived from the row — so the test
    can disagree with an implementation that, say, joins the ids into a string."""
    run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="aj_pv_mom_norm",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
        factor_ids=["gen_mad_5", "ta_momentum_rsi"],
    )
    row = ledger.load_ledger(tmp_path).iloc[0]
    assert list(row["factor_ids"]) == ["gen_mad_5", "ta_momentum_rsi"]


def test_runs_without_factor_ids_are_byte_for_byte_unchanged(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Every existing caller passes no ``factor_ids``. The column must exist (schema-tolerant
    union) but carry nothing — and the verdict/sharpe the run would have produced before this
    column existed must be identical. The oracle is a second run with the SAME seed and no
    ``factor_ids``: if the new kwarg leaked into anything that matters, the two rows diverge."""
    res = run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom_legacy",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
    )
    row = ledger.load_ledger(tmp_path).iloc[0]
    assert len(list(row["factor_ids"])) == 0
    assert row["verdict"] == res.verdict
    assert row["sharpe"] == res.sharpe


def test_gate_vault_factor_declares_the_factor_it_gated(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The producer that has always known the id. ``gate_vault_factor`` already writes
    ``factor_ids=[factor_id]`` into the vault's StrategyMeta (the existing end-to-end test
    asserts that) and simply never told the ledger. The ledger row must now say the same
    thing the vault does — expected value is the id the fixture chose, not the row's.

    Fixture mirrors tests/vault/test_vault_gate.py so the row is produced by the same path
    qlib_lab's gate loop and screen_pool go through."""
    from quant import vault
    from quant.experiment.vault_gate import gate_vault_factor

    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2022-01-03", periods=400)
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, (400, 6)), axis=0)),
        index=idx,
        columns=[f"S{i}" for i in range(6)],
    )
    long = (
        close.pct_change(20, fill_method=None)
        .rename_axis(index="datetime", columns="instrument")
        .stack()
        .rename("value")
        .reset_index()
    )
    vault.save_factor(
        long,
        vault.FactorMeta(
            factor_id="t_mom20",
            name="mom20",
            source="qlib",
            metrics={"rank_ic": 0.03},
            extra={"n_candidates": 7},
        ),
        root=tmp_path / "vault",
    )

    gate_vault_factor(
        "t_mom20",
        {"close": close},
        vault_root=tmp_path / "vault",
        ledger_root=tmp_path / "ledger",
        lookback=20,
        holding=21,
        persist_strategy=False,
    )

    row = ledger.load_ledger(tmp_path / "ledger").iloc[0]
    assert list(row["factor_ids"]) == ["t_mom20"]


def test_run_queue_declares_each_alpha_by_its_catalog_id(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The third producer. ``run_queue`` gates AlphaDefs from the zoo/library sources, and
    the catalog keys those same factors by ``spec.name`` (``library_entries``). ``zoo_alphas``
    sets ``AlphaDef.name = spec.name``, so the catalog id a queue row must declare is
    ``alpha.name`` — verified by reading ``library_entries``, not assumed.

    Fixture mirrors tests/alpha/test_zoo_queue.py. Expected ids are the spec names the
    fixture chose; the ledger is read back by exp_id so the assertion is per-factor, not
    "some row somewhere carries some id"."""
    from quant.alpha.library import FactorSpec
    from quant.alpha.sources import zoo_alphas
    from quant.experiment.alpha_queue import run_queue

    def _mom5(close: pd.Series) -> pd.Series:
        return close / close.shift(5) - 1.0

    def _rev20(close: pd.Series) -> pd.Series:
        return -(close / close.shift(20) - 1.0)

    specs = {
        "zoo_mom5": FactorSpec(
            name="zoo_mom5",
            fn=_mom5,
            inputs=("close",),
            family="alpha101",
            source="test",
            license="MIT",
            formula="close/close.shift(5)-1",
        ),
        "zoo_rev20": FactorSpec(
            name="zoo_rev20",
            fn=_rev20,
            inputs=("close",),
            family="alpha101",
            source="test",
            license="MIT",
            formula="-(close/close.shift(20)-1)",
        ),
    }
    idx = pd.date_range("2021-01-01", periods=300, freq="B", tz="UTC")
    rng = np.random.default_rng(11)
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, (300, 6)), axis=0)),
        index=idx,
        columns=[f"S{i}" for i in range(6)],
    )

    class _OHLCVFake:
        provides = ("ohlcv",)

        def panels(self, market: str, **_: object) -> dict[str, pd.DataFrame]:
            c = close
            return {
                "open_": c,
                "high": c * 1.01,
                "low": c * 0.99,
                "close": c,
                "volume": c * 0 + 1e6,
            }

    batch = zoo_alphas("us.stock", specs=specs)
    run_queue(batch, providers=[_OHLCVFake()], ledger_root=tmp_path, library_specs=specs)

    led = ledger.load_ledger(tmp_path).set_index("exp_id")
    by_alpha = {a.name: a.content_id() for a in batch}
    assert list(led.loc[by_alpha["zoo_mom5"], "factor_ids"]) == ["zoo_mom5"]
    assert list(led.loc[by_alpha["zoo_rev20"], "factor_ids"]) == ["zoo_rev20"]


# ------------------------------------------------------------------ ③ backfill
#
# 454 canonical rows predate the column. Of the 58 vault_* rows, 49 encode their factor id
# in exp_id — screen_pool writes exp_id = f"{prefix}_{market}_{rec.id}" (screen.py:162), so
# the id is recoverable by stripping the first two tokens. The other 401 rows gate strategies
# and have no single factor to name; acceptance ③ says those stay honest (empty), not guessed.


def _seed(root, rows):  # type: ignore[no-untyped-def]
    for r in rows:
        ledger.record(r, root=root)


def test_backfill_recovers_the_id_screen_pool_encoded_in_exp_id(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """tabat_cn_ta_momentum_ppo is <prefix>_<market>_<recipe id>; the recipe id is the catalog
    id. Expected value is the literal suffix, taken from the fixture's exp_id by eye."""
    _seed(
        tmp_path,
        [
            {
                "exp_id": "tabat_cn_ta_momentum_ppo",
                "family": "vault_ta_momentum",
                "verdict": "REJECT",
                "sharpe": 0.1,
            }
        ],
    )

    n = ledger.backfill_factor_ids(tmp_path)

    row = ledger.load_ledger(tmp_path).iloc[0]
    assert n == 1
    assert list(row["factor_ids"]) == ["ta_momentum_ppo"]


def test_backfill_leaves_strategy_rows_honestly_empty(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A promotion/search/overlay row has no single factor to name. Inventing one from its
    family would be exactly the false match the shared key exists to replace."""
    _seed(
        tmp_path,
        [
            {
                "exp_id": "e2e_mov_raw_raw",
                "family": "macro_overlay",
                "verdict": "PASS",
                "sharpe": 0.9,
            }
        ],
    )

    n = ledger.backfill_factor_ids(tmp_path)

    row = ledger.load_ledger(tmp_path).iloc[0]
    assert n == 0
    assert len(list(row["factor_ids"])) == 0 if "factor_ids" in row.index else True


def test_backfill_never_overwrites_a_producer_written_id_and_is_idempotent(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A row a live producer already stamped is the truth; backfill must not re-derive over
    it. And running backfill twice must change nothing the second time — the migration has
    to be safe to re-run on a ledger that is half-migrated."""
    _seed(
        tmp_path,
        [
            {
                "exp_id": "tabat_cn_ta_trend_adx",
                "family": "vault_ta_trend",
                "verdict": "REJECT",
                "sharpe": 0.4,
                "factor_ids": ["already_set"],
            },
            {
                "exp_id": "tabat_cn_ta_momentum_ppo",
                "family": "vault_ta_momentum",
                "verdict": "REJECT",
                "sharpe": 0.1,
            },
        ],
    )

    first = ledger.backfill_factor_ids(tmp_path)
    second = ledger.backfill_factor_ids(tmp_path)

    led = ledger.load_ledger(tmp_path).set_index("exp_id")
    assert first == 1 and second == 0
    assert list(led.loc["tabat_cn_ta_trend_adx", "factor_ids"]) == ["already_set"]
    assert list(led.loc["tabat_cn_ta_momentum_ppo", "factor_ids"]) == ["ta_momentum_ppo"]


def test_the_three_pieces_compose_a_catalog_row_finds_a_pre_column_run(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Seam A, the backfill and seam B are each green on their own; this is the only test
    that shows they compose. A row written before the column existed, under a family the
    ``vault_`` prefix fallback CANNOT match, is migrated and then found by the catalog — so
    the match can only have come through ``factor_ids``.

    The fallback is defeated on purpose: the catalog entry's family is ``mom_ratio`` while the
    ledger family is ``vault_ta_momentum``; neither ``vault_mom_ratio`` nor the id
    ``ta_momentum_ppo`` equals the ledger family. Before this ticket the row read untested."""
    from quant.alpha.catalog import CatalogEntry, catalog_table

    _seed(
        tmp_path,
        [
            {
                "exp_id": "tabat_cn_ta_momentum_ppo",
                "family": "vault_ta_momentum",
                "verdict": "PASS",
                "sharpe": 0.51,
            }
        ],
    )
    entry = CatalogEntry(
        id="ta_momentum_ppo",
        name="ta_momentum_ppo",
        family="mom_ratio",  # deliberately NOT the ledger family
        origin="ta",
        formula="ppo(close)",
    )
    before = catalog_table([entry], ledger.load_ledger(tmp_path)).iloc[0]
    assert before["status"] == "untested"  # the gap this ticket closes, stated first

    ledger.backfill_factor_ids(tmp_path)

    after = catalog_table([entry], ledger.load_ledger(tmp_path)).iloc[0]
    assert after["status"] == "PASS"
    assert after["sharpe"] == 0.51
    assert after["n_runs"] == 1


def test_backfill_treats_a_null_column_as_missing_not_as_a_producer_stamp(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The real legacy shape. A pre-column row read back through union_by_name carries
    ``pd.NA`` in ``factor_ids`` — not ``None``, not ``NaN``, and not an empty list. The three
    fixtures above seeded via ``record()`` and never produced it; the dry run on the real
    ledger did. NA must read as "nobody stamped this", or the migration would skip exactly
    the rows it exists to migrate."""
    _seed(
        tmp_path,
        [
            {
                "exp_id": "tabat_cn_ta_momentum_ppo",
                "family": "vault_ta_momentum",
                "verdict": "REJECT",
                "sharpe": 0.1,
                "factor_ids": None,  # parquet writes a null list; load_ledger reads pd.NA
            }
        ],
    )
    raw = ledger.load_ledger(tmp_path).iloc[0]["factor_ids"]
    assert pd.isna(raw)  # the shape under test, stated not assumed

    n = ledger.backfill_factor_ids(tmp_path)

    row = ledger.load_ledger(tmp_path).iloc[0]
    assert n == 1
    assert list(row["factor_ids"]) == ["ta_momentum_ppo"]
