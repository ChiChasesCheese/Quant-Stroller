import { render } from "@testing-library/react";
import { BarChart } from "./BarChart";

// Same jsdom caveat as TimeSeriesChart.test.tsx: ResponsiveContainer measures 0x0
// under jsdom, so assert on its wrapper div rather than the (never-materializing) svg.
test("renders the Recharts responsive wrapper given labels and values", () => {
  const { container } = render(<BarChart labels={["mom", "value"]} values={[1.2, -0.4]} />);
  expect(container.querySelector(".recharts-responsive-container")).not.toBeNull();
});
