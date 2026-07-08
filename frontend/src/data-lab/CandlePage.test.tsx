import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";

const setDataCalls: Record<string, unknown[]> = { candles: [], volume: [] };

vi.mock("lightweight-charts", () => ({
  createChart: vi.fn(() => ({
    addSeries: vi.fn((def: { type?: string } | unknown) =>
      String((def as { type?: string })?.type)
        .toLowerCase()
        .includes("hist")
        ? { setData: (d: unknown[]) => setDataCalls.volume.push(d) }
        : { setData: (d: unknown[]) => setDataCalls.candles.push(d) },
    ),
    timeScale: () => ({ fitContent: vi.fn() }),
    priceScale: () => ({ applyOptions: vi.fn() }),
    applyOptions: vi.fn(),
    remove: vi.fn(),
  })),
  CandlestickSeries: { type: "Candlestick" },
  HistogramSeries: { type: "Histogram" },
}));

import { CandlePage } from "./CandlePage";

const BARS = {
  symbol: "us.stock.AAPL",
  timeframe: "1d",
  bars: [
    { time: "2020-01-02", open: 1, high: 2, low: 0.5, close: 1.5, volume: 100 },
    { time: "2020-01-03", open: 1.5, high: 2.5, low: 1, close: 2, volume: 200 },
  ],
};

const SYMBOLS = { symbols: [{ symbol: "us.stock.AAPL", start: "2004-01-02", end: "2026-07-02" }] };

test("selecting a symbol feeds mapped bars into the candlestick series", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = input instanceof Request ? input.url : String(input);
      const body = url.includes("/bars/json") ? BARS : SYMBOLS;
      return new Response(JSON.stringify(body), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }),
  );

  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <CandlePage />
    </QueryClientProvider>,
  );

  fireEvent.change(screen.getByPlaceholderText(/搜索 symbol/), { target: { value: "aapl" } });
  await waitFor(() => expect(screen.getByText("us.stock.AAPL")).toBeInTheDocument());
  fireEvent.click(screen.getByText("us.stock.AAPL"));

  await waitFor(() => expect(setDataCalls.candles.length).toBeGreaterThan(0));
  const candleData = setDataCalls.candles.at(-1) as Array<Record<string, unknown>>;
  expect(candleData[0]).toMatchObject({ time: "2020-01-02", open: 1, close: 1.5 });
  const volumeData = setDataCalls.volume.at(-1) as Array<Record<string, unknown>>;
  expect(volumeData[1]).toMatchObject({ time: "2020-01-03", value: 200 });
});
