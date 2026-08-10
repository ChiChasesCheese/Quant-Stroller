"""docsgov.refs — deterministic doc-drift gate: every backtick reference in the docs
(file path / quant module path / CLI subcommand) must exist in the repo.

This is the machine-checkable 80% of what the 2026-07-11 manual doc audits found
(`--engine vbt`, deleted-module mentions, stale path enumerations). Hermetic: runs
on a tmp mini-repo fixture; the real-repo run is wired in CI.
"""

from __future__ import annotations

from pathlib import Path

from quant.docsgov.refs import (
    Finding,
    cli_commands_from_ast,
    scan_refs,
    verify_refs,
)


def _mini_repo(tmp_path: Path) -> Path:
    (tmp_path / "src/quant/data").mkdir(parents=True)
    (tmp_path / "src/quant/__init__.py").write_text("")
    (tmp_path / "src/quant/data/__init__.py").write_text("")
    (tmp_path / "src/quant/data/provision.py").write_text(
        "def resolve_baseline_root():\n    return None\n\n\nclass Provisioner:\n    pass\n"
    )
    (tmp_path / "src/quant/cli.py").write_text(
        "import click\n\n"
        "@click.group()\ndef cli():\n    pass\n\n"
        "@cli.command()\ndef ingest():\n    pass\n\n"
        '@cli.command("factor-report")\ndef factor_report():\n    pass\n\n'
        "@cli.command()\ndef scout_video():\n    pass\n"
    )
    # Commands live in the owning package's commands.py since qs-e1nu.11; cli.py above is
    # the legacy shape, kept in the fixture so both are covered.
    (tmp_path / "src/quant/data/commands.py").write_text(
        "import click\n\n"
        '@click.command("data-health")\ndef data_health_cmd():\n    pass\n\n'
        "@click.command()\ndef symbols():\n    pass\n\n"
        "def register(cli):\n    cli.add_command(data_health_cmd)\n"
    )
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/seed.py").write_text("")
    return tmp_path


class TestScanRefs:
    def test_extracts_paths_modules_and_cli(self) -> None:
        text = (
            "读 `scripts/seed.py`,模块 `quant.data.provision`,函数 "
            "`quant.data.provision.resolve_baseline_root`,命令 `quant ingest` 与 "
            "`uv run quant factor-report --fit gls`。"
        )
        refs = scan_refs(text)
        got = {(r.kind, r.target) for r in refs}
        assert ("path", "scripts/seed.py") in got
        assert ("module", "quant.data.provision") in got
        assert ("module", "quant.data.provision.resolve_baseline_root") in got
        assert ("cli", "ingest") in got
        assert ("cli", "factor-report") in got

    def test_ignores_placeholders_urls_and_globs(self) -> None:
        text = (
            "占位 `docs/ideas/<思路名>.md`、glob `research/*_e2e.py`、模板 "
            "`config/markets/{market}.yaml`、URL `https://x.com/a.py`、"
            "泛指 `quant.<module>`"
        )
        assert scan_refs(text) == []

    def test_fenced_code_blocks_are_skipped(self) -> None:
        # code EXAMPLES may legitimately show hypothetical paths/commands;
        # the gate audits prose claims (inline backticks), not tutorials.
        text = "```bash\nuv run quant nonexistent-cmd\ncat missing/file.py\n```\n"
        assert scan_refs(text) == []


class TestCliCommandsFromAst:
    def test_collects_from_the_packages_not_only_the_loader(self, tmp_path: Path) -> None:
        """qs-e1nu.11: cli.py names no command, so a loader-only scan returns nothing and
        every `quant <cmd>` reference in the docs stops being checked — green, guarding
        nothing. Both shapes must be visible."""
        root = _mini_repo(tmp_path)
        cli = cli_commands_from_ast(root / "src/quant/cli.py")
        assert {"ingest", "factor-report", "scout-video"} <= cli  # legacy: in cli.py
        assert {"data-health", "symbols"} <= cli  # current: in a package's commands.py

    def test_register_helpers_are_not_mistaken_for_commands(self, tmp_path: Path) -> None:
        root = _mini_repo(tmp_path)
        assert "register" not in cli_commands_from_ast(root / "src/quant/cli.py")


class TestVerifyRefs:
    def test_existing_targets_pass_and_missing_fail(self, tmp_path: Path) -> None:
        root = _mini_repo(tmp_path)
        cli = cli_commands_from_ast(root / "src/quant/cli.py")
        assert {"ingest", "factor-report", "scout-video"} <= cli
        text = (
            "`scripts/seed.py` `scripts/gone.py` `quant.data.provision` "
            "`quant.data.gone` `quant.data.provision.resolve_baseline_root` "
            "`quant.data.provision.gone_fn` `quant ingest` `quant gone-cmd`"
        )
        findings = verify_refs(scan_refs(text), root, cli, doc="d.md")
        bad = {f.target for f in findings}
        assert bad == {
            "scripts/gone.py",
            "quant.data.gone",
            "quant.data.provision.gone_fn",
            "gone-cmd",
        }
        assert all(isinstance(f, Finding) and f.doc == "d.md" for f in findings)

    def test_module_attribute_resolves_via_ast(self, tmp_path: Path) -> None:
        root = _mini_repo(tmp_path)
        ok = verify_refs(scan_refs("`quant.data.provision.Provisioner`"), root, set(), doc="d.md")
        assert ok == []

    def test_allowlist_suppresses_findings(self, tmp_path: Path) -> None:
        root = _mini_repo(tmp_path)
        findings = verify_refs(
            scan_refs("`scripts/gone.py`"), root, set(), doc="d.md", allow={"scripts/gone.py"}
        )
        assert findings == []
