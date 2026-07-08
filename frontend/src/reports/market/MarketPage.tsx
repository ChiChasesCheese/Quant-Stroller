import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import {
  backtestQueryOptions,
  dataHealthQueryOptions,
  symbolsQueryOptions,
} from "../../api/client";
import { DataTable } from "../../components/DataTable";
import { MetricCard } from "../../components/MetricCard";
import { TimeSeriesChart } from "../../components/TimeSeriesChart";

const pct = (x: number | null) => (x === null ? "—" : `${(x * 100).toFixed(2)}%`);
const ratio = (x: number | null) => (x === null ? "—" : x.toFixed(2));

/** 行情回测 + 数据健康:SMA 交叉回测(cloud 向量化研究口径)+ committed 基线的逐 symbol 数据健康审计。*/
export function MarketPage() {
  const [q, setQ] = useState("");
  const [symbol, setSymbol] = useState("us.stock.AAPL");
  const [fast, setFast] = useState(20);
  const [slow, setSlow] = useState(50);
  const [ran, setRan] = useState(false);
  const [healthRan, setHealthRan] = useState(false);

  const invalid = fast >= slow;
  const symbols = useQuery(symbolsQueryOptions("bars", q));
  const backtest = useQuery({
    ...backtestQueryOptions({ symbol, fast, slow }),
    enabled: ran && !invalid && symbol.length > 0,
  });
  const health = useQuery({ ...dataHealthQueryOptions(), enabled: healthRan });

  return (
    <div>
      <h1 style={{ fontSize: 20 }}>行情回测与数据健康</h1>

      <div
        style={{
          display: "flex",
          gap: 16,
          alignItems: "center",
          flexWrap: "wrap",
          marginBottom: 8,
        }}
      >
        <input
          placeholder="搜索 symbol…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          style={{ padding: 6, minWidth: 200 }}
        />
        <label>
          Symbol:{" "}
          <input
            aria-label="symbol"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            style={{ padding: 6, minWidth: 160 }}
          />
        </label>
        <label>
          SMA fast:{" "}
          <input
            aria-label="fast"
            type="number"
            value={fast}
            onChange={(e) => setFast(Number(e.target.value))}
            style={{ width: 64, padding: 6 }}
          />
        </label>
        <label>
          SMA slow:{" "}
          <input
            aria-label="slow"
            type="number"
            value={slow}
            onChange={(e) => setSlow(Number(e.target.value))}
            style={{ width: 64, padding: 6 }}
          />
        </label>
        <button type="button" onClick={() => setRan(true)}>
          跑 SMA 交叉回测
        </button>
      </div>

      {q && symbols.data && (
        <ul
          style={{
            listStyle: "none",
            padding: 0,
            margin: "8px 0",
            maxHeight: 140,
            overflowY: "auto",
          }}
        >
          {symbols.data.symbols.map((s) => (
            <li key={s.symbol}>
              <button
                type="button"
                onClick={() => {
                  setSymbol(s.symbol);
                  setQ("");
                }}
                style={{
                  border: "none",
                  background: "transparent",
                  cursor: "pointer",
                  padding: "2px 6px",
                }}
              >
                {s.symbol}
              </button>
            </li>
          ))}
        </ul>
      )}

      {invalid && <p style={{ color: "#dc2626" }}>fast 必须 {"<"} slow</p>}
      {ran && backtest.isLoading && <p>回测中…(committed 基线,离线)</p>}
      {backtest.isError && (
        <p style={{ color: "#dc2626" }}>回测请求失败 —— symbol 是否有 committed 基线?</p>
      )}

      {backtest.data && (
        <>
          <div style={{ display: "flex", gap: 12, flexWrap: "wrap", margin: "12px 0 24px" }}>
            <MetricCard label="Total return" value={pct(backtest.data.summary.total_return)} />
            <MetricCard label="CAGR" value={pct(backtest.data.summary.cagr)} />
            <MetricCard label="Sharpe" value={ratio(backtest.data.summary.sharpe)} />
            <MetricCard label="Sortino" value={ratio(backtest.data.summary.sortino)} />
            <MetricCard label="Max DD" value={pct(backtest.data.summary.max_drawdown)} />
          </div>
          <TimeSeriesChart frame={backtest.data.equity} />
        </>
      )}

      <hr style={{ margin: "32px 0", border: "none", borderTop: "1px solid #e5e7eb" }} />

      <h2 style={{ fontSize: 16 }}>数据健康(L1→L2 质量审计,committed 基线,零网络)</h2>
      <button type="button" onClick={() => setHealthRan(true)}>
        跑数据健康审计
      </button>

      {healthRan && health.isLoading && <p>逐 symbol 审计 committed 基线 …</p>}
      {health.isError && <p style={{ color: "#dc2626" }}>数据健康审计失败。</p>}

      {health.data && (
        <>
          <p style={{ color: "#6b7280", fontSize: 13, marginTop: 12 }}>
            {health.data.table.rows.length} symbols · {health.data.n_ok} ok
          </p>
          <DataTable columns={health.data.table.columns} rows={health.data.table.rows} />
        </>
      )}
    </div>
  );
}
