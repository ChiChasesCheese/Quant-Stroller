"""qlab — the isolated qlib alpha-mining lab.

qlib proposes candidate factors at scale (expression engine, Alpha158/360, model zoo);
the main framework's gates (purged-CV / DSR / PBO, cost model, market structure)
dispose. Coupling is one-way: qlab imports ``quant`` (data readers, ``quant.vault``
persistence); ``src/quant`` never imports qlib. See
docs/superpowers/specs/2026-07-04-qlib-alpha-lab-design.md.
"""

__version__ = "0.1.0"
