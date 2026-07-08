import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { fetchArrowBuffer } from "../api/arrow";
import { catalogQueryOptions, symbolsQueryOptions } from "../api/client";
import { Button } from "../components/ui/button";
import { Card, CardContent } from "../components/ui/card";
import { cn } from "../lib/utils";
import { PerspectiveViewer } from "./PerspectiveViewer";

const SECTION_CARD = "rounded-card border border-stripe-border shadow-stripe";
const INPUT_CLASS =
  "rounded-card border border-stripe-border bg-white px-2 py-1 text-sm text-stripe-slate transition-all duration-200 ease-in-out focus:border-stripe-blurple focus:outline-none focus:ring-2 focus:ring-stripe-blurple/40";

/** Dataset picker → symbol search → bounded window → Perspective pivot. */
export function DataLabPage() {
  const [dataset, setDataset] = useState("bars");
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [start, setStart] = useState("2020-01-01");
  const [end, setEnd] = useState("2024-12-31");
  const [buffer, setBuffer] = useState<ArrayBuffer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const catalog = useQuery(catalogQueryOptions());
  const symbols = useQuery(symbolsQueryOptions(dataset, q));
  const active = catalog.data?.datasets.find((d) => d.id === dataset);

  const pick = (symbol: string) => {
    // panels compose a code basket; bars/macro slice one series at a time
    setSelected((prev) =>
      active?.kind === "panel"
        ? prev.includes(symbol)
          ? prev.filter((s) => s !== symbol)
          : [...prev, symbol]
        : [symbol],
    );
  };

  const loadSlice = async () => {
    if (!active || selected.length === 0) return;
    setLoading(true);
    setError(null);
    try {
      const buf =
        active.kind === "panel"
          ? await fetchArrowBuffer("/api/data/panel", {
              market: active.market ?? undefined,
              start,
              end,
              codes: selected.join(","),
            })
          : active.kind === "macro"
            ? await fetchArrowBuffer("/api/data/macro", {
                series: selected.join(","),
                start,
                end,
              })
            : await fetchArrowBuffer("/api/data/bars", { symbol: selected[0], start, end });
      setBuffer(buf);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <Card className={SECTION_CARD}>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap gap-2">
            {catalog.data?.datasets.map((d) => (
              <button
                key={d.id}
                type="button"
                disabled={!d.available}
                title={d.unavailable_reason ?? d.id}
                onClick={() => {
                  setDataset(d.id);
                  setSelected([]);
                  setBuffer(null);
                }}
                className={cn(
                  "rounded-full border px-3 py-1.5 text-sm font-medium transition-all duration-200 ease-in-out disabled:cursor-not-allowed disabled:bg-stripe-bg disabled:text-stripe-gray/70 disabled:hover:bg-stripe-bg disabled:hover:text-stripe-gray/70",
                  d.id === dataset
                    ? "border-transparent bg-stripe-blurple text-white"
                    : "border-stripe-border bg-white text-stripe-slate/80 hover:bg-stripe-bg hover:text-stripe-slate",
                )}
              >
                {d.title}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-4">
            <input
              placeholder="搜索 symbol / code / series…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              className={cn(INPUT_CLASS, "min-w-[240px]")}
            />
            <label className="flex items-center gap-2 text-sm text-stripe-gray">
              start
              <input
                aria-label="start"
                type="date"
                value={start}
                onChange={(e) => setStart(e.target.value)}
                className={INPUT_CLASS}
              />
            </label>
            <label className="flex items-center gap-2 text-sm text-stripe-gray">
              end
              <input
                aria-label="end"
                type="date"
                value={end}
                onChange={(e) => setEnd(e.target.value)}
                className={INPUT_CLASS}
              />
            </label>
            <Button type="button" onClick={loadSlice} disabled={selected.length === 0 || loading}>
              加载切片
            </Button>
            {selected.length > 0 && (
              <span className="text-sm text-stripe-gray">已选:{selected.join(", ")}</span>
            )}
          </div>

          {q && symbols.data && (
            <ul className="flex max-h-40 flex-col overflow-y-auto rounded-card border border-stripe-border bg-white">
              {symbols.data.symbols.map((s, i) => (
                <li
                  key={s.symbol}
                  className={cn(
                    "flex items-center justify-between gap-3 px-3 py-1.5",
                    i !== symbols.data.symbols.length - 1 && "border-b border-stripe-border",
                  )}
                >
                  <button
                    type="button"
                    onClick={() => pick(s.symbol)}
                    className={cn(
                      "rounded px-1.5 py-0.5 text-sm transition-colors duration-200",
                      selected.includes(s.symbol)
                        ? "bg-stripe-blurple/10 font-medium text-stripe-blurple"
                        : "text-stripe-slate hover:bg-stripe-bg",
                    )}
                  >
                    {s.symbol}
                  </button>
                  {s.start && (
                    <span className="text-xs text-stripe-gray">
                      {s.start} → {s.end}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}

          {loading && <p className="text-sm text-stripe-gray">拉取切片中…</p>}
          {error && <p className="text-sm text-destructive">{error}</p>}
        </CardContent>
      </Card>

      {buffer && (
        <Card className={SECTION_CARD}>
          <CardContent>
            <PerspectiveViewer buffer={buffer} />
          </CardContent>
        </Card>
      )}
      {!buffer && !loading && (
        <p className="text-sm text-stripe-gray">
          选数据集 → 搜索并选中标的 → 定日期窗 → 加载切片,即可在 Perspective 里 pivot/过滤/画图。
          面板切片有硬上限(≤100 codes、≤1830 天)——大面板不整份进浏览器。
        </p>
      )}
    </div>
  );
}
