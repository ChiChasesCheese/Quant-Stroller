import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { App } from "./App";
import { REPORTS } from "./reports/registry";

test("sidebar renders every registered report plus the data and architecture groups", () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/reports/changelog"]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );

  for (const r of REPORTS) {
    expect(screen.getByRole("link", { name: r.label })).toBeInTheDocument();
  }
  expect(screen.getByRole("link", { name: "数据工作台" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "K 线" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "架构 / API 文档" })).toBeInTheDocument();
});
