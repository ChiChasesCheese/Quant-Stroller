import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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
  attribution_cum_raw: {
    index: ["2004-01-02"],
    series: { total: [0.9], factor: [0.7], specific: [0.2] },
  },
  by_factor: { index: ["2004-01-02"], series: { mom: [0], value: [0] } },
  by_factor_raw: { index: ["2004-01-02"], series: { mom: [0.5], value: [0.4] } },
  factor_cov: {
    labels: ["mom", "value"],
    matrix: [
      [0.04, 0.2],
      [0.2, 0.09],
    ],
  },
  factor_corr: {
    labels: ["mom", "value"],
    matrix: [
      [1, 0.33],
      [0.33, 1],
    ],
  },
  transient: null,
};

function renderPage() {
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
}

test("renders header metrics from the query result", async () => {
  renderPage();

  await waitFor(() => expect(screen.getByText("40.0%")).toBeInTheDocument());
  expect(screen.getByText(/universe 3 names/)).toBeInTheDocument();
});

test("heatmap defaults to correlation (diagonal 1) and toggles to covariance", async () => {
  renderPage();

  await waitFor(() => expect(screen.getByText(/因子相关系数/)).toBeInTheDocument());
  // correlation diagonal (both cells) renders as 1.00e+0.
  expect(screen.getAllByText((1).toExponential(2))).toHaveLength(2);
  expect(screen.queryByText((0.04).toExponential(2))).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "协方差" }));

  expect(screen.getByText(/因子协方差 F/)).toBeInTheDocument();
  expect(screen.getByText((0.04).toExponential(2))).toBeInTheDocument();
});

test("neutralization toggle swaps attribution series to the raw (un-neutralized) book", async () => {
  renderPage();

  await waitFor(() => expect(screen.getByText("40.0%")).toBeInTheDocument());
  // neutralized (default) attribution series is all zeros — the raw total (0.9) isn't shown yet.
  expect(screen.queryByText(/中性化 off,原始 book/)).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "中性化 off" }));

  expect(screen.getByText(/中性化 off,原始 book/)).toBeInTheDocument();
  expect(screen.getByText(/每因子累计 PnL\(中性化 off\)/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "中性化 on" }));
  expect(screen.queryByText(/中性化 off,原始 book/)).not.toBeInTheDocument();
});
