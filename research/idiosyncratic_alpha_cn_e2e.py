"""Idiosyncratic alpha on the A-share WIDE cross-section — the breadth rerun of the P0 study.

Same engine as ``idiosyncratic_alpha_e2e.py`` (:mod:`quant.experiment.idiosyncratic`), one loader
swap: the committed ~89 us.stock mega-caps become the fornax jqdata zz1000 panel (1000+ names,
survivorship-free, pre_close-adjusted, PIT-masked). Breadth is the whole point — the mega-cap
verdict was "raw momentum is 74% a factor bet, residual part ~0", but ``IR = IC x sqrt(Breadth)``
means a thin universe can't distinguish a dead specific edge from a starved one. 1000+ names is
where residual momentum/reversal finally gets a fair test.

Two A-share realities the engine already handles:

* **No single-stock shorts.** ``long_only=True`` builds a long-only top-quintile tilt (the
  dollar-neutral L/S would FAIL the ``cn.stock`` trade_mode gate — you can't short single names).
* **T+1 / ±price-limits / no-short** are enforced causally in the gate via
  ``MarketStructure.from_market("cn.stock").as_construct()``.

Cost: ``FEE_BPS = 15`` per side (≈2.5bps commission + 5bps sell stamp duty + spread), matching
``cn_ashare_smoke_e2e.py``. Data lives on fornax, so run it there:

    # from local (pushes committed main, runs in the zc env on ~/dataset):
    scripts/fornax 'python research/idiosyncratic_alpha_cn_e2e.py'
    # long job (1000+ names) — prefer tmux + log:
    scripts/fornax 'tmux new -d -s IDIO "~/miniconda3/bin/conda run --no-capture-output -n zc \\
        python research/idiosyncratic_alpha_cn_e2e.py > research/logs/idio_cn.log 2>&1"'
"""

from __future__ import annotations

import tempfile
import warnings
from pathlib import Path

from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_ohlcv_panels
from quant.experiment.idiosyncratic import idiosyncratic_study, print_study_table

UNIVERSE = "zz1000"
FEE_BPS = 15.0  # A-share per side: ~2.5 commission + 5 stamp (sell) + spread


def main() -> None:
    warnings.filterwarnings("ignore")
    panels = cn_ohlcv_panels(UNIVERSE)
    close, volume = panels["close"], panels["volume"]
    print(
        f"A-share {UNIVERSE}: {close.shape[1]} names, "
        f"{close.index[0].date()} -> {close.index[-1].date()} (survivorship-free, PIT-masked)\n"
    )
    construct = MarketStructure.from_market("cn.stock").as_construct()
    with tempfile.TemporaryDirectory() as d:
        table = idiosyncratic_study(
            close,
            volume,
            market="cn.stock",
            fee_bps=FEE_BPS,
            ledger_root=Path(d),
            long_only=True,  # no single-stock shorts on A-share -> long-only top-quintile tilt
            construct=construct,  # T+1 / price-limits / no-short enforced in the gate
            n_trials=4,  # 2 signal families x 2 (raw/residual) tried
        )
    print_study_table(table)
    print(
        "\nbreadth check: this is the wide-universe verdict the mega-cap run pointed to. If the"
        " residual books' factor-risk % drops AND a residual Sharpe finally clears the gate here,"
        " the specific edge is real and was breadth-starved on the mega-caps; if they still die,"
        " residual momentum/reversal has no idiosyncratic alpha even at A-share breadth."
    )


if __name__ == "__main__":
    main()
