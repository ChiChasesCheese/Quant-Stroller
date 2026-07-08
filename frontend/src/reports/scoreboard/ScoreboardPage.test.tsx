import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import type { ScoreboardResponse } from "../../api/client";
import * as client from "../../api/client";
import { ScoreboardPage } from "./ScoreboardPage";

// Two stacks only (alpha + overlay, no book) — exercises both the segmentation
// (each stack gets its own headed table) and the omit-empty-groups rule (no "book" heading).
const SAMPLE: ScoreboardResponse = {
  scoreboard: {
    columns: ["stack", "family", "sharpe", "verdict", "blocked_by", "n_runs"],
    rows: [
      ["alpha", "mom_12_1", 1.2, "PASS", "-", 5],
      ["alpha", "quality_roe", 0.4, "FAIL", "deflated_sharpe", 2],
      ["overlay", "macro_vol_target", 0.8, "PASS", "-", 3],
    ],
  },
  counts: { runs: 10, families: 3, passes: 2 },
  staged_report_md: "# Alpha 扫描分阶段报告\n\n已入账实验 10 条。",
  vault_factors: {
    columns: ["factor_id", "recipe", "universe", "rank_ic"],
    rows: [["f1", "Rank($close, 20)", "us_dev", 0.05]],
  },
  vault_strategies: {
    columns: ["strategy_id", "factor_ids", "sharpe", "verdict"],
    rows: [["s1", "combo(f1)", 1.1, "PASS"]],
  },
  vault_curves: {
    index: ["2026-01-02", "2026-01-05"],
    series: { s1: [1.0, 1.01] },
  },
};

function renderPage() {
  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <ScoreboardPage />
    </QueryClientProvider>,
  );
}

test("segments the scoreboard into per-stack headed tables and omits empty stacks", async () => {
  vi.spyOn(client, "scoreboardQueryOptions").mockReturnValue({
    queryKey: ["scoreboard"],
    queryFn: async () => SAMPLE,
  } as unknown as ReturnType<typeof client.scoreboardQueryOptions>);

  renderPage();

  await waitFor(() => expect(screen.getByText(/alpha \(预测 edge\)/)).toBeInTheDocument());
  expect(screen.getByText(/overlay \(风险覆盖/)).toBeInTheDocument();
  expect(screen.queryByText(/^book \(组合\)/)).not.toBeInTheDocument();

  // per-stack counts, never one merged pass count
  expect(screen.getByText(/mom_12_1/)).toBeInTheDocument();
  expect(screen.getByText(/macro_vol_target/)).toBeInTheDocument();

  // headline counts caption
  expect(screen.getByText(/families/)).toBeInTheDocument();

  // vault section
  expect(screen.getByText("f1")).toBeInTheDocument();
  expect(screen.getAllByText("s1").length).toBeGreaterThan(0);
  expect(document.querySelectorAll(".recharts-responsive-container").length).toBeGreaterThan(0);
});

test("staged report renders inside a collapsible details/markdown block", async () => {
  vi.spyOn(client, "scoreboardQueryOptions").mockReturnValue({
    queryKey: ["scoreboard"],
    queryFn: async () => SAMPLE,
  } as unknown as ReturnType<typeof client.scoreboardQueryOptions>);

  renderPage();

  await waitFor(() => expect(screen.getByText("已入账实验 10 条。")).toBeInTheDocument());
  const details = document.querySelector("details");
  expect(details).not.toBeNull();
  expect(details?.querySelector(".markdown")).not.toBeNull();
});

test("shows empty states when the ledger and vault are both empty", async () => {
  const EMPTY: ScoreboardResponse = {
    scoreboard: { columns: [], rows: [] },
    counts: { runs: 0, families: 0, passes: 0 },
    staged_report_md: "",
    vault_factors: { columns: [], rows: [] },
    vault_strategies: { columns: [], rows: [] },
    vault_curves: { index: [], series: {} },
  };
  vi.spyOn(client, "scoreboardQueryOptions").mockReturnValue({
    queryKey: ["scoreboard"],
    queryFn: async () => EMPTY,
  } as unknown as ReturnType<typeof client.scoreboardQueryOptions>);

  renderPage();

  await waitFor(() => expect(screen.getByText(/账本为空/)).toBeInTheDocument());
  expect(screen.getAllByText(/暂无/).length).toBeGreaterThan(0);
});
