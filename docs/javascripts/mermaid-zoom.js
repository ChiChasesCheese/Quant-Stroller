// Click any rendered Mermaid diagram to open it full-screen (enlarged), Esc / click-out to close.
// Works with Material's instant loading: re-binds on every page via document$.
function quantOpenOverlay(svg) {
  const overlay = document.createElement("div");
  overlay.style.cssText =
    "position:fixed;inset:0;background:rgba(0,0,0,.88);z-index:99999;display:flex;" +
    "align-items:center;justify-content:center;cursor:zoom-out;overflow:auto;padding:24px;";
  const clone = svg.cloneNode(true);
  clone.removeAttribute("height");
  clone.style.cssText = "max-width:none;width:96vw;height:auto;cursor:default;background:#fff;border-radius:6px;padding:12px;";
  overlay.appendChild(clone);

  const close = () => {
    overlay.remove();
    document.removeEventListener("keydown", onEsc);
  };
  const onEsc = (e) => {
    if (e.key === "Escape") close();
  };
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) close();
  });
  document.addEventListener("keydown", onEsc);
  document.body.appendChild(overlay);
}

function quantBindMermaidZoom() {
  document.querySelectorAll(".mermaid svg").forEach((svg) => {
    if (svg.dataset.quantZoom) return;
    svg.dataset.quantZoom = "1";
    svg.style.cursor = "zoom-in";
    svg.addEventListener("click", () => quantOpenOverlay(svg));
  });
}

// Mermaid renders asynchronously, so retry a few times after each page load.
if (typeof document$ !== "undefined") {
  document$.subscribe(() => {
    let tries = 0;
    const timer = setInterval(() => {
      quantBindMermaidZoom();
      if (++tries > 10) clearInterval(timer);
    }, 400);
  });
}
