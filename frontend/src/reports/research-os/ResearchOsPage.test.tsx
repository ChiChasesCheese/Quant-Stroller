import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import * as client from "../../api/client";
import { ResearchOsPage } from "./ResearchOsPage";

function renderPage() {
  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <ResearchOsPage />
    </QueryClientProvider>,
  );
}

test("renders triage depth, recent runs, and promote funnel", async () => {
  vi.spyOn(client, "researchOsQueryOptions").mockReturnValue({
    queryKey: ["research-os"],
    queryFn: async () => ({
      triage: {
        queue_depth: 2,
        raw_count: 3,
        verdict_count: 1,
        verdicts_by_decision: { reject: 1 },
      },
      recent_runs: [
        {
          kind: "jungle",
          label: "aj_mine_fixture",
          family: "cn",
          verdict: "",
          pass_count: 1,
          reject_count: 1,
          path: "research/aj_mine_fixture.json",
        },
        {
          kind: "queue",
          label: "aq_mom_1",
          family: "aq_mom",
          verdict: "REJECT",
          pass_count: 0,
          reject_count: 1,
          path: "",
        },
      ],
      promote: {
        candidates: 3,
        research_pass: 2,
        research_reject: 1,
        confirmed: 1,
      },
    }),
  } as unknown as ReturnType<typeof client.researchOsQueryOptions>);

  renderPage();

  await waitFor(() => expect(screen.getByText(/depth 2/)).toBeInTheDocument());
  expect(screen.getByText(/raw 3/)).toBeInTheDocument();
  await waitFor(() => expect(screen.getByText("aj_mine_fixture")).toBeInTheDocument());
  expect(screen.getByText("aq_mom")).toBeInTheDocument();
  await waitFor(() => expect(screen.getByText(/3 candidates/)).toBeInTheDocument());
  expect(screen.getByText(/confirmed 1/)).toBeInTheDocument();
});

test("renders empty-state copy when projection is zeroed", async () => {
  vi.spyOn(client, "researchOsQueryOptions").mockReturnValue({
    queryKey: ["research-os-empty"],
    queryFn: async () => ({
      triage: {
        queue_depth: 0,
        raw_count: 0,
        verdict_count: 0,
        verdicts_by_decision: {},
      },
      recent_runs: [],
      promote: {
        candidates: 0,
        research_pass: 0,
        research_reject: 0,
        confirmed: 0,
      },
    }),
  } as unknown as ReturnType<typeof client.researchOsQueryOptions>);

  renderPage();

  await waitFor(() => expect(screen.getByText(/空态 — 无 raw ideas/)).toBeInTheDocument());
  expect(screen.getByText(/无 jungle JSON/)).toBeInTheDocument();
  expect(screen.getByText(/无 family=promotion/)).toBeInTheDocument();
});
