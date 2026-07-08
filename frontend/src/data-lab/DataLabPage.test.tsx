import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";

vi.mock("./perspective-loader", () => ({
  loadPerspective: async () => ({
    table: async () => ({ delete: vi.fn() }),
  }),
}));

const arrowCalls: Array<[string, Record<string, string | undefined>]> = [];
vi.mock("../api/arrow", () => ({
  fetchArrowBuffer: async (path: string, params: Record<string, string | undefined>) => {
    arrowCalls.push([path, params]);
    return new ArrayBuffer(8);
  },
}));

import { DataLabPage } from "./DataLabPage";

const CATALOG = {
  datasets: [
    {
      id: "bars",
      title: "单标的日线(committed 基线)",
      kind: "bars",
      available: true,
      unavailable_reason: null,
      market: null,
    },
    {
      id: "panel.us_stock",
      title: "US L2 面板(lake + SP500 PIT)",
      kind: "panel",
      available: false,
      unavailable_reason: "lake root not present",
      market: "us.stock",
    },
  ],
};

const SYMBOLS = {
  symbols: [{ symbol: "us.stock.AAPL", start: "2004-01-02", end: "2026-07-02" }],
};

function stubFetch() {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = input instanceof Request ? input.url : String(input);
      const body = url.includes("/api/data/catalog") ? CATALOG : SYMBOLS;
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
      <DataLabPage />
    </QueryClientProvider>,
  );
}

test("renders the catalog with unavailable datasets disabled and reasoned", async () => {
  stubFetch();
  renderPage();

  await waitFor(() => expect(screen.getByText(/单标的日线/)).toBeInTheDocument());
  const unavailable = screen.getByText(/US L2 面板/).closest("button");
  expect(unavailable).toBeDisabled();
  expect(unavailable).toHaveAttribute("title", expect.stringContaining("lake root"));
});

test("loading a symbol slice requests the bars arrow endpoint with the window", async () => {
  stubFetch();
  renderPage();
  await waitFor(() => expect(screen.getByText(/单标的日线/)).toBeInTheDocument());

  const { fireEvent } = await import("@testing-library/react");
  fireEvent.change(screen.getByPlaceholderText(/搜索 symbol/), {
    target: { value: "aapl" },
  });
  await waitFor(() => expect(screen.getByText("us.stock.AAPL")).toBeInTheDocument());
  fireEvent.click(screen.getByText("us.stock.AAPL"));
  fireEvent.change(screen.getByLabelText("start"), { target: { value: "2020-01-01" } });
  fireEvent.change(screen.getByLabelText("end"), { target: { value: "2020-06-30" } });
  fireEvent.click(screen.getByText("加载切片"));

  await waitFor(() => expect(arrowCalls.length).toBeGreaterThan(0));
  const [path, params] = arrowCalls[arrowCalls.length - 1];
  expect(path).toBe("/api/data/bars");
  expect(params).toMatchObject({
    symbol: "us.stock.AAPL",
    start: "2020-01-01",
    end: "2020-06-30",
  });
});
