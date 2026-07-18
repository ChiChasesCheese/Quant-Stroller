import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import type { InsightsResponse } from "../../api/client";
import * as client from "../../api/client";
import { InsightsPage } from "./InsightsPage";

const SAMPLE: InsightsResponse = {
  table: {
    columns: [
      "date",
      "tier",
      "category",
      "origin",
      "title",
      "body",
      "source",
      "next_action",
      "module",
      "ticket_id",
    ],
    rows: [
      [
        "2026-07-08",
        1,
        "data_axis",
        "curated",
        "EODHD 升档拉 earnings",
        "PEAD 线卡的是数据",
        "session:x",
        "拉一月 All-In-One earnings",
        "data",
        "",
      ],
      [
        "2026-07-08",
        3,
        "formula_space",
        "auto:arxiv",
        "Yet another momentum paper",
        "",
        "https://arxiv.org/abs/1",
        "",
        "",
        "",
      ],
      [
        "2026-07-07",
        2,
        "execution",
        "auto:github",
        "lob-simulator",
        "impact model",
        "https://github.com/x",
        "",
        "",
        "",
      ],
    ],
  },
  categories: [
    {
      key: "capacity_niche",
      label: "容量角落",
      tier: 1,
      what_to_look_for: "微盘",
      rationale: "庇护所",
    },
    {
      key: "data_axis",
      label: "新数据轴",
      tier: 1,
      what_to_look_for: "新数据集",
      rationale: "输入>变换",
    },
    {
      key: "structure_window",
      label: "结构变化窗口",
      tier: 1,
      what_to_look_for: "规则变更",
      rationale: "重置竞争",
    },
    {
      key: "execution",
      label: "执行层",
      tier: 2,
      what_to_look_for: "成本",
      rationale: "省5bps=alpha",
    },
    {
      key: "who_knows_what",
      label: "谁知道什么",
      tier: 2,
      what_to_look_for: "13F/JD",
      rationale: "可知捷径",
    },
    {
      key: "formula_space",
      label: "公式空间(存档)",
      tier: 3,
      what_to_look_for: "新因子论文",
      rationale: "发表即衰减",
    },
  ],
  days: ["2026-07-08", "2026-07-07"],
};

afterEach(() => {
  vi.restoreAllMocks();
});

function renderPage() {
  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <InsightsPage />
    </QueryClientProvider>,
  );
}

function mockInsights() {
  vi.spyOn(client, "insightsQueryOptions").mockReturnValue({
    queryKey: ["insights"],
    queryFn: async () => SAMPLE,
  } as unknown as ReturnType<typeof client.insightsQueryOptions>);
}

test("shows methodology cards and the latest day grouped by tier", async () => {
  mockInsights();
  renderPage();

  await waitFor(() => expect(screen.getByText(/方法论:edge 在哪找/)).toBeInTheDocument());
  expect(screen.getByText("新数据轴")).toBeInTheDocument();
  expect(screen.getAllByText(/发表即衰减/).length).toBeGreaterThan(0);
  // 默认最新一天:tier1 curated 条目可见,前一天的 execution 条目不可见
  expect(screen.getByText("EODHD 升档拉 earnings")).toBeInTheDocument();
  expect(screen.queryByText("lob-simulator")).not.toBeInTheDocument();
});

test("curated next_action card can file a ticket", async () => {
  mockInsights();
  const fileTicket = vi.spyOn(client, "fileInsightTicket").mockResolvedValue({
    insight_id: "abc123",
    ticket_id: "qs-frb",
  });
  renderPage();

  await waitFor(() => expect(screen.getByText("拉一月 All-In-One earnings")).toBeInTheDocument());
  expect(screen.getByText("下一步")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "建票" }));

  await waitFor(() =>
    expect(fileTicket).toHaveBeenCalledWith({
      date: "2026-07-08",
      origin: "curated",
      title: "EODHD 升档拉 earnings",
      source: "session:x",
    }),
  );
});

test("switching day shows that day's insights", async () => {
  mockInsights();
  renderPage();

  await waitFor(() => expect(screen.getByText("EODHD 升档拉 earnings")).toBeInTheDocument());
  fireEvent.click(screen.getByRole("button", { name: "2026-07-07" }));

  expect(screen.getByText("lob-simulator")).toBeInTheDocument();
  expect(screen.queryByText("EODHD 升档拉 earnings")).not.toBeInTheDocument();
});
