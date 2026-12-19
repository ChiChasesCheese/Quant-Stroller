"""chi_mini_daily.sh: a failed fornax mirror also kills the IB paper tracking (qs-140a).

The script has two steps: (1) rsync mirrors fornax's research artifacts to
``~/.quant/from_fornax/``; (2) start the IB paper gateway and forward-track book by book. Step
(2) **does not read** step (1)'s output (``us_book_forward_track.py`` has no ``from_fornax``),
but the whole script runs under ``set -euo pipefail``, so as soon as rsync fails the entire
script exits.

Measured: fornax unreachable since 2026-11-23; for the following 16 business days the daily log
has a single line, ``ssh ... Operation timed out``, and launchctl's last exit is 255 -- paper
tracking of both books was interrupted entirely, although they could have run.

The probe runs the **real script** in a temp directory: rsync / uv / git are replaced by stubs
on PATH, the IB gateway script is replaced by a stub, and ``HOME`` points at the temp directory.
No network, no IB, no writes to the real ``~/.quant``.

**Fixed**: rsync is wrapped in an ``if``; a failure only warns and records the exit code, and
tracking runs as usual; exit code 0 all succeeded - 1 a book's tracking failed - 2 only the
mirror failed (both books were tracked). The xfail has been removed; the two tests below are now
evergreen regression guards."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "chi_mini_daily.sh"
_BOOKS = ["us_diversified", "overnight_etf"]


def _stub(path: Path, body: str) -> None:
    path.write_text("#!/bin/bash\n" + body + "\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _run(tmp_path: Path, *, rsync_exit: int, uv_exit: int = 0) -> tuple[int, list[str], str]:
    """Run the script once in the sandbox; return (exit code, books forward-tracked, merged output)."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy2(_SCRIPT, repo / "scripts" / "chi_mini_daily.sh")
    (repo / ".env").write_text("", encoding="utf-8")
    log = tmp_path / "calls.log"
    _stub(repo / "scripts" / "ib_gateway.sh", f'echo "ib_gateway $*" >> "{log}"')

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _stub(
        bin_dir / "rsync",
        f'echo "ssh: connect to host fornax: Operation timed out" >&2\nexit {rsync_exit}',
    )
    _stub(bin_dir / "uv", f'echo "uv $*" >> "{log}"\nexit {uv_exit}')
    _stub(bin_dir / "git", 'echo "abc1234"')

    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin"}
    env.pop("SKIP_FORNAX", None)
    proc = subprocess.run(
        ["/bin/bash", str(repo / "scripts" / "chi_mini_daily.sh")],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    _assert_gateway_brackets_tracking(calls)
    return proc.returncode, _tracked_books(calls), proc.stdout + proc.stderr


def _assert_gateway_brackets_tracking(calls: list[str]) -> None:
    """The gateway comes up before any book is tracked and the EXIT trap takes it down last."""
    gateway = [c for c in calls if c.startswith("ib_gateway")]
    assert gateway[:1] == ["ib_gateway up paper"], calls
    assert calls[-1] == "ib_gateway down paper", calls
    first_book = next((i for i, c in enumerate(calls) if c.startswith("uv")), len(calls))
    assert calls.index("ib_gateway up paper") < first_book, calls


def _tracked_books(calls: list[str]) -> list[str]:
    """Detector: which books the stub log shows were actually forward-tracked."""
    out: list[str] = []
    for line in calls:
        parts = line.split()
        if parts[:1] == ["uv"] and "--book" in parts:
            out.append(parts[parts.index("--book") + 1])
    return out


def test_a_failed_fornax_mirror_does_not_stop_forward_tracking(tmp_path: Path) -> None:
    rc, tracked, output = _run(tmp_path, rsync_exit=255)
    assert tracked == _BOOKS, output
    assert rc == 2, (
        "a mirror failure must still give launchd a non-zero exit code, distinct from a tracking failure (1)"
    )


def test_harness_positive_control(tmp_path: Path) -> None:
    """On mirror success both books are tracked and the exit code is 0 in the stub environment --
    the sandbox itself runs end to end and the detector can see.
    """
    rc, tracked, output = _run(tmp_path, rsync_exit=0)
    assert tracked == _BOOKS, output
    assert rc == 0, output


def test_a_book_that_fails_to_track_outranks_a_failed_mirror(tmp_path: Path) -> None:
    """A tracking failure (1) outranks a mirror-only failure (2): when both happen, report 1."""
    rc, tracked, output = _run(tmp_path, rsync_exit=255, uv_exit=1)
    assert tracked == _BOOKS, output  # one book failing must not stop the rest being tracked
    assert rc == 1, output
