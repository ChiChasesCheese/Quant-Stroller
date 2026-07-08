import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import type { EnsembleResponse } from "../../api/client";
import * as client from "../../api/client";
import { EnsemblePage } from "./EnsemblePage";

const SAMPLE: EnsembleResponse = {
  equity: {
    index: ["2026-01-02", "2026-01-05"],
    series: { combo: [1.0, 1.01], momentum: [1.0, 1.02], reversal: [1.0, 0.99] },
  },
  blend_weights: {
    index: ["2026-01-02", "2026-01-05"],
    series: { momentum: [0.6, 0.62], reversal: [0.4, 0.38] },
  },
  target_top: {
    labels: ["AAPL", "MSFT", "NVDA"],
    values: [0.05, -0.04, 0.03],
  },
  sum_w: 0.001,
  gross: 0.42,
};

test("renders equity, blend weights and target book charts from the query result", async () => {
  vi.spyOn(client, "ensembleQueryOptions").mockReturnValue({
    queryKey: ["ensemble", 252, 252],
    queryFn: async () => SAMPLE,
  } as unknown as ReturnType<typeof client.ensembleQueryOptions>);

  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <EnsemblePage />
    </QueryClientProvider>,
  );

  await waitFor(() =>
    expect(screen.getByText("累计净值:单信号 vs 集成 combo")).toBeInTheDocument(),
  );
  expect(screen.getByText("跨信号合成权重(因果)")).toBeInTheDocument();
  expect(screen.getByText("优化器目标持仓 top15,±5% 上限")).toBeInTheDocument();
  expect(document.querySelectorAll(".recharts-responsive-container").length).toBe(3);
  expect(screen.getByText(/Σw = 0.001/)).toBeInTheDocument();
  expect(screen.getByText(/gross = 0.42/)).toBeInTheDocument();

  expect(screen.getByRole("combobox", { name: "lookback" })).toHaveValue("252");
  expect(screen.getByRole("combobox", { name: "window" })).toHaveValue("252");
});

test("shows a loading state before data arrives", async () => {
  vi.spyOn(client, "ensembleQueryOptions").mockReturnValue({
    queryKey: ["ensemble", 252, 252],
    queryFn: () => new Promise<EnsembleResponse>(() => {}),
  } as unknown as ReturnType<typeof client.ensembleQueryOptions>);

  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <EnsemblePage />
    </QueryClientProvider>,
  );

  expect(screen.getByText(/计算中/)).toBeInTheDocument();
});
