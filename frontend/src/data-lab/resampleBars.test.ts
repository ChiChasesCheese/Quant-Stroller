import type { Bar } from "../api/client";
import { resampleBars } from "./resampleBars";

// 10 weekday bars, 2024-01-01 (Mon) .. 2024-01-12 (Fri) — splits evenly into
// ISO weeks 2024-W01 (01-01..01-05) and 2024-W02 (01-08..01-12).
const TEN_DAYS: Bar[] = [
  { time: "2024-01-01", open: 100, high: 105, low: 99, close: 102, volume: 1000 },
  { time: "2024-01-02", open: 102, high: 106, low: 101, close: 104, volume: 1100 },
  { time: "2024-01-03", open: 104, high: 108, low: 103, close: 107, volume: 1200 },
  { time: "2024-01-04", open: 107, high: 110, low: 106, close: 108, volume: 1300 },
  { time: "2024-01-05", open: 108, high: 112, low: 107, close: 111, volume: 1400 },
  { time: "2024-01-08", open: 111, high: 115, low: 110, close: 113, volume: 1500 },
  { time: "2024-01-09", open: 113, high: 116, low: 112, close: 114, volume: 1600 },
  { time: "2024-01-10", open: 114, high: 118, low: 113, close: 117, volume: 1700 },
  { time: "2024-01-11", open: 117, high: 120, low: 116, close: 119, volume: 1800 },
  { time: "2024-01-12", open: 119, high: 122, low: 118, close: 121, volume: 1900 },
];

// 5 daily bars spanning a month boundary: Jan 29-31 + Feb 1-2.
const MONTH_BOUNDARY: Bar[] = [
  { time: "2024-01-29", open: 50, high: 55, low: 48, close: 52, volume: 100 },
  { time: "2024-01-30", open: 52, high: 58, low: 51, close: 54, volume: 110 },
  { time: "2024-01-31", open: 54, high: 59, low: 53, close: 56, volume: 120 },
  { time: "2024-02-01", open: 56, high: 60, low: 55, close: 58, volume: 130 },
  { time: "2024-02-02", open: 58, high: 63, low: 57, close: 61, volume: 140 },
];

test("weekly resample groups 10 daily bars into 2 ISO weeks with correct OHLCV", () => {
  const weekly = resampleBars(TEN_DAYS, "W");

  expect(weekly).toHaveLength(2);
  expect(weekly[0]).toEqual({
    time: "2024-01-05", // last trading day of ISO week 2024-W01
    open: 100, // first bar's open
    high: 112, // max high across the 5 days
    low: 99, // min low across the 5 days
    close: 111, // last bar's close
    volume: 6000, // sum of the 5 days' volume
  });
  expect(weekly[1]).toEqual({
    time: "2024-01-12",
    open: 111,
    high: 122,
    low: 110,
    close: 121,
    volume: 8500,
  });
});

test("monthly resample groups daily bars by calendar month, splitting at the Jan/Feb boundary", () => {
  const monthly = resampleBars(MONTH_BOUNDARY, "M");

  expect(monthly).toHaveLength(2);
  expect(monthly[0]).toEqual({
    time: "2024-01-31",
    open: 50,
    high: 59,
    low: 48,
    close: 56,
    volume: 330,
  });
  expect(monthly[1]).toEqual({
    time: "2024-02-02",
    open: 56,
    high: 63,
    low: 55,
    close: 61,
    volume: 270,
  });
});

test("resample is a no-op passthrough shape on a single-day group", () => {
  const single: Bar[] = [
    { time: "2024-03-05", open: 10, high: 11, low: 9, close: 10.5, volume: 5 },
  ];
  expect(resampleBars(single, "W")).toEqual(single);
  expect(resampleBars(single, "M")).toEqual(single);
});
