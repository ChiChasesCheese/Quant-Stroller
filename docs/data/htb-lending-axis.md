# HTB / securities lending data axis (qs-1yp.12 / G5.6)

_Status: DataProvider seam + PIT panel helpers. No live lending vendor wired._

## Acceptance mapping

| AC | Delivery |
|---|---|
| DataProvider axis + PIT panel | `LendingProvider` (`provides=("lending",)`) + `pit_lending_panel` |
| Strategy may declare borrow cost | Panel keys `borrow_fee_bps` / optional `utilization` |
| Missing → skip | `borrow_cost_bps(panel) -> None` when empty/missing |

## Distinct from

- Strategy constant `borrow_bps_per_year` (dual momentum) — not a data axis
- `ShortInterestProvider` — FINRA short interest crowding, not lending fees

## Blockers

1. No free PIT securities-lending feed in fornax raw yet (IHS Markit / DataLend / etc. are paid).
2. Until a vendor lands under `raw/<vendor>/`, only injected events work (tests + research notebooks).
