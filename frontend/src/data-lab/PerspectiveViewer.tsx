import { useEffect, useRef } from "react";
import { loadPerspective, type PerspectiveTable } from "./perspective-loader";

/** A `<perspective-viewer>` bound to one Arrow IPC buffer. */
export function PerspectiveViewer({
  buffer,
  height = 520,
}: {
  buffer: ArrayBuffer;
  height?: number;
}) {
  const ref = useRef<HTMLElement | null>(null);

  useEffect(() => {
    let table: PerspectiveTable | null = null;
    let cancelled = false;
    (async () => {
      const client = await loadPerspective();
      table = await client.table(buffer);
      const viewer = ref.current as (HTMLElement & { load?: (t: unknown) => void }) | null;
      if (!cancelled && viewer?.load) viewer.load(table);
    })();
    return () => {
      cancelled = true;
      table?.delete();
    };
  }, [buffer]);

  return (
    // @ts-expect-error custom element unknown to react's JSX types
    <perspective-viewer ref={ref} style={{ width: "100%", height, display: "block" }} />
  );
}
