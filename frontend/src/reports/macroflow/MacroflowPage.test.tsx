import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import type { MacroflowLatestResponse, MacroflowPanelResponse } from "../../api/client";
import * as client from "../../api/client";
import { MacroflowPage } from "./MacroflowPage";

const PANEL: MacroflowPanelResponse = {
  groups: {
    liquidity: ["netliq_chg_63", "tga_chg_21"],
    money: ["gm2_chg_252"],
  },
  panel: {
    index: ["2026-01-02", "2026-01-05"],
    series: { netliq_chg_63: [0.01, 0.02], gm2_chg_252: [0.07, 0.071] },
  },
};

const LATEST: MacroflowLatestResponse = {
  run_id: "local_cpu_20260823",
  generated_at: "2026-08-23T04:00:00Z",
  latest_date: "2026-08-21",
  sample: { start: "2003-01-02", end: "2026-08-21", n_days: 5678 },
  n_trials: 21,
  models: ["ridge", "lightgbm", "mlp"],
  metrics: [
    {
      model: "ridge",
      target: "spx",
      n_oos: 3659,
      years: 15,
      r2_oos: -0.307,
      ic: -0.009,
      ic_nonoverlap: -0.059,
      hit_rate: 0.542,
      ic_years_positive: 0.6,
    },
    {
      model: "ridge",
      target: "spx_fwd_rv",
      n_oos: 3659,
      years: 15,
      r2_oos: -0.61,
      ic: 0.412,
      ic_nonoverlap: 0.395,
      hit_rate: 0.992,
      ic_years_positive: 1.0,
    },
  ],
  yearly_ic: {},
  importance: { "ridge|spx": { netliq_chg_63: 0.4, gm2_chg_252: 0.2 } },
  latest_features: { netliq_chg_63: 0.018, gm2_chg_252: 0.071 },
  latest_predictions: { "ridge|spx": 0.0012 },
  target_names: { spx: "US equity forward return", spx_fwd_rv: "SPX forward realized vol" },
  corr: null,
};

function mockApi(panel = PANEL, latest = LATEST) {
  vi.spyOn(client, "macroflowPanelQueryOptions").mockReturnValue({
    queryKey: ["macroflow-panel", "x"],
    queryFn: async () => panel,
  } as unknown as ReturnType<typeof client.macroflowPanelQueryOptions>);
  vi.spyOn(client, "macroflowLatestQueryOptions").mockReturnValue({
    queryKey: ["macroflow-latest"],
    queryFn: async () => latest,
  } as unknown as ReturnType<typeof client.macroflowLatestQueryOptions>);
}

function renderPage() {
  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <MacroflowPage />
    </QueryClientProvider>,
  );
}

test("renders the feature chart and the OOS metric matrix", async () => {
  mockApi();
  renderPage();

  await waitFor(() => expect(screen.getByText("流动性特征")).toBeInTheDocument());
  expect(document.querySelectorAll(".recharts-responsive-container").length).toBeGreaterThan(0);
  expect(screen.getByText("样本外指标 (模型 × 目标)")).toBeInTheDocument();
  // the verdict banner also names the control target, so assert on the table row itself
  expect(screen.getByTestId("row-ridge-spx_fwd_rv")).toHaveTextContent("spx_fwd_rv");
  expect(screen.getByText(/n_trials\s*=\s*21/)).toBeInTheDocument();
  expect(screen.getByText(/收益侧全 REJECT/)).toBeInTheDocument();
});

test("keeps the 28-feature selector collapsed so it does not bury the page", async () => {
  mockApi();
  renderPage();

  // 28 features rendered as an always-open checkbox list pushed the chart a full screen down
  await waitFor(() => expect(screen.getByText("流动性特征")).toBeInTheDocument()); // data loaded
  expect(screen.getByTestId("feature-picker")).not.toHaveAttribute("open");
  expect(screen.getByText(/已选 6 \/ 3/)).toBeInTheDocument();
});

test("marks the volatility control row apart from the return targets", async () => {
  mockApi();
  renderPage();

  await waitFor(() => expect(screen.getByTestId("row-ridge-spx_fwd_rv")).toBeInTheDocument());
  expect(screen.getByTestId("row-ridge-spx_fwd_rv")).toHaveAttribute("data-control", "true");
  expect(screen.getByTestId("row-ridge-spx")).toHaveAttribute("data-control", "false");
});

test("shows the untrained empty state when no snapshot has been published", async () => {
  mockApi(PANEL, { ...LATEST, run_id: null, metrics: [], latest_date: null });
  renderPage();

  await waitFor(() => expect(screen.getByText(/尚未发布模型快照/)).toBeInTheDocument());
});

test("shows the latest feature snapshot values", async () => {
  mockApi();
  renderPage();

  await waitFor(() => expect(screen.getByText("最新读数")).toBeInTheDocument());
  // the feature name also labels a checkbox in the selector, so assert on the value
  expect(screen.getByText("+0.018")).toBeInTheDocument();
  expect(screen.getByText("+0.071")).toBeInTheDocument();
  expect(screen.getByText("2026-08-21")).toBeInTheDocument();
});
