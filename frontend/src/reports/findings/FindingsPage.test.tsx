import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import type { FindingsResponse } from "../../api/client";
import * as client from "../../api/client";
import { FindingsPage } from "./FindingsPage";

const SAMPLE: FindingsResponse = {
  table: {
    columns: ["方向", "结论", "状态", "关键数字"],
    rows: [
      ["跨截面动量 L/S", "US/A股/crypto 全被套利掉", "REJECT(DSR)", "US 0.04"],
      ["日内 per-minute", "样本饥饿 + 成本墙", "REJECT", "别做 per-minute"],
    ],
  },
  notes_md: "延伸阅读:文档站 **深入理解 quant**。",
};

function renderPage() {
  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <FindingsPage />
    </QueryClientProvider>,
  );
}

test("renders the findings table and the trailing notes markdown", async () => {
  vi.spyOn(client, "findingsQueryOptions").mockReturnValue({
    queryKey: ["findings"],
    queryFn: async () => SAMPLE,
  } as unknown as ReturnType<typeof client.findingsQueryOptions>);

  renderPage();

  await waitFor(() => expect(screen.getByText("跨截面动量 L/S")).toBeInTheDocument());
  expect(screen.getByText("日内 per-minute")).toBeInTheDocument();
  expect(screen.getByText(/诚实研究记录/)).toBeInTheDocument();
  expect(document.querySelector(".markdown")).not.toBeNull();
  expect(screen.getByText(/深入理解 quant/)).toBeInTheDocument();
});
