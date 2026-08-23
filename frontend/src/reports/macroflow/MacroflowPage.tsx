import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import {
  macroflowLatestQueryOptions,
  macroflowPanelQueryOptions,
  macroflowStateQueryOptions,
} from "../../api/client";
import { MultiSelect } from "../../components/MultiSelect";
import { TimeSeriesChart } from "../../components/TimeSeriesChart";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";
import { FlowState } from "./FlowState";

const DEFAULT_FEATURES = [
  "netliq_chg_63",
  "gm2_chg_252",
  "credit_z",
  "move_z",
  "dxy_chg_21",
  "stable_chg_90",
];

/** The one target that is not a return: the macro-volatility law, kept as the pipeline control. */
const CONTROL_TARGET = "spx_fwd_rv";

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const SECTION_TITLE = "text-sm font-semibold text-stripe-slate";

function num(v: unknown, nd = 3): string {
  if (v === null || v === undefined || typeof v !== "number" || Number.isNaN(v)) return "—";
  return v >= 0 ? `+${v.toFixed(nd)}` : v.toFixed(nd);
}

export function MacroflowPage() {
  const [selected, setSelected] = useState<string[]>(DEFAULT_FEATURES);
  const panelQ = useQuery(macroflowPanelQueryOptions({ features: selected }));
  const latestQ = useQuery(macroflowLatestQueryOptions());
  const stateQ = useQuery(macroflowStateQueryOptions());

  const groups = panelQ.data?.groups ?? {};
  const allFeatures = Object.values(groups).flat();
  const featureCount = allFeatures.length || DEFAULT_FEATURES.length;
  const latest = latestQ.data;

  return (
    <div className="space-y-6">
      {stateQ.data && <FlowState state={stateQ.data} />}

      <Card className={SECTION_CARD}>
        <CardContent>
          {/* 28 features as an always-open checkbox list buried the chart a full screen down,
              so the picker is a collapsed disclosure with the selection count in the summary. */}
          <details data-testid="feature-picker">
            <summary className="cursor-pointer text-sm text-stripe-slate">
              特征{" "}
              <span className="text-xs text-stripe-gray">{`已选 ${selected.length} / ${featureCount}`}</span>
            </summary>
            <div className="mt-3">
              <MultiSelect
                label="特征"
                options={allFeatures.length ? allFeatures : DEFAULT_FEATURES}
                selected={selected}
                onChange={setSelected}
              />
            </div>
          </details>
        </CardContent>
      </Card>

      {panelQ.isLoading && (
        <p className="text-sm text-stripe-gray">计算中…(committed 宏观基线,离线)</p>
      )}
      {panelQ.isError && <p className="text-sm text-destructive">请求失败。后端起了吗?</p>}

      {panelQ.data &&
        (Object.keys(panelQ.data.panel.series).length === 0 ? (
          <p className="text-sm text-stripe-gray">选择至少一个特征以查看图表。</p>
        ) : (
          <Card className={SECTION_CARD}>
            <CardHeader>
              <CardTitle className={SECTION_TITLE}>流动性特征</CardTitle>
            </CardHeader>
            <CardContent>
              <TimeSeriesChart frame={panelQ.data.panel} />
            </CardContent>
          </Card>
        ))}

      {latest && latest.run_id === null && (
        <p className="text-sm text-stripe-gray">
          尚未发布模型快照 —— 先跑 <code>quant macroflow train</code>。
        </p>
      )}

      {latest?.run_id && (
        <>
          <Card className={SECTION_CARD}>
            <CardHeader>
              <CardTitle className={SECTION_TITLE}>样本外指标 (模型 × 目标)</CardTitle>
            </CardHeader>
            <CardContent>
              <p className="mb-3 text-xs text-stripe-gray">
                run <code>{latest.run_id}</code> · 滚动年块 OOS · n_trials = {latest.n_trials} ·
                灰底行 = 波动率对照目标
              </p>
              <p className="mb-3 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                <strong>判决:收益侧全 REJECT。</strong>七个可交易目标的样本外 R² 全为负,闸门 e2e
                12/12 未过且每条择时腿都跑输自己的买入持有。唯一稳的是波动率对照
                <code>spx_fwd_rv</code>。这张表留在这里是<strong>为了不让人再试一次</strong>,
                不是当作可用信号 —— 页面的可用部分是上面的「资金现状」与「已实现流向」。
              </p>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-stripe-gray">
                      <th className="py-1 pr-3">模型</th>
                      <th className="py-1 pr-3">目标</th>
                      <th className="py-1 pr-3 text-right">n</th>
                      <th className="py-1 pr-3 text-right">年数</th>
                      <th className="py-1 pr-3 text-right">R² OOS</th>
                      <th className="py-1 pr-3 text-right">IC</th>
                      <th className="py-1 pr-3 text-right">IC 非重叠</th>
                      <th className="py-1 pr-3 text-right">命中率</th>
                      <th className="py-1 text-right">IC&gt;0 年占比</th>
                    </tr>
                  </thead>
                  <tbody>
                    {latest.metrics.map((m) => {
                      const model = String(m.model);
                      const target = String(m.target);
                      const isControl = target === CONTROL_TARGET;
                      return (
                        <tr
                          key={`${model}-${target}`}
                          data-testid={`row-${model}-${target}`}
                          data-control={String(isControl)}
                          className={isControl ? "bg-stripe-bg" : undefined}
                        >
                          <td className="py-1 pr-3">{model}</td>
                          <td className="py-1 pr-3" title={latest.target_names[target] ?? ""}>
                            {target}
                          </td>
                          <td className="py-1 pr-3 text-right">{String(m.n_oos)}</td>
                          <td className="py-1 pr-3 text-right">{String(m.years)}</td>
                          <td className="py-1 pr-3 text-right">{num(m.r2_oos)}</td>
                          <td className="py-1 pr-3 text-right">{num(m.ic)}</td>
                          <td className="py-1 pr-3 text-right">{num(m.ic_nonoverlap)}</td>
                          <td className="py-1 pr-3 text-right">{num(m.hit_rate)}</td>
                          <td className="py-1 text-right">{num(m.ic_years_positive, 2)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>

          <Card className={SECTION_CARD}>
            <CardHeader>
              <CardTitle className={SECTION_TITLE}>最新读数</CardTitle>
            </CardHeader>
            <CardContent>
              <p className="mb-3 text-xs text-stripe-gray">
                截至 <span>{latest.latest_date}</span> · 每 60 秒轮询一次
              </p>
              <div className="grid grid-cols-2 gap-x-6 gap-y-1 text-sm md:grid-cols-3">
                {Object.entries(latest.latest_features).map(([k, v]) => (
                  <div key={k} className="flex justify-between border-b border-stripe-border py-1">
                    <span className="text-stripe-gray">{k}</span>
                    <span className="font-mono">{num(v)}</span>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
