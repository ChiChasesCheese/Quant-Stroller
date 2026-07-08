import { useQuery } from "@tanstack/react-query";
import { type Chart, dispose, init, type KLineData } from "klinecharts";
import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";
import { type Bar, barsJsonQueryOptions, symbolsQueryOptions } from "../api/client";
import { cn } from "../lib/utils";
import { type Period, resampleBars } from "./resampleBars";

// KLineChart's fixed id for the always-present candle pane — not part of the
// public API surface (verified from source: PaneIdConstants.CANDLE), but stable
// across releases and how every official demo anchors main-pane indicators.
const CANDLE_PANE_ID = "candle_pane";

const MAIN_INDICATORS = ["MA", "EMA", "BOLL"] as const;
const SUB_INDICATORS = ["MACD", "RSI", "KDJ"] as const;
const DRAWING_TOOLS: Array<{ name: string; label: string }> = [
  { name: "horizontalStraightLine", label: "水平线" },
  { name: "straightLine", label: "趋势线" },
  { name: "fibonacciLine", label: "斐波那契" },
  { name: "priceLine", label: "价格线" },
];
const PERIODS: Array<{ key: Period; label: string }> = [
  { key: "D", label: "日" },
  { key: "W", label: "周" },
  { key: "M", label: "月" },
];
const PERIOD_TYPE: Record<Period, "day" | "week" | "month"> = {
  D: "day",
  W: "week",
  M: "month",
};

function toKLineData(bars: Bar[]): KLineData[] {
  return bars.map((b) => ({
    timestamp: Date.parse(`${b.time}T00:00:00Z`),
    open: b.open,
    high: b.high,
    low: b.low,
    close: b.close,
    volume: b.volume,
  }));
}

function Chip({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        "rounded-full border px-2.5 py-1 text-xs font-medium transition-colors",
        active
          ? "border-transparent bg-stripe-blurple text-white"
          : "border-stripe-border bg-white text-stripe-slate/70 hover:bg-stripe-bg hover:text-stripe-slate",
      )}
    >
      {children}
    </button>
  );
}

