import { render, screen } from "@testing-library/react";
import type { MacroflowStateResponse } from "../../api/client";
import { FlowState } from "./FlowState";

const STATE: MacroflowStateResponse = {
  asof: "2026-08-22",
  gauges: {
    net_liquidity: {
      label: "美联储净流动性",
      group: "liquidity",
      unit: "$mn",
      value: 5791887,
      percentile: 0.23,
      change: -63573,
      change_days: 63,
      direction: "down",
      easier: false,
      up_is_easier: true,
    },
    tga: {
      label: "财政部一般账户 (TGA)",
      group: "liquidity",
      unit: "$mn",
      value: 953612,
      percentile: 0.92,
      change: 79535,
      change_days: 21,
      direction: "up",
      easier: false,
      up_is_easier: false,
    },
    vix: {
      label: "VIX (股票波动)",
      group: "stress",
      unit: "index",
      value: 15.13,
      percentile: 0.31,
      change: -3.6,
      change_days: 21,
      direction: "down",
      easier: true,
      up_is_easier: false,
    },
    stablecoin: {
      label: "稳定币总市值",
      group: "money",
      unit: "USD",
      value: null,
      percentile: null,
      change: null,
      change_days: 90,
      direction: null,
      easier: null,
      up_is_easier: true,
    },
  },
  realized: [
    {
      key: "em_vs_us",
      label: "新兴市场 vs 美国股票",
      long_leg: "EEM",
      short_leg: "SPX",
      note: "钱在往美国外面走还是回流美国",
      r_1m: 0.021,
      r_3m: -0.078,
      r_12m: 0.108,
    },
    {
      key: "crypto_vs_equity",
      label: "加密 vs 股票",
      long_leg: "BTC",
      short_leg: "SPX",
      note: "风险偏好的最边缘一档",
      r_1m: 0.181,
      r_3m: 0.157,
      r_12m: -0.283,
    },
  ],
};

test("groups gauges and shows value, percentile and change", () => {
  render(<FlowState state={STATE} />);

  expect(screen.getByText("流动性水位")).toBeInTheDocument();
  expect(screen.getByText("市场压力")).toBeInTheDocument();
  expect(screen.getByText("美联储净流动性")).toBeInTheDocument();
  expect(screen.getByText("23%")).toBeInTheDocument(); // trailing percentile
  expect(screen.getByTestId("gauge-net_liquidity")).toHaveTextContent("63d");
});

test("marks tightening apart from easing regardless of the sign of the change", () => {
  render(<FlowState state={STATE} />);

  // net liquidity falling = tightening; TGA rising = also tightening (up_is_easier false)
  expect(screen.getByTestId("gauge-net_liquidity")).toHaveAttribute("data-easier", "false");
  expect(screen.getByTestId("gauge-tga")).toHaveAttribute("data-easier", "false");
  // VIX falling = easing
  expect(screen.getByTestId("gauge-vix")).toHaveAttribute("data-easier", "true");
});

test("renders a gauge with no data without crashing", () => {
  render(<FlowState state={STATE} />);

  expect(screen.getByTestId("gauge-stablecoin")).toHaveTextContent("—");
});

test("shows realized flow legs over three windows", () => {
  render(<FlowState state={STATE} />);

  expect(screen.getByText("已实现流向")).toBeInTheDocument();
  expect(screen.getByText("新兴市场 vs 美国股票")).toBeInTheDocument();
  expect(screen.getByTestId("flow-em_vs_us")).toHaveTextContent("+2.1%");
  expect(screen.getByTestId("flow-em_vs_us")).toHaveTextContent("-7.8%");
  expect(screen.getByTestId("flow-crypto_vs_equity")).toHaveTextContent("+18.1%");
});

test("states plainly that this section does not forecast", () => {
  render(<FlowState state={STATE} />);

  expect(screen.getByText(/不预测/)).toBeInTheDocument();
  expect(screen.getByText(/2026-08-22/)).toBeInTheDocument();
});
