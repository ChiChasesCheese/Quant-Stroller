"""Config consolidation (qs-6yyk.8, epic qs-6yyk codebase shrink 2026-08) -- ADR-0012 probe.

The audit (D14/S8/S9/T14/X8, regex scan of src/tests/research/scripts/config/.github) found two
kinds of sediment:

1. 7 of the 23 ``Settings`` fields have zero readers: ``binance_api_key/secret/testnet``,
   ``polygon_api_key``, ``tushare_token``, ``pmdata_api_key`` (its only reader
   ``scripts/pmdata_archive.py`` now reads ``os.environ.get("PMDATA_API_KEY")`` directly),
   ``quant_log_level`` (the CLI uses its own ``--log-level`` and never read this field). Before
   deleting, each was verified one by one with ``rg -w`` to have reader count = 0.
2. ``CN_DATASET`` / ``FORNAX_DATASET`` each had 3 direct reads: the canonical read points are
   ``quant.data.cn_ashare.cn_root`` / ``cn_archive_root``; ``sources/cn_stock_src.py``,
   ``sources/spliced_cn_src.py``, ``data/crossasset.py`` (**a module-level ``DS`` constant, read
   once at import time, cannot be monkeypatched**) and ``data/options/provider.py`` each
   re-read it themselves. All now call the canonical helper; ``crossasset.DS`` became a
   function call (``cn_archive_root()`` is called each time it is used, not computed once at
   import time).

This is a wrap-up probe, not a bug probe: red then green within the same PR, no xfail -- it is
a permanent regression guard (if anyone puts another unread provider key into ``Settings``, or
hand-rolls another ``os.environ.get("CN_DATASET")``, it goes red immediately).

The positive control pins "the probe measures these 7+2 specific points, not testing
Settings/cn_ashare to destruction": ``eodhd_api_key`` is still there; ``okx_api_key`` is still
there; ``cn_root`` is importable and callable; the total ``Settings`` field count really did
go down (new fields did not cancel the count out and fake diff=0 to slip through).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src" / "quant"

_RETIRED_SETTINGS_FIELDS = (
    "binance_api_key",
    "binance_api_secret",
    "binance_testnet",
    "polygon_api_key",
    "tushare_token",
    "pmdata_api_key",
    "quant_log_level",
)


def test_retired_fields_are_gone_from_settings() -> None:
    from quant.config import Settings

    present = set(_RETIRED_SETTINGS_FIELDS) & set(Settings.model_fields)
    assert not present, (
        f"these zero-reader fields should have been deleted from Settings: {sorted(present)}"
    )


def test_settings_field_count_actually_shrank() -> None:
    """Anti-forgery: the field count really dropped by 7, not delete 7 add 7 so the count fools the
    assertion above.
    """
    from quant.config import Settings

    # Before the consolidation Settings.model_fields had 23 fields (the count measured in the ticket
    # description); after deleting 7 zero-reader fields it should be 16.
    assert len(Settings.model_fields) == 23 - len(_RETIRED_SETTINGS_FIELDS)


def test_positive_control_surviving_provider_keys_untouched() -> None:
    """Positive control: not one field of the same kind (provider keys that have readers) was
    deleted by mistake.
    """
    from quant.config import Settings

    for field in ("eodhd_api_key", "okx_api_key", "okx_api_secret", "alpaca_api_key"):
        assert field in Settings.model_fields, (
            f"{field} should not have been touched by this ticket"
        )


def _literal_string_args(call_name_suffix: str, keys: tuple[str, ...]) -> dict[str, list[str]]:
    """Count the files in ``src/quant`` (except ``cn_ashare.py``) in which each literal env key
    appears -- the ast version of a rough rg.
    """
    hits: dict[str, list[str]] = {k: [] for k in keys}
    for path in sorted(SRC.rglob("*.py")):
        if path.name == "cn_ashare.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and node.args
            ):
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and arg.value in keys:
                    hits[arg.value].append(str(path.relative_to(REPO)))
    return hits


@pytest.mark.parametrize("env_key", ["CN_DATASET", "FORNAX_DATASET"])
def test_dataset_env_key_has_exactly_one_reader_outside_cn_ashare(env_key: str) -> None:
    """``CN_DATASET``/``FORNAX_DATASET`` used to each be read redundantly at 2 places
    (one in cn_stock_src/spliced_cn_src, one in crossasset/provider); after switching to the
    canonical cn_ashare helper, the literal ``os.environ.get("CN_DATASET"/...)`` should no
    longer be found anywhere outside ``cn_ashare.py``."""
    hits = _literal_string_args("get", (env_key,))
    assert hits[env_key] == [], (
        f"{env_key} is still read directly outside cn_ashare.py: {hits[env_key]}"
    )


def test_cn_ashare_itself_is_the_single_reader() -> None:
    tree = ast.parse((SRC / "data" / "cn_ashare.py").read_text(encoding="utf-8"))
    keys = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
            and isinstance(node.args[0], ast.Constant)
        ):
            keys.add(node.args[0].value)
    assert {"CN_DATASET", "FORNAX_DATASET"} <= keys


def test_crossasset_module_has_no_module_level_ds_constant() -> None:
    """``crossasset.DS`` used to be a module-level constant computed once at import time (cannot
    be monkeypatched). After the consolidation either the name does not exist, or it is a
    function -- it can no longer be a string/Path constant evaluated at import time."""
    import quant.data.crossasset as crossasset

    ds = getattr(crossasset, "DS", None)
    assert ds is None or callable(ds), (
        "crossasset.DS is still a module-level constant (cannot be monkeypatched) -- qs-6yyk.8 requires it to become a function call"
    )


def test_crossasset_reads_fornax_dataset_via_canonical_helper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Behaviour probe: after monkeypatching ``FORNAX_DATASET``, the crossasset loader reads the
    new value **at call time** -- if it were still a module-level constant, monkeypatching
    after import would keep the old value, and this goes red."""
    import importlib

    import quant.data.crossasset as crossasset

    importlib.reload(crossasset)  # make sure we start from a clean import state
    monkeypatch.setenv("FORNAX_DATASET", "/tmp/qs-6yyk-8-probe-root")
    with pytest.raises(FileNotFoundError) as exc:
        crossasset.cn_futures_continuous("IF8888.CCFX")
    assert "qs-6yyk-8-probe-root" in str(exc.value)


def test_positive_control_cn_root_importable_and_callable() -> None:
    from quant.data.cn_ashare import cn_root

    assert callable(cn_root)
    assert str(cn_root("/tmp/x")) == "/tmp/x" or Path(cn_root("/tmp/x")) == Path("/tmp/x")


def test_env_reads_whitelist_guard_exists() -> None:
    """Section C backstop: the allowlist guard test file really exists and its test cases can be
    collected (not an empty file slipping through).
    """
    guard = REPO / "tests" / "architecture" / "test_env_reads_whitelist.py"
    assert guard.is_file()
    tree = ast.parse(guard.read_text(encoding="utf-8"))
    test_funcs = [
        n.name
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
    ]
    assert test_funcs, "the allowlist guard file has not a single test_ function"
