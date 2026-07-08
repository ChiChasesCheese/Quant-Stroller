import { useQuery } from "@tanstack/react-query";
import {
  CandlestickSeries,
  createChart,
  HistogramSeries,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { barsJsonQueryOptions, symbolsQueryOptions } from "../api/client";

/** Single-symbol candlestick + volume over the committed bars (lightweight-charts). */
export function CandlePage() {
  const [q, setQ] = useState("");
  const [symbol, setSymbol] = useState("");
  const [start, setStart] = useState("2020-01-01");
  const [end, setEnd] = useState("");
  const containerRef = useRef<HTMLDivElement | null>(null);

  const symbols = useQuery(symbolsQueryOptions("bars", q));
  const bars = useQuery(
    barsJsonQueryOptions({ symbol, start: start || undefined, end: end || undefined }),
  );

  useEffect(() => {
    const el = containerRef.current;
    const data = bars.data;
    if (!el || !data || data.bars.length === 0) return;

    const chart = createChart(el, { height: 480, autoSize: true });
    const candles = chart.addSeries(CandlestickSeries, {});
    candles.setData(
      data.bars.map((b) => ({
        time: b.time as unknown as UTCTimestamp,
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
      })),
    );
    const volume = chart.addSeries(HistogramSeries, {
      priceScaleId: "volume",
      priceFormat: { type: "volume" },
    });
    volume.setData(
      data.bars.map((b) => ({ time: b.time as unknown as UTCTimestamp, value: b.volume })),
    );
    // keep volume in the bottom fifth so candles own the pane
    chart.priceScale("volume").applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [bars.data]);

  return (
    <div>
      <h1 style={{ fontSize: 20 }}>K 线(committed 基线)</h1>

      <div style={{ display: "flex", gap: 16, alignItems: "center", flexWrap: "wrap" }}>
        <input
          placeholder="搜索 symbol…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          style={{ padding: 6, minWidth: 240 }}
        />
        <label>
          start <input type="date" value={start} onChange={(e) => setStart(e.target.value)} />
        </label>
        <label>
          end <input type="date" value={end} onChange={(e) => setEnd(e.target.value)} />
        </label>
        {symbol && <strong>{symbol}</strong>}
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

      {bars.isError && <p style={{ color: "#dc2626" }}>{(bars.error as Error).message}</p>}
      {!symbol && <p style={{ color: "#6b7280", fontSize: 13 }}>搜索并选择一个标的以绘制 K 线。</p>}
      <div ref={containerRef} style={{ width: "100%", minHeight: symbol ? 480 : 0 }} />
    </div>
  );
}
