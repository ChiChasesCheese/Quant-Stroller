import { render, screen } from "@testing-library/react";
import { Heatmap } from "./Heatmap";

test("renders a cell per matrix entry with labels", () => {
  render(
    <Heatmap
      labels={["mom", "value"]}
      matrix={[
        [1, 0.2],
        [0.2, 1],
      ]}
    />,
  );
  expect(screen.getAllByText("mom").length).toBeGreaterThan(0);
  // the unit diagonal appears once per label
  expect(screen.getAllByText("1.00e+0")).toHaveLength(2);
});
