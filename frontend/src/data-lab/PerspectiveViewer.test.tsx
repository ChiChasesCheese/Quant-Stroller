import { render, waitFor } from "@testing-library/react";
import { vi } from "vitest";

const loadCalls: unknown[] = [];
const tableCalls: unknown[] = [];

vi.mock("./perspective-loader", () => ({
  loadPerspective: async () => ({
    table: async (buffer: ArrayBuffer) => {
      tableCalls.push(buffer);
      return { name: "stub-table", delete: vi.fn() };
    },
  }),
}));

import { PerspectiveViewer } from "./PerspectiveViewer";

test("hands the Arrow buffer to a perspective table and loads it into the viewer", async () => {
  const buffer = new ArrayBuffer(16);
  const { container } = render(<PerspectiveViewer buffer={buffer} />);

  const viewer = container.querySelector("perspective-viewer") as HTMLElement & {
    load?: (t: unknown) => void;
  };
  expect(viewer).toBeTruthy();
  // jsdom knows nothing about the custom element — stub load and let the effect run
  const loaded = new Promise((resolve) => {
    (viewer as unknown as Record<string, unknown>).load = (t: unknown) => {
      loadCalls.push(t);
      resolve(t);
    };
  });
  await loaded;

  await waitFor(() => expect(tableCalls).toContain(buffer));
  expect(loadCalls.length).toBeGreaterThan(0);
});
