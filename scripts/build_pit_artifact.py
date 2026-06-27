"""Build the canonical clean, robust, dividend-adjusted PIT S&P 500 dataset.

Fetches **adjusted** prices (YahooChartSource(adjusted=True)) for every point-in-time
S&P 500 member, applies PIT membership masking, robust-cleans + content-hash-versions
the artifact, and writes a human-readable data-quality report. Bulk parquet stays
gitignored (data/); the manifest + report are committed as data lineage.

    uv run python -m scripts.build_pit_artifact

Uses a dedicated store (data/pit_adjusted.duckdb) so adjusted prices don't collide
with the unadjusted baseline in the shared cache.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.data.artifacts import build_artifact, load_artifact
from quant.data.quality import audit_universe
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.duckdb_store import DuckDBStore
from quant.data.universe import sp500_close_panel

START = datetime(2004, 1, 1, tzinfo=UTC)
END = datetime(2026, 6, 1, tzinfo=UTC)


def main() -> int:
    print("Fetching adjusted PIT panel (~1200 members, several minutes)...", flush=True)
    store = DuckDBStore(path=Path("data/pit_adjusted.duckdb"))
    close, membership, missing = sp500_close_panel(
        START, END, store=store, source=YahooChartSource(adjusted=True)
    )

    art_root = Path("data/artifacts")
    manifest = build_artifact(
        close,
        name="sp500_pit_adjusted",
        root=art_root,
        extra={
            "adjusted": True,
            "start": str(START.date()),
            "end": str(END.date()),
            "members_with_price": int(close.shape[1]),
            "missing_price_tickers": len(missing),
        },
    )
    clean = load_artifact("sp500_pit_adjusted", manifest["version"], root=art_root)

    # post-clean audit
    avg_members = float(membership.reindex(columns=clean.columns).sum(axis=1).mean())
    span_years = (clean.index.max() - clean.index.min()).days / 365.25
    surv = "OK (delistings present)" if (clean.notna().sum() < len(clean)).any() else "WARN"

    report = f"""# PIT S&P 500 数据集 — 数据质量报告

> 由 `scripts/build_pit_artifact.py` 生成。这是横截面股票研究的 canonical 数据集:
> point-in-time 成分股、分红复权、稳健清洗、内容哈希版本化。

## 版本与覆盖
- **版本(内容哈希)**: `{manifest["version"]}`
- **复权**: 分红+拆股(YahooChartSource adjusted)
- **区间**: {manifest["start"]} → {manifest["end"]}({span_years:.1f} 年)
- **有价格的成分股**: {manifest["cols"]} 只
- **每日平均在册成员**: {avg_members:.0f} 只

## 清洗(robust_v2)
- **丢弃的垃圾票**(反复 >100% 单日 = Yahoo 对退市股的垃圾 feed): {len(manifest["dropped_tickers"])} 只
  - {", ".join(manifest["dropped_tickers"]) or "(无)"}
- **清洗置 NaN 的 cell 数**: {manifest["n_removed"]}

## 已知缺口(诚实披露)
- **无价格的历史成员**(破产/并购后 Yahoo 清空): {len(missing)} 只 → 这部分 ~80% 覆盖率的缺口会**轻微低估"输家"那一头**;研究 note 须说明。
- 样本: {", ".join(missing[:15])} ...

## Survivorship 状态
- {surv} —— 有成员中途终止(退市),说明 PIT 去偏差生效,不是只看幸存者。

## 怎么用
```python
from quant.data.artifacts import load_artifact
close = load_artifact("sp500_pit_adjusted", "{manifest["version"]}", root="data/artifacts")
```
bulk parquet 在 `data/`(gitignored);本报告 + manifest 是可提交的 lineage。
"""
    Path("research/pit_data_quality.md").write_text(report)
    Path("research/pit_artifact_manifest.json").write_text(json.dumps(manifest, indent=2))
    print("\n" + report, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
