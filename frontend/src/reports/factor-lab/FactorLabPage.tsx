import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { factorLabQueryOptions, type Fit } from "../../api/client";
import { Heatmap } from "../../components/Heatmap";
import { MetricCard } from "../../components/MetricCard";
import { ParamControls } from "../../components/ParamControls";
import { TimeSeriesChart } from "../../components/TimeSeriesChart";

const pct = (x: number | null) => (x === null ? "—" : `${(x * 100).toFixed(1)}%`);

export function FactorLabPage() {
  const [fit, setFit] = useState<Fit>("ols");
  const [lookback, setLookback] = useState(252);
  const { data, isLoading, isError } = useQuery(factorLabQueryOptions({ fit, lookback }));

  return (
    <div>
      <h1 style={{ fontSize: 20 }}>因子风险实验室 (F1/F3/F4/F5)</h1>
      <ParamControls fit={fit} lookback={lookback} onFit={setFit} onLookback={setLookback} />

      {isLoading && <p>计算中…(committed 基线,离线)</p>}
      {isError && <p style={{ color: "#dc2626" }}>请求失败。后端起了吗?</p>}

      {data && (
        <>
          <p style={{ color: "#6b7280", fontSize: 13 }}>
            universe {data.n_names} names, {data.start} → {data.end} · 因子:
            {data.factor_names.join(", ")}
          </p>

          <div style={{ display: "flex", gap: 12, flexWrap: "wrap", margin: "12px 0 24px" }}>
            <MetricCard
              label="因子 PnL 占比"
              value={pct(data.summary.factor_share)}
              hint="越低越纯选股"
            />
            <MetricCard
              label="年化单边换手"
              value={`${data.deployability.annual_turnover.toFixed(1)}x`}
            />
            {data.deployability.capacity_usd != null && (
              <MetricCard
                label="容量 @10% ADV"
                value={`$${Math.round(data.deployability.capacity_usd / 1e6).toLocaleString()}M`}
              />
            )}
            <MetricCard label="衰减闸" value={data.decay_gate.toUpperCase()} />
          </div>

          <h3>累计 PnL 归因:total = factor + specific</h3>
          <TimeSeriesChart frame={data.attribution_cum} />

          <div style={{ display: "flex", gap: 24, flexWrap: "wrap", marginTop: 24 }}>
            <div style={{ flex: 1, minWidth: 320 }}>
              <h3>每因子累计 PnL</h3>
              <TimeSeriesChart frame={data.by_factor} />
            </div>
            <div>
              <h3>因子协方差 F</h3>
              <Heatmap labels={data.factor_cov.labels} matrix={data.factor_cov.matrix} />
            </div>
          </div>

          {data.transient ? (
            <p style={{ marginTop: 16, color: "#059669" }}>
              F5 瞬态因子 '{data.transient.name}':样本外解释 {pct(data.transient.oos_explained)}{" "}
              vs 基准 {pct(data.transient.baseline)}
            </p>
          ) : (
            <p style={{ marginTop: 16, color: "#6b7280" }}>F5 瞬态因子:未 admit。</p>
          )}
        </>
      )}
    </div>
  );
}
