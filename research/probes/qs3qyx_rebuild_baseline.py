"""One-off remediation script for qs-3qyx: rebuild the stale SPY/QQQ/IWM/DIA rows in
.baseline_cache through the already-fixed EODHDEODSource(adjusted=True) (commit 8423f164
rescales open/high/low onto the adjusted_close basis). Not part of the shipped test suite;
kept under research/logs as a reproducibility record per the ticket's "缓存重建写成可复现命令"
requirement. .baseline_cache itself is gitignored and not committed.
"""

from __future__ import annotations

from quant.data.provision import ensure_remote_baseline

UNIVERSE = [
    {"code": "SPY", "start": "2004-01-02"},
    {"code": "QQQ", "start": "2004-01-02"},
    {"code": "IWM", "start": "2004-01-02"},
    {"code": "DIA", "start": "2004-01-02"},
]


def main() -> None:
    root = ensure_remote_baseline(universe=UNIVERSE)
    print("provisioned to", root)


if __name__ == "__main__":
    main()
