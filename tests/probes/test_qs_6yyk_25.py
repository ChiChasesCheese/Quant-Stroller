"""ledger 行加 source_script 列,让 script↔判决的关联不再只靠 exp_id/family 字面量反查
(qs-6yyk.25,收缩 epic qs-6yyk)。

现状(审计 R5/R6,executed):``research/ledger_snapshot.parquet`` 68 列里没有任何一列记录
「这行是哪个脚本产出的」——反查全靠 ``exp_id``/``family`` 字面量在 ``research/**/*.py`` 里
grep,本次审计的 33 个脚本仅靠这条脆弱链路才保住 attribution。``quant.experiment.harness.
run_experiment`` 是每一次回测的强制卡口(见其模块 docstring),理应在这里把调用方脚本自动
落进 ledger 行 —— 不需要任何调用方手写。

这是 task 票的收尾探针,不是 bug 探针:同一 PR 内先红后绿,所以**不带** xfail 标记 ——
它的角色是永久回归守卫(往后谁把 ``source_script`` 从 ledger_row 里删掉,这里会立刻红)。

阳性对照钉住两件事:``record`` 本身仍可 import/可调用(探针测的是 harness 的写入行为,不是
拼写);``tests/experiment/test_ledger_integrity`` 的既有断言在加了新列之后原样成立
(schema-tolerant 的改动不能悄悄破坏既有硬闸)。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

_REPO = Path(__file__).resolve().parents[2]
_MIRROR = _REPO / "research" / "ledger_snapshot.parquet"


def _panel(n: int = 60, cols: int = 4, seed: int = 11) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0002, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _equal_weight(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    return pd.DataFrame(1.0 / c.shape[1], index=c.index, columns=c.columns)


def test_a_run_through_run_experiment_records_source_script(tmp_path: Path) -> None:
    """产出的 ledger 行必须带 source_script 键 —— 调用方一个字都不用写。"""
    from quant.experiment.harness import run_experiment

    run_experiment(
        _equal_weight,
        {"close": _panel()},
        family="qs_6yyk_25_probe",
        lookback=5,
        holding=1,
        n_trials=1,
        ledger_root=tmp_path,
        exp_id="probe_run",
        use_ledger_trials=False,
    )
    row = pd.read_parquet(tmp_path / "probe_run.parquet").iloc[0]
    assert "source_script" in row.index, (
        "run_experiment 的 ledger 行没有 source_script 列 —— script↔判决的关联"
        "仍然只能靠 exp_id/family 字面量反查"
    )


def test_the_committed_mirror_carries_the_column() -> None:
    """回填后的 committed mirror(``research/ledger_snapshot.parquet``)必须带这一列 ——
    不只是新代码路径会写,存量 459 行也要能读到(哪怕值是 None)。"""
    if not _MIRROR.is_file():  # a checkout without the research zone
        return
    df = pd.read_parquet(_MIRROR)
    assert "source_script" in df.columns


def test_record_is_still_importable_and_callable_positive_control() -> None:
    """阳性对照:探针测的是 harness 的写入行为,不是把 quant.experiment.ledger 拼错了。"""
    from quant.experiment.ledger import record

    assert callable(record)


def test_ledger_integrity_assertions_still_hold_on_the_mirror_positive_control() -> None:
    """阳性对照:新增列是 schema-tolerant 的 —— test_ledger_integrity 的既有断言(必需列/
    verdict 取值/sharpe 有限/exp_id 与 family 非空)在这之后原样成立,不是被新增列意外破坏。"""
    from tests.experiment.test_ledger_integrity import (
        test_ledger_exp_id_and_family_never_null,
        test_ledger_exp_id_unique,
        test_ledger_loads_without_error,
        test_ledger_required_columns_present,
        test_ledger_sharpe_is_finite,
        test_ledger_verdict_is_pass_or_reject,
    )

    if not _MIRROR.is_file():
        return
    test_ledger_loads_without_error()
    test_ledger_required_columns_present()
    test_ledger_verdict_is_pass_or_reject()
    test_ledger_sharpe_is_finite()
    test_ledger_exp_id_and_family_never_null()
    test_ledger_exp_id_unique()
