/**
 * The single WASM loading seam for Perspective.
 *
 * Uses the `*.inline.js` builds (WASM embedded as base64) — the official
 * bundler-agnostic path, so Vite needs no wasm/asset plugins. Tests always
 * `vi.mock` this module; swapping to the CDN build would touch only this file.
 */

let clientPromise: Promise<PerspectiveClient> | null = null;

export interface PerspectiveTable {
  delete(): void;
}

export interface PerspectiveClient {
  table(buffer: ArrayBuffer): Promise<PerspectiveTable>;
}

export function loadPerspective(): Promise<PerspectiveClient> {
  clientPromise ??= (async () => {
    const [{ default: perspective }] = await Promise.all([
      import("@finos/perspective/dist/esm/perspective.inline.js"),
      import("@finos/perspective-viewer/dist/esm/perspective-viewer.inline.js"),
      import("@finos/perspective-viewer-datagrid"),
      import("@finos/perspective-viewer-d3fc"),
    ]);
    const worker = await perspective.worker();
    return worker as unknown as PerspectiveClient;
  })();
  return clientPromise;
}
