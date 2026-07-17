"""R2 artifact store — no network; mocks the boto3 client via _client."""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from quant.data.storage import r2_artifacts as r2


def _local_artifact(tmp_path):  # type: ignore[no-untyped-def]
    d = tmp_path / "art" / "uni"
    d.mkdir(parents=True)
    (d / "v1.parquet").write_text("parquet-bytes")
    (d / "v1.manifest.json").write_text("{}")
    return tmp_path / "art"


def test_push_uploads_parquet_and_manifest(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    root = _local_artifact(tmp_path)
    fake = Mock()
    monkeypatch.setattr(r2, "_client", lambda: (fake, "bucket"))
    keys = r2.push_artifact("uni", "v1", local_root=root)
    assert fake.upload_file.call_count == 2
    assert keys == ["uni/v1.parquet", "uni/v1.manifest.json"]


def test_pull_local_hit_skips_network(tmp_path) -> None:  # type: ignore[no-untyped-def]
    root = _local_artifact(tmp_path)
    # no _client mock — a local hit must not call R2 at all
    path = r2.pull_artifact("uni", "v1", local_root=root)
    assert path.exists()


def test_pull_downloads_when_missing(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    fake = Mock()
    monkeypatch.setattr(r2, "_client", lambda: (fake, "bucket"))
    path = r2.pull_artifact("uni", "v1", local_root=tmp_path / "art")
    assert fake.download_file.call_count >= 1
    assert path == tmp_path / "art" / "uni" / "v1.parquet"


def test_missing_config_raises(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    for k in r2._KEYS:
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError):
        r2._config()
