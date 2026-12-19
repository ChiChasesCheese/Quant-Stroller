import json

import pytest
from click.testing import CliRunner


# qs-94of is fixed (paired --json/--text switches): the xfail was removed, now a permanent
# regression guard (probes/README).
def test_triage_queue_json_flag_emits_json_when_passed(tmp_path) -> None:
    from quant.cli import cli
    from quant.scout.triage import RawIdea, record_raw_idea

    root = tmp_path / "ideas"
    record_raw_idea(
        RawIdea(
            idea_id="probe0000001",
            source="arxiv",
            title="probe idea",
            url="http://example.invalid/probe",
            summary="probe",
            bucket="formula_space",
            harvested_at="2026-09-24",
            raw={},
        ),
        root=root,
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["triage-queue", "--json", "--root", str(root)])

    assert result.exit_code == 0
    try:
        parsed = json.loads(result.output)
    except json.JSONDecodeError:
        pytest.fail(
            f"--json should output a parseable JSON array, but actually output human-readable text: {result.output[:120]!r}"
        )
    assert isinstance(parsed, list)


def test_triage_queue_json_flag_probe_detects_known_inversion_positive_control() -> None:
    import click

    @click.command()
    @click.option("--json", "as_json", is_flag=True, default=True)
    def cmd(as_json: bool) -> None:
        click.echo(f"as_json={as_json}")

    runner = CliRunner()
    with_flag = runner.invoke(cmd, ["--json"])
    without_flag = runner.invoke(cmd, [])

    assert "as_json=False" in with_flag.output
    assert "as_json=True" in without_flag.output


def test_triage_queue_default_and_text_switch(tmp_path) -> None:
    from quant.cli import cli

    runner = CliRunner()
    root = str(tmp_path / "ideas")
    assert json.loads(runner.invoke(cli, ["triage-queue", "--root", root]).output) == []
    text = runner.invoke(cli, ["triage-queue", "--text", "--root", root])
    assert text.exit_code == 0
    assert not text.output.lstrip().startswith("[")
