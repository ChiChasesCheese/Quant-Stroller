# Web console Stripe-grade redesign (shadcn/ui) — design

Date: 2026-07-08 · Status: approved (brainstorm) · Branch: `web-stripe-redesign`

## Goal

Take the working-but-plain React console to production-grade "high-end fintech" visual quality
(the Stripe aesthetic: calm, precise, expensive-feeling), with TradingView-grade candlestick
functionality and sortable data tables — using only mainstream, actively-maintained open source.

## Stack decisions (researched 2026-07)

| Tier | Choice | Why |
|---|---|---|
| Design system | **shadcn/ui** on Radix UI + **Tailwind v4** (`@tailwindcss/vite`) | The current standard answer for this aesthetic; components are vendored source (ours to edit); official Vite path |
| Typography | **Inter** via `@fontsource-variable/inter` (self-hosted) | Half the Stripe feel; variable weights; no CDN |
| Tokens | Stripe protocol: blurple `#635BFF`, slate `#30313D`, gray `#6A7383`, bg `#F6F9FC`, border `#E3E8EE`; two-layer shadow `0 4px 6px rgba(50,50,93,.11), 0 1px 3px rgba(0,0,0,.08)`; 8px radius; `tabular-nums`; global `transition .2s ease-in-out` on interactive elements | User-specified protocol, expressed as Tailwind v4 `@theme` CSS variables |
| Tables | **TanStack Table v8** + the shadcn data-table pattern | Headless sorting/filtering; hairline row borders (`#E3E8EE`), no vertical rules, `tabular-nums` |
| Charts (line/area/bar) | **Keep Recharts**, themed via CSS variables (shadcn charts idiom) | shadcn's own charts are Recharts wrappers — existing components re-skin, not rewrite |
| Candles | **KLineChart v10** (replaces lightweight-charts) | Purpose-built K线: built-in indicators (MA/EMA/MACD/RSI/BOLL…), drawing overlays, themes, crosshair legend — the TradingView feel out of the box; zero-dep ~40kb |
| Icons | **lucide-react** | shadcn default |
| Tooling | **Biome** (lint+format, one tool) + CI step | Frontend currently has NO linter — production-grade gap |

Light theme first (Stripe is light-first); dark stays a cheap later flip via shadcn CSS variables.

## Boundaries (what does NOT change)

- **Backend: zero changes.** No schema/endpoint/type-gen churn.
- API client, TanStack Query hooks, `reports/registry.tsx` routing, page logic and page tests
  all stay. Shared components keep their **public props exactly** (MetricCard/DataTable/
  TimeSeriesChart/AreaChart/BarChart/Heatmap/MarkdownView/MultiSelect/ParamControls) so every
  existing test passes unchanged — except DataTable (gains sorting, additive) and CandlePage
  (functional rewrite on KLineChart: indicator toggles, period switch, drawing toolbar).
- App shell upgraded (shadcn sidebar idiom: grouped nav, active states, icons, page title bar).

## Delivery slices (subagent-driven, TDD)

T1 foundation (Tailwind v4 + shadcn init + tokens + Inter + Biome + shell) → T2 shared
components shadcn-ized (props frozen, tests green) → T3 DataTable → TanStack sortable →
T4 CandlePage → KLineChart → T5-T7 the ten pages in three batches (layout polish only) →
T8 final gate (tests/build/Biome/contract zero-drift) + screenshot pass.

Acceptance: all existing tests green (adjusted only where a component's internals legitimately
changed its DOM), `npm run build` clean, Biome clean, screenshots show the Stripe protocol
(Inter, tokens, hairlines, two-layer shadows) across all pages, K线 page has working
indicators + drawing.
