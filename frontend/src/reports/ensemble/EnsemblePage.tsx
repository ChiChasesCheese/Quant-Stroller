import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ensembleQueryOptions } from "../../api/client";
import { AreaChart } from "../../components/AreaChart";
import { BarChart } from "../../components/BarChart";
import { TimeSeriesChart } from "../../components/TimeSeriesChart";

const LOOKBACKS = [63, 126, 252];
const WINDOWS = [126, 252, 504];

export function EnsemblePage() {
  const [lookback, setLookback] = useState(252);
  const [windowSize, setWindowSize] = useState(252);
  const { data, isLoading, isError } = useQuery(
    ensembleQueryOptions({ lookback, window: windowSize }),
  );

  return (
    <div>
      <h1 style={{ fontSize: 20 }}>信号集成优化器</h1>

      <div style={{ display: "flex", gap: 24, alignItems: "center", marginBottom: 16 }}>
        <label>
          动量 lookback:{" "}
          <select
            aria-label="lookback"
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
        <label>
          优化窗口:{" "}
          <select
            aria-label="window"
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

      {isLoading && <p>计算中…(committed 基线,离线)</p>}
      {isError && <p style={{ color: "#dc2626" }}>请求失败。后端起了吗?</p>}

      {data && (
        <>
          <h3>累计净值:单信号 vs 集成 combo</h3>
          <TimeSeriesChart frame={data.equity} />

          <h3 style={{ marginTop: 24 }}>跨信号合成权重(因果)</h3>
          <AreaChart frame={data.blend_weights} />

          <h3 style={{ marginTop: 24 }}>优化器目标持仓 top15,±5% 上限</h3>
          <BarChart labels={data.target_top.labels} values={data.target_top.values} />

          <p style={{ marginTop: 16, color: "#6b7280", fontSize: 13 }}>
            Σw = {data.sum_w.toFixed(3)} · gross = {data.gross.toFixed(2)}
          </p>
        </>
      )}
    </div>
  );
}
