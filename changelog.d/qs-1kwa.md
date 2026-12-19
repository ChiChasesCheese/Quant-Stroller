## 2026-08-30 · ADR-0012's reverse-direction gate: a closed ticket whose probe is still XFAIL now goes red (qs-1kwa, #712)

- **New**: the **reverse-direction** criterion in `quant.probes`: `closed_bug_tickets()` +
  `ProbeShape.undeclared_claims` + gap kind `closed-still-red`. Until now ADR-0012 guarded only the
  filing direction (an open bug ticket must have a probe); **nothing checked "ticket closed, yet its
  probe is still XFAIL"**. `xfail(strict=True)` **passes** while the defect persists, so on CI this
  contradiction is one quiet green line: `qs-zadr` was closed on the strength of a commit sitting on
  an unmerged branch, and sat there for 7 days unnoticed. The criterion is **static**: the marker's
  presence is itself the evidence, since if the defect were fixed, XPASS would already have forced
  the marker off.
- **New**: a named exemption, `STANDING_RED_MARKER` (`"STANDING-RED"`): written in the xfail
  `reason` followed by a tracking ticket id, it turns "red left on purpose" (e.g. a forcing function
  by design) into a declaration that `rg` can find and an audit can read, instead of looking exactly
  like "closed but not fixed". A comment does not count; the criterion reads only the `reason`
  argument.
- **New**: the legacy roster `LEGACY_CLOSED_STILL_RED`, where each entry **carries a one-sentence
  classification written after reading the closing reason ticket by ticket**. This is exactly the
  first step qs-1kwa asked for: "how many are truly false closes" can now be answered. It follows
  the same ratchet as `LEGACY_UNPROBED_BUGS`: **it can only get shorter**, and an entry that is no
  longer red is reported by the gate itself as `stale-standing-red`. Relabelling a false close as
  STANDING-RED to clear the red is **not allowed**.
- **The roster shrank by itself on day one**, and this is the one verification worth singling out.
  At `059f2038` the count was **9 tickets / 13 claims** (qs-3dwd x2, qs-g8ml, qs-pg3r, qs-pj1g,
  qs-q3dn, qs-sa5e, qs-shaj x3, qs-t435 x2, qs-zzrq), matching line for line the table qs-1kwa
  measured **independently** on the ticket. After rebasing to `2c02a8e4`, PR #629 ("turn six v0.8
  review findings from red probes into green ones") had really fixed **eight of them** and removed
  the markers; the ratchet reported them on the spot as `stale-standing-red`, and the roster shrank
  to **1 ticket**. So the gate was verified in both directions on its first day: it catches, and it
  lets go. **State a number together with the tree it belongs to**: "9" and "1" do not contradict,
  they are two different measurements.
- **The remaining one is `qs-shaj`**, which is exactly why this gate exists: the ticket's notes say
  outright "PR #638 is not merged, ticket not closed", yet it is closed, and three pod re-slice
  geometry claims are still red. The qs-1kwa ticket **guessed** it was "deliberately left as a
  forcing function for the pod migration"; that was **not verified**, and today a repo "deliberately
  deferred red" looks exactly like "closed but not fixed". Clearing it means answering that question
  first, then choosing one of two: reopen the ticket, or declare STANDING-RED by name in the probe.
- **Known gaps (honest)**: both legs can work from the committed mirror
  `research/backlog/tickets.jsonl` alone (cloud CI cannot install `bd`), but a stale mirror has
  different shapes in the two directions: in the `closed` direction a just-closed ticket is caught a
  beat late (**misses only, never false alarms**), while a **just-reopened** ticket gives one false
  red, at the cost of running `scripts/refresh_ticket_mirror.sh` once. Both legs read **the same
  fetch**, so a ticket cannot fall into both the open and closed sets (pinned by test cases).
- **Follow-up (forced out by a re-review measurement)**: the failure message now **says who answered
  for these tickets** (`ticket_source()`: `bd(live...)` or `mirror(mtime ...)`), and prints "bd and
  the committed mirror disagree" as a **separately reportable state**
  (`ticket_source_disagreement()`). Cause: `bd` is the **preferred** source, and a dev machine's bd
  database can be frozen at the moment the session began. After a PR merges, bd says a ticket is
  still open while the mirror says closed, so on **the same clean tree** someone with a stale bd
  sees red and CI (mirror only) sees green (measured: with bd removed from PATH, the same two files
  give 71 passed; with a stale bd, 2 failed). The two directions fail in different shapes, both
  written into code comments and test cases: **stale mirror => the gate goes blind (misses only,
  never false alarms); stale live bd => the gate gives a false red, and the stale source wins over
  the fresh one**. The latter is worse, because the cause of the red is not in the tree and nothing
  in the message used to let anyone see that. A disagreement is only **reported**, not **judged**:
  making it a failure would paint red everyone whose bd is slightly old, trading one false red for a
  more annoying one. Three positive controls pin the no-false-alarm side: silent when the two
  sources agree, always empty when there is no bd (CI), and the failure text carries its own fetch
  source.
