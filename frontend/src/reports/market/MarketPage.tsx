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
import { Button } from "../../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";
import { cn } from "../../lib/utils";

const pct = (x: number | null) => (x === null ? "—" : `${(x * 100).toFixed(2)}%`);
const ratio = (x: number | null) => (x === null ? "—" : x.toFixed(2));

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const SECTION_TITLE = "text-sm font-semibold text-stripe-slate";
const INPUT_CLASS =
  "rounded-card border border-stripe-border bg-white px-2 py-1 text-sm text-stripe-slate transition-all duration-200 ease-in-out focus:border-stripe-blurple focus:outline-none focus:ring-2 focus:ring-stripe-blurple/40";

/** Market backtest + data health: SMA-crossover backtest (cloud vectorized research basis) + per-symbol data-health audit of the committed baseline.*/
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
    <div className="space-y-6">
      <Card className={SECTION_CARD}>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap items-center gap-4">
            <input
              placeholder="搜索 symbol…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              className={cn(INPUT_CLASS, "min-w-[200px]")}
            />
            <label className="flex items-center gap-2 text-sm text-stripe-gray">
              Symbol:
              <input
                aria-label="symbol"
                value={symbol}
                onChange={(e) => setSymbol(e.target.value)}
                className={cn(INPUT_CLASS, "min-w-[160px]")}
              />
            </label>
            <label className="flex items-center gap-2 text-sm text-stripe-gray">
              SMA fast:
              <input
                aria-label="fast"
                type="number"
                value={fast}
                onChange={(e) => setFast(Number(e.target.value))}
                className={cn(INPUT_CLASS, "w-16")}
              />
            </label>
            <label className="flex items-center gap-2 text-sm text-stripe-gray">
              SMA slow:
              <input
                aria-label="slow"
                type="number"
                value={slow}
                onChange={(e) => setSlow(Number(e.target.value))}
                className={cn(INPUT_CLASS, "w-16")}
              />
            </label>
            <Button type="button" onClick={() => setRan(true)}>
              跑 SMA 交叉回测
            </Button>
          </div>

          {q && symbols.data && (
            <ul className="flex max-h-36 flex-col overflow-y-auto rounded-card border border-stripe-border bg-white">
              {symbols.data.symbols.map((s, i) => (
                <li key={s.symbol}>
                  <button
                    type="button"
                    onClick={() => {
                      setSymbol(s.symbol);
                      setQ("");
                    }}
                    className={cn(
                      "w-full px-3 py-1.5 text-left text-sm text-stripe-slate transition-colors duration-200 hover:bg-stripe-bg",
                      i !== symbols.data.symbols.length - 1 && "border-b border-stripe-border",
                    )}
                  >
                    {s.symbol}
                  </button>
                </li>
              ))}
            </ul>
          )}

          {invalid && <p className="text-sm text-destructive">fast 必须 {"<"} slow</p>}
          {ran && backtest.isLoading && (
            <p className="text-sm text-stripe-gray">回测中…(committed 基线,离线)</p>
          )}
          {backtest.isError && (
            <p className="text-sm text-destructive">
              回测请求失败 —— symbol 是否有 committed 基线?
            </p>
          )}
        </CardContent>
      </Card>

      {backtest.data && (
        <>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-5">
            <MetricCard label="Total return" value={pct(backtest.data.summary.total_return)} />
            <MetricCard label="CAGR" value={pct(backtest.data.summary.cagr)} />
            <MetricCard label="Sharpe" value={ratio(backtest.data.summary.sharpe)} />
            <MetricCard label="Sortino" value={ratio(backtest.data.summary.sortino)} />
            <MetricCard label="Max DD" value={pct(backtest.data.summary.max_drawdown)} />
          </div>
          <Card className={SECTION_CARD}>
            <CardContent>
              <TimeSeriesChart frame={backtest.data.equity} />
            </CardContent>
          </Card>
        </>
      )}

      <Card className={SECTION_CARD}>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle className={SECTION_TITLE}>
            数据健康(L1→L2 质量审计,committed 基线,零网络)
          </CardTitle>
          <Button type="button" variant="secondary" onClick={() => setHealthRan(true)}>
            跑数据健康审计
          </Button>
        </CardHeader>
        <CardContent className="space-y-3 overflow-x-auto">
          {healthRan && health.isLoading && (
            <p className="text-sm text-stripe-gray">逐 symbol 审计 committed 基线 …</p>
          )}
          {health.isError && <p className="text-sm text-destructive">数据健康审计失败。</p>}
          {health.data && (
            <>
              <p className="text-[13px] text-stripe-gray">
                {health.data.table.rows.length} symbols · {health.data.n_ok} ok
              </p>
              <DataTable columns={health.data.table.columns} rows={health.data.table.rows} />
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
