import { render, screen } from "@testing-library/react";
import { MetricCard } from "./MetricCard";

test("renders label and value", () => {
  render(<MetricCard label="因子 PnL 占比" value="40%" />);
  expect(screen.getByText("因子 PnL 占比")).toBeInTheDocument();
  expect(screen.getByText("40%")).toBeInTheDocument();
});
