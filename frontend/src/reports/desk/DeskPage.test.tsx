import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import * as client from "../../api/client";
import { DeskPage } from "./DeskPage";

function renderPage() {
  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <DeskPage />
    </QueryClientProvider>,
  );
}

test("renders health bar, DecayReport fields, and ReportCard", async () => {
  vi.spyOn(client, "deskHealthQueryOptions").mockReturnValue({
    queryKey: ["desk-health"],
    queryFn: async () => ({
      hours: 24,
      total: 3,
      by_kind: { decay: 1, routine: 2 },
      by_level: { info: 1, warn: 1, error: 1, other: 0 },
      decay_path: "research/ops/decay_alerts.jsonl",
      routine_path: "research/ops/routine_alerts.jsonl",
    }),
  } as unknown as ReturnType<typeof client.deskHealthQueryOptions>);

  vi.spyOn(client, "deskDecayQueryOptions").mockReturnValue({
    queryKey: ["desk-decay", "demo_book"],
    queryFn: async () => ({
      book_id: "demo_book",
      verdict: "fail",
      who_loses: "OOS Sharpe eroded",
      next_action: "archive REJECT — edge decayed",
      blocked_by: ["oos_decay"],
      decay_ratio: 0.3,
      source: "decay_alerts",
    }),
  } as unknown as ReturnType<typeof client.deskDecayQueryOptions>);

  vi.spyOn(client, "deskReportCardQueryOptions").mockReturnValue({
    queryKey: ["desk-report-card", "mom_12_1"],
    queryFn: async () => ({
      family: "mom_12_1",
      verdict: "PASS",
      mechanism: "12-1 momentum",
      who_loses: "edge claim holds",
      n_trials: 12,
      blocked_by: [],
      next_action: "OK — continue track",
    }),
  } as unknown as ReturnType<typeof client.deskReportCardQueryOptions>);

  renderPage();

  await waitFor(() => expect(screen.getByText(/3 alerts/)).toBeInTheDocument());
  expect(screen.getByText(/error 1/)).toBeInTheDocument();
  await waitFor(() => expect(screen.getByText("OOS Sharpe eroded")).toBeInTheDocument());
  expect(screen.getByText("archive REJECT — edge decayed")).toBeInTheDocument();
  await waitFor(() => expect(screen.getByText("12-1 momentum")).toBeInTheDocument());
  expect(screen.getByText("OK — continue track")).toBeInTheDocument();
});
