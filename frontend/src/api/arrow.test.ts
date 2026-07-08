import { vi } from "vitest";
import { fetchArrowBuffer } from "./arrow";

test("fetches an ArrayBuffer from an arrow endpoint with query params", async () => {
  const payload = new Uint8Array([1, 2, 3]).buffer;
  const fetchMock = vi.fn(async () => ({
    ok: true,
    status: 200,
    headers: new Headers({ "content-type": "application/vnd.apache.arrow.stream" }),
    arrayBuffer: async () => payload,
    json: async () => ({}),
  }));
  vi.stubGlobal("fetch", fetchMock);

  const buf = await fetchArrowBuffer("/api/data/bars", { symbol: "us.stock.AAPL" });

  expect(buf).toBe(payload);
  expect(fetchMock).toHaveBeenCalledWith("/api/data/bars?symbol=us.stock.AAPL");
});

test("surfaces the backend detail on a non-2xx response", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({
      ok: false,
      status: 422,
      headers: new Headers({ "content-type": "application/json" }),
      arrayBuffer: async () => new ArrayBuffer(0),
      json: async () => ({ detail: "window exceeds the 1830-day slice cap" }),
    })),
  );

  await expect(fetchArrowBuffer("/api/data/panel", {})).rejects.toThrow(/1830-day/);
});
