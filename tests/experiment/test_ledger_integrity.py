"""CI 硬闸:committed research/ledger 的完整性校验(schema/取值/可加载性)。

这是「策略相关改动必须诚实入账」这条纪律真正能被 CI 强制的地方——不是逼每个 PR 都
新增一行 ledger(见 scripts/check_strategy_ledger.py 的软提醒,那条因为代码改动和
实跑经常分属不同 PR/不同主机(fornax),做成硬闸假阳性太高),而是保证**任何存在的
ledger 行都是可信的**:字段齐全、verdict 合法、Sharpe 有限、无法被手工伪造出一行
"REJECT/PASS + 好看的 Sharpe" 却绕过真实闸门计算。这张测试跑在既有 CI 的
pytest 全量套件里,PR 一旦引入损坏/伪造的 ledger parquet 就地挂红。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.ledger import CHARGE_ONLY_COLUMN, load_ledger

_REPO = Path(__file__).resolve().parents[2]
# qs-ldg / ADR-0009: the canonical ledger now lives OUTSIDE the worktree, so what a fresh CI
# checkout can audit is the git-tracked derived snapshot (the legacy per-run directory stays
# the fallback for checkouts predating the migration). The discipline is unchanged — every
# row that reaches the repo must be well-formed and un-forgeable — it just reads the mirror
# the repo actually carries. Deliberately NOT LedgerRoot.canonical(): that is the developer's
# machine-local history, which CI must never depend on.
_SNAPSHOT = _REPO / "research" / "ledger_snapshot.parquet"
_LEGACY = _REPO / "research" / "ledger"


def _ledger() -> pd.DataFrame:
    return load_ledger(_SNAPSHOT if _SNAPSHOT.exists() else _LEGACY)


def test_ledger_loads_without_error() -> None:
    """任何一个 parquet 文件损坏/schema 冲突到 duckdb 读不出来,这里就先炸。"""
    df = _ledger()
    assert not df.empty


def test_ledger_required_columns_present() -> None:
    df = _ledger()
    required = {"exp_id", "family", "verdict", "sharpe"}
    assert required <= set(df.columns)


def test_ledger_verdict_is_pass_or_reject() -> None:
    df = _ledger()
    assert set(df["verdict"].dropna().unique()) <= {"PASS", "REJECT"}


def _charge_only(df: pd.DataFrame) -> pd.Series:
    if CHARGE_ONLY_COLUMN not in df.columns:
        return pd.Series(False, index=df.index)
    return df[CHARGE_ONLY_COLUMN].map(lambda v: bool(v) if pd.notna(v) else False)


def test_ledger_sharpe_is_finite() -> None:
    df = _ledger()
    # qs-2ytu.17: charge-only rows record a lost search's trial count and nothing else. They are
    # the ONLY rows allowed a NaN Sharpe, and the next test checks they can't claim a result.
    df = df[~_charge_only(df)]
    sharpe = pd.to_numeric(df["sharpe"], errors="coerce")
    assert sharpe.notna().all(), "sharpe 不许 NaN —— 判决必须来自真实计算"
    assert np.isfinite(sharpe.to_numpy()).all(), "sharpe 不许 inf"


def test_charge_only_rows_are_reject_metric_free_and_sourced() -> None:
    """A charge-only row can only raise a charge. It may not carry a verdict a person would act
    on, a Sharpe, or an unexplained count."""
    df = _ledger()
    rows = df[_charge_only(df)]
    if rows.empty:
        return
    assert (rows["verdict"] == "REJECT").all(), "charge-only rows must be REJECT"
    assert pd.to_numeric(rows["sharpe"], errors="coerce").isna().all(), "no Sharpe on charge-only"
    assert (pd.to_numeric(rows["n_trials"], errors="coerce") >= 1).all()
    for col in ("charge_provenance", "source_script"):
        assert rows[col].map(lambda v: isinstance(v, str) and v.strip() != "").all(), col


def test_ledger_exp_id_and_family_never_null() -> None:
    df = _ledger()
    assert df["exp_id"].notna().all()
    assert df["family"].notna().all()


def test_ledger_exp_id_unique() -> None:
    """存储层用 exp_id 做文件名(一 id 一文件),这条测试钉死这个不变量——万一
    ledger.record() 以后被改成允许追加多行,这里会先炸提醒重新审视本测试。"""
    df = _ledger()
    assert df["exp_id"].is_unique
