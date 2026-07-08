import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import type { FactorLabResponse } from "../../api/client";
import * as client from "../../api/client";
import { FactorLabPage } from "./FactorLabPage";

const SAMPLE: FactorLabResponse = {
  n_names: 3,
  start: "2004-01-02",
  end: "2026-06-30",
  factor_names: ["mom", "value"],
  summary: { total: 1, factor: 0.4, specific: 0.6, factor_share: 0.4 },
  deployability: { annual_turnover: 5, capacity_usd: 1e7 },
  decay_gate: "pass",
  attribution_cum: {
    index: ["2004-01-02"],
    series: { total: [0], factor: [0], specific: [0] },
  },
  by_factor: { index: ["2004-01-02"], series: { mom: [0], value: [0] } },
  factor_cov: {
    labels: ["mom", "value"],
    matrix: [
      [1, 0.2],
      [0.2, 1],
    ],
  },
  transient: null,
};

test("renders header metrics from the query result", async () => {
  vi.spyOn(client, "factorLabQueryOptions").mockReturnValue({
    queryKey: ["factor-lab", "ols", 252],
    queryFn: async () => SAMPLE,
  } as unknown as ReturnType<typeof client.factorLabQueryOptions>);

  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <FactorLabPage />
    </QueryClientProvider>,
  );

  await waitFor(() => expect(screen.getByText("40.0%")).toBeInTheDocument());
  expect(screen.getByText(/universe 3 names/)).toBeInTheDocument();
});
