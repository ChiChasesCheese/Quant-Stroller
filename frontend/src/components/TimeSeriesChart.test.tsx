import { render } from "@testing-library/react";
import { TimeSeriesChart } from "./TimeSeriesChart";

test("renders without crashing given a frame", () => {
  const frame = { index: ["2020-01-02", "2020-01-03"], series: { total: [0, 1] } };
  const { container } = render(<TimeSeriesChart frame={frame} />);
  expect(container).toBeTruthy();
});
