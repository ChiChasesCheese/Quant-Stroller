"""Shadow 差分 driver:VectorEngine(手写)vs VectorbtEngine(库)在通用 fixture 上的差分对比。

冻结收据 JSON + 自包含 HTML 结果图(gap 热力图)。这是"诚实机器交叉验证自己"的落地:
分歧处 = 发现。需要 `[vectorbt]` extra;缺失时退化为 vector-only(无交叉验证,仅自洽)。

    PYTHONPATH=src python research/shadow_differential_compare.py
"""

from __future__ import annotations

import json
from pathlib import Path

from quant.backtest.differential import DiffReport, differential_compare
from quant.backtest.engine import SimEngine, VectorEngine
from quant.backtest.fixtures import universal_fixtures

HERE = Path(__file__).resolve().parent
FEE_BPS = 10.0
# 实质分歧阈值:两个独立实现在浮点/年化/撮合细节上必有 ~1e-3 级噪声(实测干净数据上
# sortino gap ≤ 8e-3),不是发现;1e-2(1%)之上才算"引擎实质分歧,需根因"。差分测试
# 的标准做法 = 容差设在实现噪声地板之上,把真发现从 float 抖动里择出来。
TOL = 1e-2


def build_engines() -> dict[str, SimEngine]:
    engines: dict[str, SimEngine] = {"vector": VectorEngine(fee_bps=FEE_BPS)}
    try:
        import vectorbt  # noqa: F401

        from quant.backtest.vectorbt_engine import VectorbtEngine

        engines["vectorbt"] = VectorbtEngine(fee_bps=FEE_BPS)
    except ImportError:
        print("WARNING: vectorbt 缺失 — 仅跑 vector(无交叉验证)。装 `uv sync --extra vectorbt`。")
    return engines


def main() -> DiffReport:
    engines = build_engines()
    rep = differential_compare(engines, universal_fixtures(), tol=TOL)
    (HERE / "shadow_differential_compare.json").write_text(json.dumps(rep.to_dict(), indent=2))
    _write_html(rep)

    print(f"engines={rep.engines}  fixtures={rep.n_total}  agree={rep.n_agree}/{rep.n_total}")
    for f in rep.divergences():
        w = f.worst()
        assert w is not None
        print(
            f"  DIVERGE {f.fixture} {f.dims}: worst={w.metric} gap={w.max_abs_gap:.4g} {w.values}"
        )
    if len(rep.engines) < 2:
        print("(单引擎 = 无差分基准;装 vectorbt 后重跑才是真交叉验证)")
    return rep


# ----------------------------- dataviz(自包含 SVG gap 热力图,深浅色兼容)-----------------------------

_CSS = """
:root{--bg:#f7f7f5;--panel:#fff;--ink:#1a1a1a;--muted:#5c5c5c;--line:#e2e2dd;
--ok:#15803d;--warn:#b91c1c;--serif:Georgia,serif;--sans:'Segoe UI',system-ui,sans-serif}
@media (prefers-color-scheme:dark){:root{--bg:#131315;--panel:#1c1c1f;--ink:#ececec;
--muted:#a0a0a5;--line:#2e2e33;--ok:#4ade80;--warn:#f87171}}
:root[data-theme=light]{--bg:#f7f7f5;--panel:#fff;--ink:#1a1a1a;--muted:#5c5c5c;--line:#e2e2dd;--ok:#15803d;--warn:#b91c1c}
:root[data-theme=dark]{--bg:#131315;--panel:#1c1c1f;--ink:#ececec;--muted:#a0a0a5;--line:#2e2e33;--ok:#4ade80;--warn:#f87171}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--sans);line-height:1.5;padding:30px 20px 50px}
.wrap{max-width:860px;margin:0 auto}h1{font-family:var(--serif);font-size:23px;margin:0 0 4px}
.sub{color:var(--muted);font-size:13px;margin:0 0 22px}
.kpis{display:flex;gap:26px;margin:0 0 22px;flex-wrap:wrap}
.kpi .n{font-family:ui-monospace,Menlo,monospace;font-size:22px;font-weight:700}
.kpi .l{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.05em}
table{border-collapse:collapse;width:100%;font-size:12.5px}
th,td{border:1px solid var(--line);padding:6px 9px;text-align:center}
th{color:var(--muted);font-weight:600}td.fx{text-align:left;white-space:nowrap}
.dim{color:var(--muted);font-size:11px}
.cell{font-family:ui-monospace,Menlo,monospace}
.agree{color:var(--ok)}.diverge{color:var(--warn);font-weight:700}
.note{color:var(--muted);font-size:12px;margin-top:16px}
"""


def _write_html(rep: DiffReport) -> None:
    metrics = ["total_return", "cagr", "sharpe", "sortino", "max_drawdown", "calmar"]
    engines_line = " vs ".join(rep.engines)
    head = "".join(f"<th>{m}</th>" for m in metrics)
    rows = ""
    for f in rep.fixtures:
        gaps = {m.metric: m for m in f.metric_diffs}
        cells = ""
        for m in metrics:
            md = gaps.get(m)
            if md is None:
                cells += '<td class="cell">-</td>'
                continue
            cls = "agree" if md.within_tol else "diverge"
            cells += f'<td class="cell {cls}">{md.max_abs_gap:.2e}</td>'
        dims = " ".join(f.dims)
        rows += f'<tr><td class="fx">{f.fixture}<div class="dim">{dims}</div></td>{cells}</tr>'

    single = len(rep.engines) < 2
    banner = (
        '<p class="note">⚠ 单引擎运行 —— 无交叉验证基准。装 <code>uv sync --extra vectorbt</code> 后重跑,才是 vector vs vectorbt 的真差分。</p>'
        if single
        else '<p class="note">绿 = 容差内一致(手写引擎与库对上);红 = 分歧(gap &gt; 容差,即发现——去根因,别抹平)。gap = 跨引擎 max-min。</p>'
    )
    html = f"""<style>{_CSS}</style>
<div class="wrap">
  <h1>Shadow 差分:{engines_line}</h1>
  <p class="sub">同一信号过多个引擎,比 6 个 scale-invariant 指标。分歧处 = 发现,不是噪音。fee={FEE_BPS:.0f}bps · tol={TOL:g}</p>
  <div class="kpis">
    <div class="kpi"><div class="n">{rep.n_agree}/{rep.n_total}</div><div class="l">fixture 一致</div></div>
    <div class="kpi"><div class="n">{len(rep.engines)}</div><div class="l">引擎</div></div>
    <div class="kpi"><div class="n">{len(rep.divergences())}</div><div class="l">分歧 fixture</div></div>
  </div>
  <table><thead><tr><th style="text-align:left">fixture / 维度</th>{head}</tr></thead>
  <tbody>{rows}</tbody></table>
  {banner}
</div>"""
    (HERE / "shadow_differential_result.html").write_text(html)


if __name__ == "__main__":
    main()
