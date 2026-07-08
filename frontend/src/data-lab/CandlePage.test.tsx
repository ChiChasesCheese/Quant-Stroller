import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { KLineData } from "klinecharts";
import { vi } from "vitest";

interface StubDataLoader {
  getBars: (params: { callback: (data: KLineData[]) => void }) => void;
}

// klinecharts needs a real canvas (unavailable in jsdom) — the whole module is
// mocked. vi.hoisted so the same spy instances are visible both inside the
// factory (which vitest hoists above this file's imports) and in the test body.
const { chartStub, initMock, disposeMock } = vi.hoisted(() => {
  const chartStub = {
    setStyles: vi.fn(),
    setSymbol: vi.fn(),
    setPeriod: vi.fn(),
    setDataLoader: vi.fn(),
    createIndicator: vi.fn((..._args: unknown[]) => "indicator-id"),
    removeIndicator: vi.fn((..._args: unknown[]) => true),
    createOverlay: vi.fn((..._args: unknown[]) => "overlay-id"),
    removeOverlay: vi.fn((..._args: unknown[]) => true),
    resize: vi.fn(),
  };
  const initMock = vi.fn((..._args: unknown[]) => chartStub);
  const disposeMock = vi.fn();
  return { chartStub, initMock, disposeMock };
});

vi.mock("klinecharts", () => ({
  init: initMock,
  dispose: disposeMock,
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

function stubFetch() {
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
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <CandlePage />
    </QueryClientProvider>,
  );
}

async function selectAAPL() {
  fireEvent.change(screen.getByPlaceholderText(/搜索 symbol/), { target: { value: "aapl" } });
  await waitFor(() => expect(screen.getByText("us.stock.AAPL")).toBeInTheDocument());
  fireEvent.click(screen.getByText("us.stock.AAPL"));
}

/** Last getBars loader handed to setDataLoader, invoked synchronously to read its data. */
function lastLoadedBars(): KLineData[] {
  const loader = chartStub.setDataLoader.mock.calls.at(-1)?.[0] as StubDataLoader;
  let received: KLineData[] = [];
  loader.getBars({ callback: (data) => (received = data) });
  return received;
}

beforeEach(() => {
  vi.clearAllMocks();
});

test("init is called on mount with the chart container", () => {
  stubFetch();
  renderPage();
  expect(initMock).toHaveBeenCalledTimes(1);
  expect(initMock.mock.calls[0][0]).toBeInstanceOf(HTMLElement);
});

test("selecting a symbol feeds mapped bars into the chart's data loader", async () => {
  stubFetch();
  renderPage();
  await selectAAPL();

  await waitFor(() => expect(chartStub.setDataLoader).toHaveBeenCalled());
  const received = lastLoadedBars();
  expect(received).toHaveLength(2);
  expect(received[0]).toMatchObject({ open: 1, close: 1.5, volume: 100 });
  expect(received[1]).toMatchObject({ open: 1.5, close: 2, volume: 200 });
});

test("switching to weekly period re-aggregates the same-week daily bars into one bar", async () => {
  stubFetch();
  renderPage();
  await selectAAPL();
  await waitFor(() => expect(chartStub.setDataLoader).toHaveBeenCalled());

  fireEvent.click(screen.getByRole("button", { name: "周" }));

  await waitFor(() => {
    const received = lastLoadedBars();
    expect(received).toHaveLength(1);
  });
  const received = lastLoadedBars();
  expect(received[0]).toMatchObject({ open: 1, close: 2, high: 2.5, low: 0.5, volume: 300 });
});

test("clicking a main-pane indicator toggle creates it, clicking again removes it", async () => {
  stubFetch();
  renderPage();
  await selectAAPL();
  await waitFor(() => expect(chartStub.setDataLoader).toHaveBeenCalled());

  const maToggle = screen.getByRole("button", { name: "MA" });
  fireEvent.click(maToggle);
  expect(chartStub.createIndicator).toHaveBeenCalledWith(
    { name: "MA", id: "main-MA" },
    { isStack: true, pane: { id: "candle_pane" } },
  );
  expect(maToggle).toHaveAttribute("aria-pressed", "true");

  fireEvent.click(maToggle);
  expect(chartStub.removeIndicator).toHaveBeenCalledWith({ id: "main-MA" });
  expect(maToggle).toHaveAttribute("aria-pressed", "false");
});

test("enabling MA then EMA stacks both main-pane indicators — no removeIndicator in between", async () => {
  stubFetch();
  renderPage();
  await selectAAPL();
  await waitFor(() => expect(chartStub.setDataLoader).toHaveBeenCalled());

  const callsBeforeToggles = chartStub.createIndicator.mock.calls.length;

  fireEvent.click(screen.getByRole("button", { name: "MA" }));
  fireEvent.click(screen.getByRole("button", { name: "EMA" }));

  expect(chartStub.createIndicator).toHaveBeenNthCalledWith(
    callsBeforeToggles + 1,
    { name: "MA", id: "main-MA" },
    { isStack: true, pane: { id: "candle_pane" } },
  );
  expect(chartStub.createIndicator).toHaveBeenNthCalledWith(
    callsBeforeToggles + 2,
    { name: "EMA", id: "main-EMA" },
    { isStack: true, pane: { id: "candle_pane" } },
  );
  // The bug this guards against: a non-stack create wipes every other indicator
  // already in the candle pane — so MA's chip would stay active while klinecharts
  // silently dropped it. No removeIndicator call should happen for either id.
  expect(chartStub.removeIndicator).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "MA" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", { name: "EMA" })).toHaveAttribute("aria-pressed", "true");
});

test("clicking a sub-pane indicator toggle creates it in its own pane", async () => {
  stubFetch();
  renderPage();
  await selectAAPL();
  await waitFor(() => expect(chartStub.setDataLoader).toHaveBeenCalled());

  fireEvent.click(screen.getByRole("button", { name: "MACD" }));
  expect(chartStub.createIndicator).toHaveBeenCalledWith(
    { name: "MACD", id: "sub-MACD" },
    { pane: { id: "pane-MACD" } },
  );
});

test("drawing toolbar creates overlays and clear-all removes them", async () => {
  stubFetch();
  renderPage();
  await selectAAPL();

  fireEvent.click(screen.getByRole("button", { name: "水平线" }));
  expect(chartStub.createOverlay).toHaveBeenCalledWith("horizontalStraightLine");

  fireEvent.click(screen.getByRole("button", { name: "清除" }));
  expect(chartStub.removeOverlay).toHaveBeenCalled();
});

test("unmounting disposes the chart", async () => {
  stubFetch();
  const { unmount } = renderPage();
  await selectAAPL();
  unmount();
  expect(disposeMock).toHaveBeenCalledTimes(1);
});
