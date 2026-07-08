import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import type { BacktestResponse, DataHealthResponse, SymbolsResponse } from "../../api/client";
import * as client from "../../api/client";
import { MarketPage } from "./MarketPage";

const BACKTEST_SAMPLE: BacktestResponse = {
  equity: {
    index: ["2026-01-02", "2026-01-05", "2026-01-06"],
    series: { equity: [1.0, 1.01, 0.99] },
  },
  summary: {
    total_return: 0.1234,
    cagr: 0.2,
    sharpe: 1.23,
    sortino: 1.5,
    max_drawdown: -0.08,
  },
};

const HEALTH_SAMPLE: DataHealthResponse = {
  table: {
    columns: ["symbol", "verdict", "n_bars"],
    rows: [
      ["us.stock.AAPL", "ok", 5000],
      ["us.stock.MO", "fail", 4000],
    ],
  },
  n_ok: 1,
};

const SYMBOLS_SAMPLE: SymbolsResponse = {
  symbols: [{ symbol: "us.stock.AAPL", start: "2004-01-02", end: "2026-07-02" }],
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MarketPage />
    </QueryClientProvider>,
  );
}

function mockClient() {
  vi.spyOn(client, "symbolsQueryOptions").mockReturnValue({
    queryKey: ["data-symbols", "bars", ""],
    queryFn: async () => SYMBOLS_SAMPLE,
  } as unknown as ReturnType<typeof client.symbolsQueryOptions>);

  vi.spyOn(client, "backtestQueryOptions").mockReturnValue({
    queryKey: ["market-backtest", "us.stock.AAPL", 20, 50],
    queryFn: async () => BACKTEST_SAMPLE,
  } as unknown as ReturnType<typeof client.backtestQueryOptions>);

  vi.spyOn(client, "dataHealthQueryOptions").mockReturnValue({
    queryKey: ["market-health"],
    queryFn: async () => HEALTH_SAMPLE,
  } as unknown as ReturnType<typeof client.dataHealthQueryOptions>);
}

test("does not run the backtest until the button is clicked", async () => {
  mockClient();
  renderPage();

  expect(screen.queryByText("Total return")).not.toBeInTheDocument();

  fireEvent.click(screen.getByText("跑 SMA 交叉回测"));

  await waitFor(() => expect(screen.getByText("Total return")).toBeInTheDocument());
  expect(screen.getByText("12.34%")).toBeInTheDocument();
  expect(screen.getByText("20.00%")).toBeInTheDocument();
  expect(screen.getByText("1.23")).toBeInTheDocument();
  expect(screen.getByText("1.50")).toBeInTheDocument();
  expect(screen.getByText("-8.00%")).toBeInTheDocument();
  expect(document.querySelectorAll(".recharts-responsive-container").length).toBe(1);
});

test("shows an inline error and does not run when fast >= slow", async () => {
  mockClient();
  renderPage();

  fireEvent.change(screen.getByLabelText("fast"), { target: { value: "50" } });
  fireEvent.change(screen.getByLabelText("slow"), { target: { value: "20" } });
  fireEvent.click(screen.getByText("跑 SMA 交叉回测"));

  await waitFor(() => expect(screen.getByText(/fast 必须/)).toBeInTheDocument());
  expect(screen.queryByText("Total return")).not.toBeInTheDocument();
});

test("runs the data-health audit on click and renders the table + ok count", async () => {
  mockClient();
  renderPage();

  expect(screen.queryByText(/ok$/)).not.toBeInTheDocument();

  fireEvent.click(screen.getByText("跑数据健康审计"));

  await waitFor(() => expect(screen.getByText(/2 symbols · 1 ok/)).toBeInTheDocument());
  expect(screen.getByText("us.stock.AAPL")).toBeInTheDocument();
  expect(screen.getByText("us.stock.MO")).toBeInTheDocument();
  expect(screen.getByText("fail")).toBeInTheDocument();
});

test("searching a symbol shows matches and selecting one fills the symbol field", async () => {
  mockClient();
  renderPage();

  fireEvent.change(screen.getByPlaceholderText(/搜索 symbol/), { target: { value: "aapl" } });
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "us.stock.AAPL" })).toBeInTheDocument(),
  );
  fireEvent.click(screen.getByRole("button", { name: "us.stock.AAPL" }));

  expect(screen.getByLabelText("symbol")).toHaveValue("us.stock.AAPL");
  // selecting a match clears the search query, so the match list closes
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "us.stock.AAPL" })).not.toBeInTheDocument(),
  );
});
