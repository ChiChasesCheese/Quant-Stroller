# Design notes — DATA-BLOCKED scout tickets

One note per ticket whose mechanism is clear but which cannot be *judged* from the axes this
repo can reach. Each note states the claim, the data contract it needs (axis, vendor
candidates, PIT requirement, rough cost), what would have to be built before any code is
worth writing, and the pre-registered decision rule.

**No implementation is provided for these on purpose.** A "reference implementation" with no
data to run it on is a liability: it rots, it gets imported by someone who assumes it was
validated, and it makes the direction look further along than it is. What these tickets need
first is a *data-availability spike*, and that is what the notes scope.

All cost figures are **estimates to be verified before anyone commits budget** — they were
written from prior knowledge, not from a live quote, and this container cannot reach vendor
pricing pages.

| Note | Ticket | Blocking axis |
| --- | --- | --- |
| `qs-pm7d-option-implied-rnd.md` | qs-pm7d | option chains (quotes across strikes, one timestamp) |
| `qs-sj82-edgar-fulltext-sentiment.md` | qs-sj82 | 10-K full text / Item 1A |
| `qs-gh3h-crypto-clock-phase.md` | qs-gh3h | archived 1m crypto bars |
| `qs-ero3-liquidation-branching.md` | qs-ero3 | perp liquidation event stream |
| `qs-pe4t-dex-wallet-informedness.md` | qs-pe4t | full-depth on-chain DEX messages |
| `qs-5fyc-tda-sentiment.md` | qs-5fyc | news sentiment (+ a prior-art collision) |
