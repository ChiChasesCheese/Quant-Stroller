import type { Bar } from "../api/client";

export type Period = "D" | "W" | "M";

// ISO week key (Mon-start, year rolls at the ISO boundary) so a week spanning
// Dec/Jan groups under the correct ISO year rather than the calendar year.
function isoWeekKey(dateStr: string): string {
  const parsed = new Date(`${dateStr}T00:00:00Z`);
  const date = new Date(
    Date.UTC(parsed.getUTCFullYear(), parsed.getUTCMonth(), parsed.getUTCDate()),
  );
  const dayNum = (date.getUTCDay() + 6) % 7; // Mon=0 .. Sun=6
  date.setUTCDate(date.getUTCDate() - dayNum + 3); // nearest Thursday defines the ISO week/year
  const firstThursday = new Date(Date.UTC(date.getUTCFullYear(), 0, 4));
  const firstDayNum = (firstThursday.getUTCDay() + 6) % 7;
  firstThursday.setUTCDate(firstThursday.getUTCDate() - firstDayNum + 3);
  const week = 1 + Math.round((date.getTime() - firstThursday.getTime()) / (7 * 86400000));
  return `${date.getUTCFullYear()}-W${String(week).padStart(2, "0")}`;
}

function monthKey(dateStr: string): string {
  return dateStr.slice(0, 7); // "YYYY-MM" — plain calendar-date strings, no tz math needed
}

function aggregate(group: Bar[]): Bar {
  let high = -Infinity;
  let low = Infinity;
  let volume = 0;
  for (const bar of group) {
    if (bar.high > high) high = bar.high;
    if (bar.low < low) low = bar.low;
    volume += bar.volume;
  }
  const first = group[0];
  const last = group[group.length - 1];
  return { time: last.time, open: first.open, high, low, close: last.close, volume };
}

/**
 * Client-side resample of daily bars into weekly (ISO week) or monthly OHLCV groups.
 * Pure function: assumes `bars` is sorted ascending by `time` (as the API returns it),
 * open = first bar's open, close = last bar's close, high/low = group extrema, volume = sum.
 * The aggregated bar's `time` is the last trading day in the group (period end).
 */
export function resampleBars(bars: Bar[], period: Exclude<Period, "D">): Bar[] {
  const keyOf = period === "W" ? isoWeekKey : monthKey;
  const groups = new Map<string, Bar[]>();
  for (const bar of bars) {
    const key = keyOf(bar.time);
    const existing = groups.get(key);
    if (existing) {
      existing.push(bar);
    } else {
      groups.set(key, [bar]);
    }
  }
  return Array.from(groups.values(), aggregate);
}
