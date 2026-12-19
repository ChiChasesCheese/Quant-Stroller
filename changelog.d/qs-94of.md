## 2026-10-11 · triage-queue --json/--text paired switch (qs-94of, #722)

- **Fix**: `--json` of `quant triage-queue` was a single-name `is_flag=True, default=True`, so passing `--json` under Click actually flipped it to False and printed text. It is now `--json/--text` (default JSON, `--text` human-readable); a bare call behaves as before. Probe `tests/probes/test_qs_94of.py` had its xfail removed and is now a permanent regression guard; CLI help golden regenerated. Supersedes #720.
