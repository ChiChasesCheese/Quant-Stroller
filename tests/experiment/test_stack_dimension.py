"""策略栈(stack)维度 — ledger 把 alpha / overlay / book 三层分开记账、分开呈现。

事故驱动(2026-07-07):scoreboard 是一张平表,macro vol-target overlay 的 PASS(吃 beta+
风控抹平曲线)和横截面 alpha 的 PASS 同榜排序,看起来像"6 个 alpha 通过"——实际是 2-3 个
overlay 的重复别名。修法不是拆两个 ledger(会打碎 per-family 累计 DSR 记账),而是加一个
``stack`` 维度:每行实验声明自己在策略栈的哪一层,scoreboard 按层分组。

命名:字段叫 ``stack`` 而非 ``layer``——"layer" 在本仓已是数据分层(L0/L1/L2,
test_layer_discipline)的 canonical 词,一词两义正是这次混淆的根。见 CONTEXT.md / ADR-0001。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.experiment.harness import run_experiment
from quant.experiment.ledger import STACKS, infer_stack, scoreboard


def _panel(n: int = 800, cols: int = 6, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _mom(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    r = close.pct_change(20, fill_method=None)
    top = r.rank(axis=1, ascending=False) <= 2
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


# ---------------------------------------------------------------- infer_stack


def _cash(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Flat/no-position benchmark — the cheapest naked leg an overlay can be measured against."""
    close = bundle["close"]
    return pd.DataFrame(0.0, index=close.index, columns=close.columns)


def test_infer_stack_classifies_overlay_families() -> None:
    # 风险覆盖:vol-target / VRP 降险 / macro overlay(吃 beta + 抹平曲线,不主张选股 edge)
    for fam in (
        "macro_overlay",
        "macro_vol_target",
        "macro_vol_target_SPX",
        "mvt_mom",
        "vrp_timing",
    ):
        assert infer_stack(fam) == "overlay", fam


def test_infer_stack_classifies_book_families() -> None:
    # 组合层:多 sleeve 拼装(risk-parity / ERC / ensemble)
    for fam in ("risk_parity", "erc_book", "multi_asset_book", "ensemble_ls"):
        assert infer_stack(fam) == "book", fam


def test_infer_stack_defaults_to_alpha() -> None:
    # 选股/择时信号是默认层——包括单资产择时(它主张 edge,和 overlay 不同)
    for fam in (
        "aq_pead_guidance",
        "vault_upside_vol",
        "a26_momentum_12_1",
        "high52w_timing",
        "fx_value_full",
    ):
        assert infer_stack(fam) == "alpha", fam


# ------------------------------------------------------------- run_experiment


def test_run_experiment_records_explicit_stack(tmp_path) -> None:  # type: ignore[no-untyped-def]
    run_experiment(
        _mom,
        {"close": _panel()},
        family="my_vol_overlay",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
        stack="overlay",
        # qs-armc: an overlay must name the naked leg it improves on. This test only cares that
        # the `stack` column is recorded, so the cheapest honest benchmark will do.
        benchmark=_cash,
        exp_id="stack_explicit",
    )
    row = pd.read_parquet(tmp_path / "stack_explicit.parquet").iloc[0]
    assert row["stack"] == "overlay"


def test_run_experiment_infers_stack_from_family(tmp_path) -> None:  # type: ignore[no-untyped-def]
    run_experiment(
        _mom,
        {"close": _panel()},
        family="macro_vol_target_spx",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
        benchmark=_cash,  # qs-armc: inferred overlay stack still owes a benchmark
        exp_id="stack_inferred",
    )
    row = pd.read_parquet(tmp_path / "stack_inferred.parquet").iloc[0]
    assert row["stack"] == "overlay"


def test_run_experiment_rejects_unknown_stack(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError, match="stack"):
        run_experiment(
            _mom,
            {"close": _panel()},
            family="mom",
            lookback=20,
            holding=5,
            n_trials=3,
            ledger_root=tmp_path,
            stack="mezzanine",  # not a stack
        )


# ---------------------------------------------------------------- scoreboard


def _ledger_row(family: str, sharpe: float, **extra: object) -> dict[str, object]:
    return {
        "exp_id": f"e_{family}",
        "family": family,
        "verdict": "PASS",
        "sharpe": sharpe,
        "lookback": 20,
        "holding": 5,
        "n_trials": 1,
        "gate_data_quality": "ok",
        "gate_truncation_invariance": "ok",
        "gate_deflated_sharpe": "ok",
        "gate_crowding": "ok",
        **extra,
    }


def test_scoreboard_separates_stacks_legacy_rows_inferred() -> None:
    # 混合 ledger:一行带 stack 列(新),两行没有(legacy)→ 全部落对层,且 alpha 组排在
    # overlay/book 前——overlay 的 0.9 不得再压在 alpha 的 0.5 头上冒充最强结果。
    df = pd.DataFrame(
        [
            _ledger_row("aq_pead_guidance", 0.52),  # legacy, no stack col -> alpha
            _ledger_row("macro_vol_target_spx", 0.90),  # legacy -> overlay
            _ledger_row("risk_parity", 0.77, stack="book"),  # new row, explicit
        ]
    )
    sb = scoreboard(df)
    assert "stack" in sb.columns
    by = dict(zip(sb["family"], sb["stack"], strict=True))
    assert by == {
        "aq_pead_guidance": "alpha",
        "macro_vol_target_spx": "overlay",
        "risk_parity": "book",
    }
    # 分组次序:alpha 先,overlay/book 在后(按 STACKS 顺序),组内仍按 sharpe 降序
    assert list(sb["stack"]) == sorted(sb["stack"], key=list(STACKS).index)
    assert sb["family"].iloc[0] == "aq_pead_guidance"
