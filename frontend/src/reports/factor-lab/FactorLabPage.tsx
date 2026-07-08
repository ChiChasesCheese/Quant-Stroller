import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { type Fit, factorLabQueryOptions } from "../../api/client";
import { Heatmap } from "../../components/Heatmap";
import { MetricCard } from "../../components/MetricCard";
import { ParamControls } from "../../components/ParamControls";
import { TimeSeriesChart } from "../../components/TimeSeriesChart";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";

const pct = (x: number | null) => (x === null ? "—" : `${(x * 100).toFixed(1)}%`);

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const SECTION_TITLE = "text-sm font-semibold text-stripe-slate";

export function FactorLabPage() {
  const [fit, setFit] = useState<Fit>("ols");
  const [lookback, setLookback] = useState(252);
  const { data, isLoading, isError } = useQuery(factorLabQueryOptions({ fit, lookback }));

  return (
    <div className="space-y-6">
      <ParamControls fit={fit} lookback={lookback} onFit={setFit} onLookback={setLookback} />

      {isLoading && <p className="text-sm text-stripe-gray">计算中…(committed 基线,离线)</p>}
      {isError && <p className="text-sm text-destructive">请求失败。后端起了吗?</p>}

      {data && (
        <>
          <p className="text-[13px] text-stripe-gray">
            universe {data.n_names} names, {data.start} → {data.end} · 因子:
            {data.factor_names.join(", ")}
          </p>

          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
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

          <Card className={SECTION_CARD}>
            <CardHeader>
              <CardTitle className={SECTION_TITLE}>
                累计 PnL 归因:total = factor + specific
              </CardTitle>
            </CardHeader>
            <CardContent>
              <TimeSeriesChart frame={data.attribution_cum} />
            </CardContent>
          </Card>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card className={SECTION_CARD}>
              <CardHeader>
                <CardTitle className={SECTION_TITLE}>每因子累计 PnL</CardTitle>
              </CardHeader>
              <CardContent>
                <TimeSeriesChart frame={data.by_factor} />
              </CardContent>
            </Card>
            <Card className={SECTION_CARD}>
              <CardHeader>
                <CardTitle className={SECTION_TITLE}>因子协方差 F</CardTitle>
              </CardHeader>
              <CardContent className="overflow-x-auto">
                <Heatmap labels={data.factor_cov.labels} matrix={data.factor_cov.matrix} />
              </CardContent>
            </Card>
          </div>

          {data.transient ? (
            <p className="text-sm text-emerald-600">
              F5 瞬态因子 '{data.transient.name}':样本外解释 {pct(data.transient.oos_explained)} vs
              基准 {pct(data.transient.baseline)}
            </p>
          ) : (
            <p className="text-sm text-stripe-gray">F5 瞬态因子:未 admit。</p>
          )}
        </>
      )}
    </div>
  );
}