/** Single-symbol candlestick + volume over the committed bars (KLineChart v10). */
export function CandlePage() {
  const [q, setQ] = useState("");
  const [symbol, setSymbol] = useState("");
  const [start, setStart] = useState("2020-01-01");
  const [end, setEnd] = useState("");
  const [period, setPeriod] = useState<Period>("D");
  const [mainActive, setMainActive] = useState<Set<string>>(new Set());
  const [subActive, setSubActive] = useState<Set<string>>(new Set());

  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<Chart | null>(null);

  const symbols = useQuery(symbolsQueryOptions("bars", q));
  const bars = useQuery(
    barsJsonQueryOptions({ symbol, start: start || undefined, end: end || undefined }),
  );

  // Chart lifecycle: init once on mount, dispose once on unmount. Data/indicators
  // are pushed onto this same instance afterwards — KLineChart panes/drawings
  // shouldn't be torn down just because the symbol or period changed.
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = init(el, { timezone: "UTC" });
    chartRef.current = chart;
    if (chart) {
      chart.setStyles({
        grid: {
          horizontal: { color: "#E3E8EE" },
          vertical: { color: "#E3E8EE" },
        },
        candle: {
          bar: {
            upColor: "#10B981",
            downColor: "#EF4444",
            noChangeColor: "#6A7383",
            upBorderColor: "#10B981",
            downBorderColor: "#EF4444",
            noChangeBorderColor: "#6A7383",
            upWickColor: "#10B981",
            downWickColor: "#EF4444",
            noChangeWickColor: "#6A7383",
          },
        },
        xAxis: {
          axisLine: { color: "#E3E8EE" },
          tickLine: { color: "#E3E8EE" },
          tickText: { color: "#6A7383" },
        },
        yAxis: {
          axisLine: { color: "#E3E8EE" },
          tickLine: { color: "#E3E8EE" },
          tickText: { color: "#6A7383" },
        },
      });
      chart.createIndicator("VOL", { pane: { id: "pane-VOL" } });
    }
    return () => {
      dispose(el);
      chartRef.current = null;
    };
  }, []);

  // Feed the current (possibly resampled) bars into the chart whenever the
  // symbol's data or the D/W/M period changes.
  useEffect(() => {
    const chart = chartRef.current;
    const data = bars.data;
    if (!chart || !data || data.bars.length === 0) return;
    const shownBars = period === "D" ? data.bars : resampleBars(data.bars, period);
    const klineData = toKLineData(shownBars);
    chart.setSymbol({ ticker: data.symbol });
    chart.setPeriod({ type: PERIOD_TYPE[period], span: 1 });
    chart.setDataLoader({ getBars: ({ callback }) => callback(klineData) });
  }, [bars.data, period]);

  // Chart create/remove calls run here, before setState, not inside the updater —
  // StrictMode double-invokes updaters, which would double-fire chart side effects.
  const toggleMain = (name: string) => {
    const chart = chartRef.current;
    if (!chart) return;
    const id = `main-${name}`;
    const isActive = mainActive.has(name);
    const next = new Set(mainActive);
    if (isActive) {
      next.delete(name);
    } else {
      next.add(name);
    }
    if (isActive) {
      chart.removeIndicator({ id });
    } else {
      // isStack: true — without it, klinecharts' non-stack create REMOVES every
      // other indicator already in that pane, so a second main indicator (e.g.
      // EMA after MA) would silently kill the first while its chip stays active.
      chart.createIndicator({ name, id }, { isStack: true, pane: { id: CANDLE_PANE_ID } });
    }
    setMainActive(next);
  };

  const toggleSub = (name: string) => {
    const chart = chartRef.current;
    if (!chart) return;
    const id = `sub-${name}`;
    const isActive = subActive.has(name);
    const next = new Set(subActive);
    if (isActive) {
      next.delete(name);
    } else {
      next.add(name);
    }
    if (isActive) {
      chart.removeIndicator({ id });
    } else {
      chart.createIndicator({ name, id }, { pane: { id: `pane-${name}` } });
    }
    setSubActive(next);
  };

  const addOverlay = (name: string) => chartRef.current?.createOverlay(name);
  const clearOverlays = () => chartRef.current?.removeOverlay();

  return (
    <div>
      <h1 className="text-xl font-medium text-stripe-slate">K 线(committed 基线)</h1>

      <div className="mt-3 flex flex-wrap items-center gap-4">
        <input
          placeholder="搜索 symbol…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="min-w-60 rounded-md border border-stripe-border px-2.5 py-1.5 text-sm outline-none focus-visible:ring-2 focus-visible:ring-stripe-blurple/50"
        />
        <label className="flex items-center gap-1.5 text-sm text-stripe-gray">
          start
          <input
            type="date"
            value={start}
            onChange={(e) => setStart(e.target.value)}
            className="rounded-md border border-stripe-border px-2 py-1 text-sm"
          />
        </label>
        <label className="flex items-center gap-1.5 text-sm text-stripe-gray">
          end
          <input
            type="date"
            value={end}
            onChange={(e) => setEnd(e.target.value)}
            className="rounded-md border border-stripe-border px-2 py-1 text-sm"
          />
        </label>
        {symbol && <strong className="text-sm text-stripe-slate">{symbol}</strong>}
      </div>

      {q && symbols.data && (
        <ul className="my-2 max-h-36 list-none overflow-y-auto p-0">
          {symbols.data.symbols.map((s) => (
            <li key={s.symbol}>
              <button
                type="button"
                onClick={() => {
                  setSymbol(s.symbol);
                  setQ("");
                }}
                className="cursor-pointer rounded px-1.5 py-0.5 text-sm hover:bg-stripe-bg"
              >
                {s.symbol}
              </button>
            </li>
          ))}
        </ul>
      )}

      {bars.isError && <p className="text-sm text-destructive">{(bars.error as Error).message}</p>}
      {!symbol && <p className="text-sm text-stripe-gray">搜索并选择一个标的以绘制 K 线。</p>}

      <div className="mt-3 flex flex-wrap items-center gap-4 rounded-card border border-stripe-border bg-white px-3 py-2 shadow-stripe">
        <div className="flex items-center gap-1.5">
          <span className="text-xs text-stripe-gray">周期</span>
          {PERIODS.map((p) => (
            <Chip key={p.key} active={period === p.key} onClick={() => setPeriod(p.key)}>
              {p.label}
            </Chip>
          ))}
        </div>
        <div className="flex items-center gap-1.5">
          <span className="text-xs text-stripe-gray">主图</span>
          {MAIN_INDICATORS.map((name) => (
            <Chip key={name} active={mainActive.has(name)} onClick={() => toggleMain(name)}>
              {name}
            </Chip>
          ))}
        </div>
        <div className="flex items-center gap-1.5">
          <span className="text-xs text-stripe-gray">副图</span>
          {SUB_INDICATORS.map((name) => (
            <Chip key={name} active={subActive.has(name)} onClick={() => toggleSub(name)}>
              {name}
            </Chip>
          ))}
        </div>
        <div className="flex items-center gap-1.5">
          <span className="text-xs text-stripe-gray">画线</span>
          {DRAWING_TOOLS.map((tool) => (
            <Chip key={tool.name} active={false} onClick={() => addOverlay(tool.name)}>
              {tool.label}
            </Chip>
          ))}
          <Chip active={false} onClick={clearOverlays}>
            清除
          </Chip>
        </div>
      </div>

      <div className="mt-3 overflow-hidden rounded-card border border-stripe-border bg-white shadow-stripe">
        <div ref={containerRef} className="h-[560px] w-full" />
      </div>
    </div>
  );
}
