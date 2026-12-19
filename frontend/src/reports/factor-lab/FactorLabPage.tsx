import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { type Fit, factorLabQueryOptions } from "../../api/client";
import { Heatmap } from "../../components/Heatmap";
import { MetricCard } from "../../components/MetricCard";
import { ParamControls } from "../../components/ParamControls";
import { TimeSeriesChart } from "../../components/TimeSeriesChart";
import { Button } from "../../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";

const pct = (x: number | null) => (x === null ? "—" : `${(x * 100).toFixed(1)}%`);

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const SECTION_TITLE = "text-sm font-semibold text-stripe-slate";

type HeatmapView = "corr" | "cov";

export function FactorLabPage() {
  const [fit, setFit] = useState<Fit>("ols");
  const [lookback, setLookback] = useState(252);
  // Default to correlation (diagonal = 1, more readable); can switch back to raw covariance.
  const [heatmapView, setHeatmapView] = useState<HeatmapView>("corr");
  // Neutralization on/off teaching contrast: with it off, the raw (un-neutralized) momentum book's
// attribution is shown, and only then does the factor line move.
  const [neutralized, setNeutralized] = useState(true);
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
            <CardHeader className="flex flex-row items-center justify-between gap-2">
              <CardTitle className={SECTION_TITLE}>
                累计 PnL 归因:total = factor + specific
                {!neutralized && (
                  <span className="ml-1 text-stripe-gray">(中性化 off,原始 book)</span>
                )}
              </CardTitle>
              <div className="flex items-center gap-2">
                <Button
                  variant={neutralized ? "secondary" : "outline"}
                  size="sm"
                  onClick={() => setNeutralized(true)}
                >
                  中性化 on
                </Button>
                <Button
                  variant={!neutralized ? "secondary" : "outline"}
                  size="sm"
                  onClick={() => setNeutralized(false)}
                >
                  中性化 off
                </Button>
              </div>
            </CardHeader>
            <CardContent>
              <TimeSeriesChart
                frame={neutralized ? data.attribution_cum : data.attribution_cum_raw}
              />
            </CardContent>
          </Card>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card className={SECTION_CARD}>
              <CardHeader>
                <CardTitle className={SECTION_TITLE}>
                  每因子累计 PnL{!neutralized && "(中性化 off)"}
                </CardTitle>
              </CardHeader>
              <CardContent>
                <TimeSeriesChart frame={neutralized ? data.by_factor : data.by_factor_raw} />
              </CardContent>
            </Card>
            <Card className={SECTION_CARD}>
              <CardHeader className="flex flex-row items-center justify-between gap-2">
                <CardTitle className={SECTION_TITLE}>
                  因子{heatmapView === "corr" ? "相关系数" : "协方差 F"}
                </CardTitle>
                <div className="flex items-center gap-2">
                  <Button
                    variant={heatmapView === "corr" ? "secondary" : "outline"}
                    size="sm"
                    onClick={() => setHeatmapView("corr")}
                  >
                    相关系数
                  </Button>
                  <Button
                    variant={heatmapView === "cov" ? "secondary" : "outline"}
                    size="sm"
                    onClick={() => setHeatmapView("cov")}
                  >
                    协方差
                  </Button>
                </div>
              </CardHeader>
              <CardContent className="overflow-x-auto">
                <Heatmap
                  labels={heatmapView === "corr" ? data.factor_corr.labels : data.factor_cov.labels}
                  matrix={heatmapView === "corr" ? data.factor_corr.matrix : data.factor_cov.matrix}
                />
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
