/**
 * Fetch an Arrow IPC stream endpoint as an ArrayBuffer.
 *
 * The Arrow endpoints are deliberately outside the OpenAPI schema (binary
 * responses generate no useful TS types), so this thin helper replaces
 * openapi-fetch for them. Perspective ingests the buffer directly.
 */
export async function fetchArrowBuffer(
  path: string,
  params: Record<string, string | undefined>,
): Promise<ArrayBuffer> {
  const query = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== "") query.set(k, v);
  }
  const qs = query.toString();
  const resp = await fetch(qs ? `${path}?${qs}` : path);
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const body = (await resp.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // non-JSON error body — keep the status line
    }
    throw new Error(detail);
  }
  return resp.arrayBuffer();
}
