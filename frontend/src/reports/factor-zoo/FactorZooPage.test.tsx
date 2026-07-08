import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import type { FactorCatalogResponse } from "../../api/client";
import * as client from "../../api/client";
import { FactorZooPage } from "./FactorZooPage";

// Three rows across two origins/statuses — exercises the headline counts, the
// full-table render, and client-side narrowing via search + origin filter.
const COLS = [
  "id",
  "name",
  "family",
  "origin",
  "tags",
  "markets",
  "horizon",
  "status",
  "sharpe",
  "dsr_prob",
  "n_runs",
  "formula",
  "mechanism",
  "inputs",
  "source",
  "license",
  "published",
];

const SAMPLE: FactorCatalogResponse = {
  table: {
    columns: COLS,
    rows: [
      [
        "gen_bollinger_z_20",
        "布林Z分20日",
        "bollinger_z",
        "generator",
        "reversal,volatility",
        "us.stock,cn.stock",
        null,
        "REJECT",
        0.7,
        0.1,
        2,
        "-(close - mean)",
        "布林 z 分",
        "",
        "quant.alpha.generator",
        "in-house",
        "",
      ],
      [
        "wq101_alpha_003",
        "WQ101 Alpha#3",
        "alpha101",
        "alpha101",
        "correlation,volume",
        "us.stock,cn.stock",
        null,
        "untested",
        null,
        null,
        0,
        "(-1 * correlation(rank(open), rank(volume), 10))",
        "",
        "open_,volume",
        "ta_cn / Kakushadze 2016",
        "MIT",
        "",
      ],
      [
        "drif_daily_seq_21d",
        "Daily-return-sequence",
        "drif",
        "scouted",
        "reversal",
        "equity",
        21,
        "untested",
        null,
        null,
        0,
        "((close.shift(5)/close.shift(21)-1)).rank(axis=1)",
        "recent week reverses",
        "",
        "ssrn 6005614",
        "",
        "2026-01",
      ],
    ],
  },
  counts: {
    total: 3,
    tested: 1,
    untested: 2,
    passes: 0,
    origins: { generator: 1, alpha101: 1, scouted: 1 },
  },
  skipped_sources: { alpha191: "uv sync --extra alphas" },
};

function renderPage() {
  const qc = new QueryClient();
  render(
    <QueryClientProvider client={qc}>
      <FactorZooPage />
    </QueryClientProvider>,
  );
}

function mockCatalog() {
  vi.spyOn(client, "factorCatalogQueryOptions").mockReturnValue({
    queryKey: ["factor-catalog"],
    queryFn: async () => SAMPLE,
  } as unknown as ReturnType<typeof client.factorCatalogQueryOptions>);
}

test("renders headline counts, skipped sources, and the full table", async () => {
  mockCatalog();
  renderPage();

  await waitFor(() => expect(screen.getByText("gen_bollinger_z_20")).toBeInTheDocument());
  expect(screen.getByText(/全库 3/)).toBeInTheDocument();
  expect(screen.getByText(/已过闸 1/)).toBeInTheDocument();
  expect(screen.getByText(/本机未加载的源/)).toBeInTheDocument();
  expect(screen.getByText("wq101_alpha_003")).toBeInTheDocument();
  // full-data columns: formula and license values render verbatim
  expect(screen.getByText("(-1 * correlation(rank(open), rank(volume), 10))")).toBeInTheDocument();
  expect(screen.getByText("MIT")).toBeInTheDocument();
});

test("search narrows the table to matching rows", async () => {
  mockCatalog();
  renderPage();

  await waitFor(() => expect(screen.getByText("gen_bollinger_z_20")).toBeInTheDocument());
  fireEvent.change(screen.getByLabelText("搜索因子"), { target: { value: "drif" } });

  expect(screen.getByText("drif_daily_seq_21d")).toBeInTheDocument();
  expect(screen.queryByText("gen_bollinger_z_20")).not.toBeInTheDocument();
});

test("unchecking an origin removes its rows", async () => {
  mockCatalog();
  renderPage();

  await waitFor(() => expect(screen.getByText("gen_bollinger_z_20")).toBeInTheDocument());
  fireEvent.click(screen.getByLabelText("generator"));

  expect(screen.queryByText("gen_bollinger_z_20")).not.toBeInTheDocument();
  expect(screen.getByText("wq101_alpha_003")).toBeInTheDocument();
});

test("paginates large tables and navigates pages", async () => {
  const many: FactorCatalogResponse = {
    ...SAMPLE,
    table: {
      columns: SAMPLE.table.columns,
      rows: Array.from({ length: 450 }, (_, i) => {
        const row = [...SAMPLE.table.rows[0]];
        row[0] = `gen_row_${i}`;
        row[1] = `行${i}`;
        return row;
      }),
    },
    counts: { ...SAMPLE.counts, total: 450, untested: 450, tested: 0, origins: { generator: 450 } },
  };
  vi.spyOn(client, "factorCatalogQueryOptions").mockReturnValue({
    queryKey: ["factor-catalog"],
    queryFn: async () => many,
  } as unknown as ReturnType<typeof client.factorCatalogQueryOptions>);

  renderPage();

  await waitFor(() => expect(screen.getByText("gen_row_0")).toBeInTheDocument());
  // only the first page of 200 is in the DOM
  expect(screen.queryByText("gen_row_249")).not.toBeInTheDocument();
  expect(screen.getByText(/第 1 \/ 3 页/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "下一页" }));
  expect(screen.getByText("gen_row_249")).toBeInTheDocument();
  expect(screen.queryByText("gen_row_0")).not.toBeInTheDocument();
});

test("exports the filtered table as CSV", async () => {
  mockCatalog();
  renderPage();
  await waitFor(() => expect(screen.getByText("gen_bollinger_z_20")).toBeInTheDocument());

  const created: string[] = [];
  const origCreate = URL.createObjectURL;
  const origRevoke = URL.revokeObjectURL;
  URL.createObjectURL = ((blob: Blob) => {
    created.push(blob.type);
    return "blob:mock";
  }) as typeof URL.createObjectURL;
  URL.revokeObjectURL = (() => {}) as typeof URL.revokeObjectURL;

  fireEvent.click(screen.getByRole("button", { name: /下载 CSV/ }));

  expect(created).toHaveLength(1);
  expect(created[0]).toContain("text/csv");
  URL.createObjectURL = origCreate;
  URL.revokeObjectURL = origRevoke;
});
