"""物化因子目录快照:写 research/catalog/{entries.csv,meta.json}(数据区,可直推 main)。

只在装齐 `alphas` extra 的主机上跑(本机开发环境 / CI 的 quality job,两者都已 `uv sync
--extra alphas`)才能拿到全量九源实体(ta_cn/ta/tsfresh 需要该 extra)。文档站构建
(`uv run --extra docs mkdocs build`)和某些 web 部署主机没有这个 extra——它们读这份
持久化快照(见 `quant.alpha.catalog.load_or_build_entries_table`),不必自己装 alphas
也能看到全量实体。**判决(status/sharpe)不在快照里**——ledger 每天有新判决入账,由
读者每次现读 committed ledger 现 join,永不过期。

用法:uv run python research/export_catalog.py
"""

from __future__ import annotations

from pathlib import Path

from quant.alpha.catalog import export_catalog

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    research = ROOT / "research"
    seeds = [
        research / "alpha2026_candidates.json",
        *sorted(research.glob("alpha_seeds_*.json")),
    ]
    out = export_catalog(
        research / "catalog",
        candidates_path=seeds,
        qlib_path=research / "qlib_expressions.json",
        vault_root=research / "vault",
    )
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
