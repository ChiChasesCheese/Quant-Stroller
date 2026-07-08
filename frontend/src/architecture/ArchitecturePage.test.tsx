import { render, screen } from "@testing-library/react";
import { ArchitecturePage } from "./ArchitecturePage";

test("embeds the Scalar API docs via iframe", () => {
  render(<ArchitecturePage />);
  const frame = screen.getByTitle(/Scalar/);
  expect(frame).toHaveAttribute("src", "/api/docs");
});

test("links out to the docs site and DeepWiki", () => {
  render(<ArchitecturePage />);
  const hrefs = screen.getAllByRole("link").map((a) => a.getAttribute("href"));
  expect(hrefs).toContain("https://quant-stroller-2-the-moon.scofieldacreep.workers.dev/");
  expect(hrefs).toContain(
    "https://quant-stroller-2-the-moon.scofieldacreep.workers.dev/architecture/module-graph/",
  );
  expect(hrefs).toContain(
    "https://quant-stroller-2-the-moon.scofieldacreep.workers.dev/reference/api/",
  );
  expect(hrefs).toContain("https://deepwiki.com/ChiChasesCheese/Quant-Stroller");
});
