# Web Stripe Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Steps use `- [ ]`.

**Goal:** Restyle the 10-page console to the Stripe aesthetic on shadcn/ui + Tailwind v4, add TanStack-Table sorting and a KLineChart TradingView-grade K线 page, add Biome tooling — backend untouched.

**Architecture:** All change compressed into three tiers: ① `index.css` `@theme` tokens + Inter; ② vendored `components/ui/*` (shadcn) + existing shared components rebuilt on them with **frozen public props**; ③ pages touch only layout classes/control tags. CandlePage is the one functional rewrite (KLineChart).

**Tech Stack:** shadcn/ui, Radix, Tailwind v4 (`@tailwindcss/vite`), `@fontsource-variable/inter`, TanStack Table v8, KLineChart v10, Recharts (themed), lucide-react, Biome.

## Global Constraints

- **Backend zero-touch**: nothing under `src/`, `tests/` (Python), or `schema.d.ts` changes. Contract check must show zero drift.
- **Frozen props**: MetricCard/TimeSeriesChart/AreaChart/BarChart/Heatmap/MarkdownView/MultiSelect/ParamControls keep their exact public prop types. Existing component/page tests pass unchanged unless a component's DOM legitimately changed (then adjust the assertion minimally and say so).
- **Stripe tokens (exact values)**: blurple `#635BFF`; slate `#30313D`; gray `#6A7383`; bg `#F6F9FC`; border `#E3E8EE`; card shadow `0 4px 6px rgba(50,50,93,.11), 0 1px 3px rgba(0,0,0,.08)`; radius 8px; numbers `tabular-nums`; interactive `transition all .2s ease-in-out`.
- Gates every task: `cd frontend && npm run test && npm run build` (+ `npx biome ci .` once T1 lands). Commit per task.
- Naming (`CONTEXT.md`): "tier"/"module", never software "layer".

## Task T1: Foundation — Tailwind v4 + shadcn + tokens + Inter + Biome + shell

**Files:** `frontend/package.json` (+deps), `frontend/vite.config.ts` (tailwind plugin + `@` alias), `frontend/tsconfig.json` (+paths), `frontend/src/index.css` (NEW: tailwind import + `@theme` tokens + Inter + base styles), `frontend/src/main.tsx` (import index.css + font), `frontend/components.json` (shadcn config), `frontend/src/lib/utils.ts` (cn helper), `frontend/biome.json`, `.github/workflows/ci.yml` (frontend job + biome step), `frontend/src/App.tsx` (shell restyle with shadcn primitives + lucide icons).

