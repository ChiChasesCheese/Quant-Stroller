// The inline builds ship no colocated .d.ts — type the seam's imports minimally.
declare module "@finos/perspective/dist/esm/perspective.inline.js" {
  const perspective: {
    worker(): Promise<unknown>;
  };
  export default perspective;
}

declare module "@finos/perspective-viewer/dist/esm/perspective-viewer.inline.js";
