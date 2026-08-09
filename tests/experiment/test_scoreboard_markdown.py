"""quant.experiment.report.scoreboard_markdown — ledger SoT → docs scoreboard page.

Mirrors staged_alpha_report tests: pure function over a DataFrame, deterministic,
stack-segmented, never invents a second scoreboard API (calls ledger.scoreboard).
"""

from __future__ import annotations

import pandas as pd

from quant.experiment.report import scoreboard_markdown


def _ledger() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "exp_id": "mom_us",
                "family": "xs_momentum",
                "verdict": "REJECT",
                "sharpe": 0.34,
                "market": "us.stock",
                "stack": "alpha",
                "gate_deflated_sharpe": "fail",
                "n_trials": 12,
            },
            {
                "exp_id": "mvt_spx",
                "family": "macro_vol_target",
                "verdict": "PASS",
                "sharpe": 0.82,
                "market": "us.stock",
                "stack": "overlay",
                # overlay 的判决是比较性的,所以这一行必须说清自己站哪侧,否则记分板按
                # 「未申报」降级、不呈现它的成绩(qs-e1nu.23)。本测试考的是分段,不是 arm。
                "arm": "strategy",
                "gate_deflated_sharpe": "ok",
                "n_trials": 3,
            },
            {
                "exp_id": "book_multi",
                "family": "multi_asset",
                "verdict": "PASS",
                "sharpe": 1.01,
                "market": "multi",
                "stack": "book",
                "gate_deflated_sharpe": "ok",
                "n_trials": 5,
            },
        ]
    )


def test_scoreboard_markdown_segments_by_stack() -> None:
    md = scoreboard_markdown(_ledger(), generated_at="2026-07-20 00:00")
    assert "不要手改表体" in md
    assert "alpha · 预测 edge" in md
    assert "overlay · 风险覆盖" in md
    assert "book · 组合拼装" in md
    # overlay PASS must not be presented as the only headline without stack context
    assert md.index("alpha ·") < md.index("overlay ·") < md.index("book ·")
    assert "xs_momentum" in md
    assert "macro_vol_target" in md
    assert "+0.82" in md or "0.82" in md


def test_scoreboard_markdown_is_deterministic() -> None:
    led = _ledger()
    assert scoreboard_markdown(led) == scoreboard_markdown(led)


def test_empty_ledger_is_graceful() -> None:
    md = scoreboard_markdown(pd.DataFrame())
    assert "账本为空" in md
    assert "相关页面" in md


def test_banner_forbids_hand_edit() -> None:
    md = scoreboard_markdown(_ledger())
    assert "research/ledger" in md
    assert "scoreboard" in md
