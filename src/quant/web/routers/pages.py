"""研究结论 (findings) + 更新日志 (changelog) endpoints.

Findings is a hardcoded 8-row table copied verbatim from the Streamlit ``tab_findings``
block (``src/quant/app/dashboard.py``) — these are honest, already-gated research
verdicts (purged/embargo OOS, net of cost), not a live query. Changelog reads the
committed ``docs/changelog.md`` (single source of truth for capability/infra history);
absent file degrades to an empty, ``present=False`` body — never a 500.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from fastapi import APIRouter

from quant.web.schemas import ChangelogResponse, FindingsResponse, Table
from quant.web.serialize import frame_to_table

router = APIRouter()

# repo root = src/quant/web/routers/pages.py -> parents[4]
_CHANGELOG_PATH = Path(__file__).resolve().parents[4] / "docs" / "changelog.md"

_NOTES_MD = (
    "延伸阅读:文档站 **深入理解 quant > 因子、风险,与只押特异赌注**、"
    "**架构剖析 > Citadel 风险层接缝**;端到端:`research/citadel_pipeline_demo.py`、"
    "`research/maker_taker_costwall.py`;CLI:`quant factor-report` / `quant scoreboard`。"
)


def _findings_frame() -> pd.DataFrame:
    return pd.DataFrame(
        [
            (
                "跨截面动量 L/S",
                "US/A股/crypto 全被套利掉",
                "REJECT(DSR)",
                "US 0.04 / CN-LS 0.52 但不可做空 / crypto 0.21",
            ),
            (
                "剥头皮的核心差异",
                "活不活全看站在价差哪一边",
                "已量化",
                "同一信号 maker +0.30 → taker -0.39;盈亏平衡 1.30bps",
            ),
            (
                "TSMOM + vol-target",
                "唯一稳健的是 sizing 而非选股",
                "可用",
                "crypto maxDD -55% → -20%",
            ),
            (
                "A股 zz1000 微盘月频 sleeve",
                "两闸 confirmed",
                "CONFIRMED",
                "超额 1.39 @10bps;中大盘 2017 后死",
            ),
            (
                "宏观状态",
                "跨市场波动率定律,非收益择时",
                "用于 sizing",
                "VRP>0 是唯一能用的降险 overlay",
            ),
            ("因子中性化 (F1)", "把因子赌注精确抠掉", "机器已验证", "中性化后 factor share ≈ 0%"),
            ("瞬态因子 (F5)", "大盘残差里仍有共同驱动", "已探测", "OOS 解释 46% vs 基准 1.1%"),
            ("日内 per-minute", "样本饥饿 + 成本墙", "REJECT", "别做 per-minute;1m 数据栈已就绪"),
        ],
        columns=["方向", "结论", "状态", "关键数字"],
    )


@router.get("/findings", response_model=FindingsResponse)
def findings_report() -> FindingsResponse:
    """The 8 static honest-findings rows + the trailing reading-list note, verbatim."""
    return FindingsResponse(
        table=Table.model_validate(frame_to_table(_findings_frame())),
        notes_md=_NOTES_MD,
    )


@router.get("/changelog", response_model=ChangelogResponse)
def changelog_report() -> ChangelogResponse:
    """The committed ``docs/changelog.md``, verbatim; absent file -> empty, present=False."""
    if not _CHANGELOG_PATH.is_file():
        return ChangelogResponse(markdown="", present=False)
    return ChangelogResponse(markdown=_CHANGELOG_PATH.read_text(encoding="utf-8"), present=True)
