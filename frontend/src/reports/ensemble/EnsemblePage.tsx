import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ensembleQueryOptions } from "../../api/client";
import { AreaChart } from "../../components/AreaChart";
import { BarChart } from "../../components/BarChart";
import { TimeSeriesChart } from "../../components/TimeSeriesChart";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";

const LOOKBACKS = [63, 126, 252];
const WINDOWS = [126, 252, 504];

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const SECTION_TITLE = "text-sm font-semibold text-stripe-slate";
const SELECT_CLASS =
  "rounded-card border border-stripe-border bg-white px-2 py-1 text-sm text-stripe-slate transition-all duration-200 ease-in-out focus:border-stripe-blurple focus:outline-none focus:ring-2 focus:ring-stripe-blurple/40";

export function EnsemblePage() {
  const [lookback, setLookback] = useState(252);
  const [windowSize, setWindowSize] = useState(252);
  const { data, isLoading, isError } = useQuery(
    ensembleQueryOptions({ lookback, window: windowSize }),
  );

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-6">
        <label className="flex items-center gap-2 text-sm text-stripe-gray">
          动量 lookback:
          <select
            aria-label="lookback"
            className={SELECT_CLASS}
            value={lookback}
            onChange={(e) => setLookback(Number(e.target.value))}
          >
            {LOOKBACKS.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm text-stripe-gray">
          优化窗口:
          <select
            aria-label="window"
            className={SELECT_CLASS}
            value={windowSize}
            onChange={(e) => setWindowSize(Number(e.target.value))}
          >
            {WINDOWS.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
      </div>

      {isLoading && <p className="text-sm text-stripe-gray">计算中…(committed 基线,离线)</p>}
      {isError && <p className="text-sm text-destructive">请求失败。后端起了吗?</p>}

      {data && (
        <>
          <Card className={SECTION_CARD}>
            <CardHeader>
              <CardTitle className={SECTION_TITLE}>累计净值:单信号 vs 集成 combo</CardTitle>
            </CardHeader>
            <CardContent>
              <TimeSeriesChart frame={data.equity} />
            </CardContent>
          </Card>

          <Card className={SECTION_CARD}>
            <CardHeader>
              <CardTitle className={SECTION_TITLE}>跨信号合成权重(因果)</CardTitle>
            </CardHeader>
            <CardContent>
              <AreaChart frame={data.blend_weights} />
            </CardContent>
          </Card>

          <Card className={SECTION_CARD}>
            <CardHeader>
              <CardTitle className={SECTION_TITLE}>优化器目标持仓 top15,±5% 上限</CardTitle>
            </CardHeader>
            <CardContent>
              <BarChart labels={data.target_top.labels} values={data.target_top.values} />
            </CardContent>
          </Card>

          <p className="text-[13px] text-stripe-gray">
            Σw = {data.sum_w.toFixed(3)} · gross = {data.gross.toFixed(2)}
          </p>
        </>
      )}
    </div>
  );
}
