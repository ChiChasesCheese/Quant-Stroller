"""Write or check resolved market config dumps.

Usage:
    uv run python -m scripts.resolve_market_configs
    uv run python -m scripts.resolve_market_configs --check
"""

from __future__ import annotations

import argparse

from quant.config import ResolvedMarketConfigStaleError, write_resolved_market_configs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "markets",
        nargs="*",
        help="Market ids to resolve (default: all config/markets/*.yaml)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if committed resolved dumps differ from current config.",
    )
    args = parser.parse_args()

    try:
        paths = write_resolved_market_configs(args.markets or None, check=args.check)
    except ResolvedMarketConfigStaleError as exc:
        parser.exit(1, f"{exc}\n")
    verb = "checked" if args.check else "wrote"
    for path in paths:
        print(f"{verb} {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
