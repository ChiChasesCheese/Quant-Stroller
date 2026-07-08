import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import type { ChangelogResponse } from "../../api/client";
import * as client from "../../api/client";
import { ChangelogPage } from "./ChangelogPage";

function renderPage() {
  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <ChangelogPage />
    </QueryClientProvider>,
  );
}

test("renders the changelog markdown when present", async () => {
  const SAMPLE: ChangelogResponse = {
    markdown: "# Changelog\n\n## 2026-07-07\n\n- 加了点东西",
    present: true,
  };
  vi.spyOn(client, "changelogQueryOptions").mockReturnValue({
    queryKey: ["changelog"],
    queryFn: async () => SAMPLE,
  } as unknown as ReturnType<typeof client.changelogQueryOptions>);

  renderPage();

  await waitFor(() => expect(screen.getByText("加了点东西")).toBeInTheDocument());
  expect(document.querySelector(".markdown")).not.toBeNull();
});

test("shows an empty-state message when the changelog file is absent", async () => {
  const ABSENT: ChangelogResponse = { markdown: "", present: false };
  vi.spyOn(client, "changelogQueryOptions").mockReturnValue({
    queryKey: ["changelog"],
    queryFn: async () => ABSENT,
  } as unknown as ReturnType<typeof client.changelogQueryOptions>);

  renderPage();

  await waitFor(() =>
    expect(screen.getByText(/docs\/changelog\.md 不在此部署里/)).toBeInTheDocument(),
  );
});
