"""Research scoreboard — the whole honest record at a glance.

Reads the experiment ledger (every gated run ever recorded) and prints the best Sharpe per
family, sorted, with the gate that blocked each and how many distinct families were tried.
Read top-to-bottom it IS the multiple-testing reality: dozens of families attempted, a
handful (often one) cleared all four gates. That visible denominator is the whole point of
the Deflated Sharpe discipline.

    uv run python research/scoreboard_e2e.py
"""

from __future__ import annotations

from pathlib import Path

from quant.experiment.ledger import load_ledger, scoreboard


def main() -> None:
    ledger = load_ledger(Path("research/ledger"))
    if ledger.empty:
        print("ledger empty — run some experiments first")
        return
    sb = scoreboard(ledger)
    print(sb.to_string(index=False, float_format=lambda x: f"{x:+.2f}"))

    n_fam = len(sb)
    n_pass = int((sb["verdict"] == "PASS").sum())
    n_runs = int(sb["n_runs"].sum())
    print(
        f"\n  {n_runs} runs across {n_fam} families -> {n_pass} cleared all four gates"
        f"  ({n_pass / n_fam:.0%} of families)."
    )
    blocked = sb.loc[sb["blocked_by"] != "-", "blocked_by"].value_counts()
    if not blocked.empty:
        print(
            "  rejected families blocked by: " + ", ".join(f"{g} x{c}" for g, c in blocked.items())
        )
    print("\n  That denominator is the point: most things fail. The Deflated Sharpe gate")
    print("  discounts every shot taken, so the few survivors aren't just the luckiest draws.")


if __name__ == "__main__":
    main()
