import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { MacroResponse } from "../../api/client";
import { MacroPage } from "./MacroPage";
import * as client from "../../api/client";
import { vi } from "vitest";

const SAMPLE: MacroResponse = {
  available: ["VIX", "UST10Y", "UST3M", "DXY", "HYG", "LQD", "SPX"],
  panel: {
    index: ["2026-01-02", "2026-01-05"],
    series: { VIX: [14.2, 15.1], UST10Y: [4.2, 4.25], UST3M: [5.1, 5.12] },
  },
  term_spread: {
    index: ["2026-01-02", "2026-01-05"],
    series: { term_spread: [-0.9, -0.87] },
  },
};

test("renders the panel and term-spread charts from the query result", async () => {
  vi.spyOn(client, "macroQueryOptions").mockReturnValue({
    queryKey: ["macro", "VIX,UST10Y,UST3M"],
    queryFn: async () => SAMPLE,
  } as unknown as ReturnType<typeof client.macroQueryOptions>);

  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <MacroPage />
    </QueryClientProvider>
  );

  await waitFor(() => expect(screen.getByText("期限利差 (UST10Y − UST3M)")).toBeInTheDocument());
  expect(screen.getByText("宏观系列")).toBeInTheDocument();
  expect(document.querySelectorAll(".recharts-responsive-container").length).toBe(2);
  expect(screen.getByRole("checkbox", { name: "VIX" })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: "DXY" })).not.toBeChecked();
});

test("shows an empty-state message when no series are selected", async () => {
  vi.spyOn(client, "macroQueryOptions").mockReturnValue({
    queryKey: ["macro", ""],
    queryFn: async (): Promise<MacroResponse> => ({
      available: SAMPLE.available,
      panel: { index: [], series: {} },
      term_spread: null,
    }),
  } as unknown as ReturnType<typeof client.macroQueryOptions>);

  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <MacroPage />
    </QueryClientProvider>
  );

  await waitFor(() =>
    expect(screen.getByText("选择至少一个系列以查看图表。")).toBeInTheDocument()
  );
});