- [ ] Deps: `npm i tailwindcss @tailwindcss/vite @fontsource-variable/inter class-variance-authority clsx tailwind-merge lucide-react radix-ui` and `npm i -D @biomejs/biome`. (shadcn components are added per-need via `npx shadcn@latest add <comp>` in later tasks or vendored manually if the CLI needs interactivity.)
- [ ] `vite.config.ts`: add `tailwindcss()` plugin + `resolve: { alias: { "@": path.resolve(__dirname, "./src") } }`; tsconfig `baseUrl`/`paths` `{"@/*": ["./src/*"]}`.
- [ ] `src/index.css` (Tailwind v4 CSS-first):
```css
@import "tailwindcss";
@import "@fontsource-variable/inter";
@theme {
  --color-stripe-blurple: #635bff;
  --color-stripe-slate: #30313d;
  --color-stripe-gray: #6a7383;
  --color-stripe-bg: #f6f9fc;
  --color-stripe-border: #e3e8ee;
  --font-sans: "Inter Variable", ui-sans-serif, system-ui, sans-serif;
  --radius-card: 8px;
  --shadow-stripe: 0 4px 6px rgba(50, 50, 93, 0.11), 0 1px 3px rgba(0, 0, 0, 0.08);
}
:root { color: var(--color-stripe-slate); background: var(--color-stripe-bg); }
body { font-family: var(--font-sans); }
.tnum { font-variant-numeric: tabular-nums; }
```
plus the shadcn base CSS variables block (--background/--foreground/--primary=blurple/--border=#E3E8EE/--radius=0.5rem etc.) mapped to the Stripe palette.
- [ ] `components.json` + `src/lib/utils.ts` (`cn = twMerge(clsx(...))`) per shadcn Vite docs; vendor `button`, `card`, `select`, `tabs`, `badge`, `separator`, `tooltip` into `src/components/ui/` (via CLI or manual copy from shadcn source — they must compile).
- [ ] `biome.json`: recommended rules, formatter on, organize imports; `npx biome check --write .` once; CI `web-frontend` job gains `- run: npx biome ci .` (working-directory frontend).
- [ ] `App.tsx` shell: sidebar on `bg-white` with hairline right border, grouped nav (报表/数据/架构) with lucide icons (LineChart, Database, Network …), active item = blurple text + soft blurple bg pill; main area `bg-stripe-bg` with a top title bar. App.test.tsx must still pass (links by role+name).
- [ ] Gate + commit `feat(web): design foundation — tailwind v4 + shadcn + stripe tokens + Inter + biome + shell`.

## Task T2: Shared components on shadcn (props frozen)

**Files:** `MetricCard.tsx` (shadcn Card + `shadow-stripe` + label in stripe-gray/12px + value 22px slate `tnum`), `TimeSeriesChart.tsx`/`AreaChart.tsx`/`BarChart.tsx` (palette → CSS-var driven: blurple first, then a calm 6-color fintech ramp; axes/grid in stripe-border; tooltip restyled card), `Heatmap.tsx` (hairline table + `tnum` + subtle bg intensity), `MarkdownView.tsx` (typography pass), `MultiSelect.tsx` (shadcn popover+checkbox pattern or clean checkbox list — props frozen), `ParamControls.tsx` (shadcn Select).
- [ ] All existing component tests pass unchanged (assertions are content-based). Add none.
- [ ] Gate + commit.

## Task T3: DataTable → TanStack Table v8 (sortable)

**Files:** `frontend/src/components/DataTable.tsx` + `DataTable.test.tsx` (new); deps `@tanstack/react-table`.
- [ ] Props stay `{columns: string[], rows: Cell[][]}`; internally build TanStack columns with sorting; header click toggles asc/desc with a lucide ArrowUpDown; hairline horizontal rules only; `tnum` on numeric cells; TDD: new test asserts clicking a header reorders rendered rows.
- [ ] ScoreboardPage/FindingsPage/MarketPage tests still green.
- [ ] Gate + commit.

## Task T4: CandlePage → KLineChart (TradingView-grade)

**Files:** `frontend/src/data-lab/CandlePage.tsx` + test; deps: `npm i klinecharts`, `npm rm lightweight-charts` (verify no other consumer first — grep).
- [ ] Keep the existing symbol search/picker + `barsJsonQueryOptions` data flow. Replace chart body with KLineChart `init()`: candle + volume, crosshair OHLC tooltip; indicator toggles (MA, EMA, BOLL main-pane; MACD, RSI, VOL sub-panes) via `createIndicator`; period re-aggregation buttons (D/W/M — client-side resample of daily bars); drawing toolbar (segment/horizontal line/fibonacci via `createOverlay`); `applyNewData` on symbol change; dispose on unmount.
- [ ] Test: mock klinecharts module (init returns stub) — assert init called, indicator toggle calls createIndicator, unmount disposes. Existing CandlePage test replaced accordingly.
- [ ] Gate + commit.

## Tasks T5–T7: Page passes (3 batches, layout only)

T5: FactorLabPage, EnsemblePage, ScoreboardPage · T6: MacroPage, FindingsPage, ChangelogPage, MarketPage · T7: DataLabPage, ArchitecturePage + shell polish.
- [ ] Each page: wrap chart/table sections in shadcn Card (`shadow-stripe`, hairline border, 8px radius, CardHeader title in slate 14px semibold), metric rows as Card grids, controls to shadcn Select/Button, spacing rhythm 16/24, page h1 → title bar. No logic changes; page tests green (adjust only DOM-coupled assertions, minimally).
- [ ] Gate + commit per batch.

## Task T8: Final gate + visual verification

- [ ] `npm run test` all green; `npm run build` clean; `npx biome ci .` clean; `./scripts/gen_web_types.sh && git diff --exit-code frontend/src/api/schema.d.ts` (zero drift — backend untouched); `uv run pytest -q` (nothing broke).
- [ ] Playwright screenshot sweep of all 10 routes (desktop 1440) — controller reviews against the Stripe protocol; fix-ups; commit.
- [ ] Whole-branch review → PR.
