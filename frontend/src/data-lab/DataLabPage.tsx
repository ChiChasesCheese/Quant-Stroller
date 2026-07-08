import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { fetchArrowBuffer } from "../api/arrow";
import { catalogQueryOptions, symbolsQueryOptions } from "../api/client";
import { PerspectiveViewer } from "./PerspectiveViewer";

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
    <div>
      <h1 style={{ fontSize: 20 }}>数据工作台</h1>

      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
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
            style={{
              padding: "8px 12px",
              borderRadius: 8,
              border: d.id === dataset ? "2px solid #2563eb" : "1px solid #e5e7eb",
              background: d.available ? "white" : "#f3f4f6",
              color: d.available ? "inherit" : "#9ca3af",
              cursor: d.available ? "pointer" : "not-allowed",
            }}
          >
            {d.title}
          </button>
        ))}
      </div>

      <div style={{ display: "flex", gap: 16, alignItems: "center", flexWrap: "wrap" }}>
        <input
          placeholder="搜索 symbol / code / series…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          style={{ padding: 6, minWidth: 240 }}
        />
        <label>
          start{" "}
          <input
            aria-label="start"
            type="date"
            value={start}
            onChange={(e) => setStart(e.target.value)}
          />
        </label>
        <label>
          end{" "}
          <input
            aria-label="end"
            type="date"
            value={end}
            onChange={(e) => setEnd(e.target.value)}
          />
        </label>
        <button type="button" onClick={loadSlice} disabled={selected.length === 0 || loading}>
          加载切片
        </button>
        {selected.length > 0 && (
          <span style={{ fontSize: 12, color: "#6b7280" }}>已选:{selected.join(", ")}</span>
        )}
      </div>

      {q && symbols.data && (
        <ul
          style={{
            listStyle: "none",
            padding: 0,
            margin: "8px 0",
            maxHeight: 160,
            overflowY: "auto",
          }}
        >
          {symbols.data.symbols.map((s) => (
            <li key={s.symbol}>
              <button
                type="button"
                onClick={() => pick(s.symbol)}
                style={{
                  border: "none",
                  background: selected.includes(s.symbol) ? "#dbeafe" : "transparent",
                  cursor: "pointer",
                  padding: "2px 6px",
                }}
              >
                {s.symbol}
              </button>
              {s.start && (
                <span style={{ fontSize: 12, color: "#9ca3af" }}>
                  {" "}
                  {s.start} → {s.end}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}

      {loading && <p>拉取切片中…</p>}
      {error && <p style={{ color: "#dc2626" }}>{error}</p>}
      {buffer && <PerspectiveViewer buffer={buffer} />}
      {!buffer && !loading && (
        <p style={{ color: "#6b7280", fontSize: 13, marginTop: 16 }}>
          选数据集 → 搜索并选中标的 → 定日期窗 → 加载切片,即可在 Perspective 里 pivot/过滤/画图。
          面板切片有硬上限(≤100 codes、≤1830 天)——大面板不整份进浏览器。
        </p>
      )}
    </div>
  );
}
