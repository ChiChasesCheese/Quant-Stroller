import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { scoreboardQueryOptions } from "../../api/client";
import { DataTable } from "../../components/DataTable";
import { MarkdownView } from "../../components/MarkdownView";
import { MultiSelect } from "../../components/MultiSelect";
import { TimeSeriesChart } from "../../components/TimeSeriesChart";

// Sort order + heading copy for the three strategy-stack levels (CONTEXT.md / ADR-0001):
// alpha claims predictive edge, overlay claims a risk-overlay benefit over a naked
// benchmark (PASS != alpha), book claims portfolio-assembly quality. Rows are NEVER
// merged across stacks into one pass count — each gets its own headed table below.
const STACK_HEADINGS: Record<string, string> = {
  alpha: "alpha (预测 edge)",
  overlay: "overlay (风险覆盖 · PASS≠alpha,对裸 benchmark 读)",
  book: "book (组合)",
};
const STACK_ORDER = ["alpha", "overlay", "book"] as const;

type Row = (string | number | boolean | null)[];

function groupByStack(columns: string[], rows: Row[]): Record<string, Row[]> {
  const stackIdx = columns.indexOf("stack");
  const groups: Record<string, Row[]> = {};
  if (stackIdx === -1) return groups;
  for (const row of rows) {
    const stack = String(row[stackIdx]);
    groups[stack] ??= [];
    groups[stack].push(row);
  }
  return groups;
}

export function ScoreboardPage() {
  const { data, isLoading, isError } = useQuery(scoreboardQueryOptions());
  const [curveKeys, setCurveKeys] = useState<string[] | null>(null);

  const groups = data ? groupByStack(data.scoreboard.columns, data.scoreboard.rows) : {};
  const hasScoreboard = data ? data.scoreboard.rows.length > 0 : false;
  const hasVault = data
    ? data.vault_factors.rows.length > 0 || data.vault_strategies.rows.length > 0
    : false;
  const curveSeries = data ? Object.keys(data.vault_curves.series) : [];
  const selectedCurves = curveKeys ?? curveSeries;

  return (
    <div>
      <h1 style={{ fontSize: 20 }}>研究记分板</h1>

      {isLoading && <p>加载中…(committed 账本,离线)</p>}
      {isError && <p style={{ color: "#dc2626" }}>请求失败。后端起了吗?</p>}

      {data && (
        <>
          {!hasScoreboard && <p style={{ color: "#6b7280" }}>账本为空 —— 尚未产出任何判决。</p>}

          {STACK_ORDER.filter((s) => groups[s]?.length).map((stack) => (
            <section key={stack} style={{ marginTop: 24 }}>
              <h3>
                {STACK_HEADINGS[stack]} ({groups[stack].length})
              </h3>
              <DataTable columns={data.scoreboard.columns} rows={groups[stack]} />
            </section>
          ))}

          <p style={{ color: "#6b7280", fontSize: 13, marginTop: 12 }}>
            families = {data.counts.families} · runs = {data.counts.runs} · passes ={" "}
            {data.counts.passes}(全栈汇总,非 alpha 专属)
          </p>

          <details style={{ marginTop: 24 }}>
            <summary>分阶段研究报告(staged alpha report)</summary>
            <MarkdownView markdown={data.staged_report_md} />
          </details>

          <section style={{ marginTop: 24 }}>
            <h3>Vault · 已入库因子</h3>
            {data.vault_factors.rows.length === 0 ? (
              <p style={{ color: "#6b7280" }}>暂无 vault 因子。</p>
            ) : (
              <DataTable columns={data.vault_factors.columns} rows={data.vault_factors.rows} />
            )}

            <h3 style={{ marginTop: 16 }}>Vault · 已入库策略</h3>
            {data.vault_strategies.rows.length === 0 ? (
              <p style={{ color: "#6b7280" }}>暂无 vault 策略。</p>
            ) : (
              <DataTable
                columns={data.vault_strategies.columns}
                rows={data.vault_strategies.rows}
              />
            )}

            {!hasVault && curveSeries.length === 0 && (
              <p style={{ color: "#6b7280" }}>暂无 vault 内容。</p>
            )}

            {curveSeries.length > 0 && (
              <>
                <MultiSelect
                  label="策略净值曲线"
                  options={curveSeries}
                  selected={selectedCurves}
                  onChange={setCurveKeys}
                />
                <TimeSeriesChart
                  frame={{
                    index: data.vault_curves.index,
                    series: Object.fromEntries(
                      Object.entries(data.vault_curves.series).filter(([k]) =>
                        selectedCurves.includes(k),
                      ),
                    ),
                  }}
                />
              </>
            )}
          </section>
        </>
      )}
    </div>
  );
}
