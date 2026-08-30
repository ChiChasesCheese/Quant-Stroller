# qs-pe4t · DEX wallet informedness persistence — design note

**P3. DATA-BLOCKED at a scale that needs a cost spike before any code. Not implemented.**

## The claim

Reconstructing a full-depth limit order book from on-chain messages (the paper uses 17.1
billion of them), a wallet's "informedness" — how far price moves in its favour after its
aggressive orders — is a **persistent** attribute: wallets rank stably across months. Follow
the informed ones. Naturally small-capacity, cross-modal, a good fit for a `<$0.5M` book.

## Why no code

The mechanism is a ranking exercise; the difficulty is entirely in getting to a wallet-level
aggressive-fill table from raw chain data. Any module written before that table exists would
be a `groupby` on a schema nobody has validated.

There is also an economics problem that should be settled before engineering: **if
informedness were both persistent and cheaply observable, it would be the most copied signal
in crypto.** The paper's edge may live in the reconstruction cost, in which case reproducing
it cheaply is not possible and reproducing it expensively is not worth it at this book size.
That question is answerable with arithmetic, not with a backtest — which is what the cost
spike below is for.

## Data contract

| Field | Requirement |
| --- | --- |
| **Axis** | per-wallet aggressive fills: `(ts, wallet, market, side, price, size, [order_id])`, plus enough book state to mark the post-fill price path |
| **Vendor — Hyperliquid** | the paper's most likely venue and the friendliest. Node data / L2 book + fills are published to a public **S3 bucket** (requester-pays); free as data, but egress and compute are yours. Order **TB-scale**; a full historical pull is plausibly **$100s-$1000s** in transfer + storage (verify before committing) |
| **Vendor — general EVM DEX** | Dune Analytics (query-credit pricing, order **$350+/mo** for API tiers), Flipside, Allium, Goldsky. Convenient, but per-query costs make a 17B-message reconstruction impractical |
| **Vendor — self-hosted** | an archive node plus a decoder. Highest fidelity, weeks of engineering, ongoing infrastructure. **Not appropriate for a `<$0.5M` propshop** — this is the fact that most likely settles the ticket |
| **PIT** | on-chain data is naturally PIT (blocks are ordered and immutable), with two caveats: (1) **reorgs** — a naive tail read can include orphaned blocks; require N confirmations; (2) a wallet's informedness score must be computed on a **strictly trailing** window, and the follow signal applied only after it. Ranking wallets on the full sample and then "following" them is a look-ahead that would produce a spectacular and completely fake result |
| **Survivorship** | wallets that stopped trading must stay in the ranking universe. Dropping them keeps only wallets that were still active later, which correlates with having been right |
| **Capacity** | the whole appeal is small capacity — so the capacity report (F4) is an **upper bound**, not a kill gate, per `CLAUDE.md`. Slippage from following a wallet into the same pool is the real constraint and must be modelled, not assumed away |
| **Reachable from here?** | **No.** No archived chain data in this repo, and a TB-scale pull is not a research-container activity |

## What would have to be built — in this order

1. **A cost spike, not code.** Concretely: pull **one week** of Hyperliquid fills, count the
   distinct wallets, measure the storage and transfer cost, and extrapolate to two years.
   Write the number down. If two years costs more than a month of the book's expected P&L,
   the ticket closes there and that is a complete, honest answer.
2. Only then: `raw/hyperliquid/fills/` and a wallet-informedness `DataProvider`.

## Pre-registered decision rule

* **Gate 0 — the cost spike above.** If extrapolated cost exceeds a budget the supervisor
  sets *before* the pull, **REJECT on cost** and stop. This is the most likely and most
  valuable outcome.
* **Family:** `dex_wallet_informedness`. Honest `n_trials` = `{ranking window} x
  {informedness horizon} x {top-k}` combinations actually run.
* **Primary criterion — persistence first, PnL second.** Before any strategy is built,
  measure the rank correlation of wallet informedness between adjacent non-overlapping
  months. If it is not clearly positive and stable, the paper's central claim does not
  reproduce and **nothing else needs to be run**. This is a cheap, decisive, one-number test
  and it must come first.
* **Secondary:** a follow strategy net of DEX fees, gas, and modelled slippage into the same
  pool, at a realistic $50k-$200k position scale — not at infinitesimal size.
* **Explicitly forbidden:** ranking wallets on the full sample; excluding wallets that went
  inactive; reporting gross returns for an on-chain strategy where gas is a first-order cost.
