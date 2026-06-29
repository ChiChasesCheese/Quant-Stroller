"""Deflated-Sharpe break-even — what would it actually take to clear the gate?

The scoreboard shows everything dies at deflated_sharpe. This inverts the gate to make the
bar tangible: the break-even Sharpe is the raw Sharpe a strategy needs to pass, as a function
of how much DATA it has (n_obs) and how many TRIALS were spent finding it (n_trials). More
trials raise the bar; less data raises it too. Then it reads the real ledger and asks the
most generous question — how many families would clear even ONE honest look (n_trials=1)?

    uv run python research/dsr_breakeven_e2e.py
"""

from __future__ import annotations

from pathlib import Path

from quant.experiment.ledger import load_ledger, scoreboard
from quant.experiment.stats import breakeven_sharpe, max_trials

N_OBS_REF = 4000  # ~16y of daily data, typical of our OOS windows


def main() -> None:
    trials = [1, 5, 20, 100]
    print("break-even Sharpe to PASS (rows = years of daily data, cols = n_trials searched):")
    print(f"  {'n_obs':>8}" + "".join(f"{f'{t} trials':>12}" for t in trials))
    for n_obs, yrs in [(1000, "~4y"), (2500, "~10y"), (5000, "~20y")]:
        cells = "".join(f"{breakeven_sharpe(t, n_obs):>12.2f}" for t in trials)
        print(f"  {f'{n_obs} ({yrs})':>8}{cells}")

    print("\n  Read: with ~20y of data one honest look needs Sharpe ~0.5; spend 100 trials and")
    print("  the bar jumps to ~1.0+. With only ~4y the bar is far higher — why a decent")
    print("  in-sample Sharpe on a short out-of-sample window still rejects.")

    led = load_ledger(Path("research/ledger"))
    if led.empty:
        return
    sb = scoreboard(led)
    bar1 = breakeven_sharpe(1, N_OBS_REF)  # the most generous bar: a single honest look
    would_pass = sb[sb["sharpe"] >= bar1]
    print(
        f"\n  At n_trials=1 (most generous) and ~{N_OBS_REF // 250}y data the bar is "
        f"Sharpe {bar1:.2f}."
    )
    print(
        f"  Families clearing even THAT: {len(would_pass)} of {len(sb)} "
        f"({', '.join(would_pass['family'].head(6)) or 'none'})."
    )
    print(
        f"  And the strongest, {sb.iloc[0]['family']} ({sb.iloc[0]['sharpe']:+.2f}), could "
        f"afford at most {max_trials(float(sb.iloc[0]['sharpe']), N_OBS_REF)} trials."
    )


if __name__ == "__main__":
    main()
