"""Cloudflare R2 (S3-compatible) artifact store.

Push/pull versioned data artifacts so independent cloud sandboxes share the bulk
dataset (e.g. the 15MB PIT panel) instead of each re-fetching/re-building it. R2's
zero egress fee makes it the right home for data every 12h run pulls.

Requires the ``cloud`` extra (``uv sync --extra cloud``) and four env vars:
``R2_ENDPOINT_URL``, ``R2_BUCKET``, ``R2_ACCESS_KEY_ID``, ``R2_SECRET_ACCESS_KEY``.
Layout in the bucket mirrors local: ``<name>/<version>.parquet`` (+ ``.manifest.json``)."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Any

_KEYS = ("R2_ENDPOINT_URL", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")


def _config() -> dict[str, str]:
    cfg = {k: os.environ.get(k, "") for k in _KEYS}
    missing = [k for k, v in cfg.items() if not v]
    if missing:
        raise RuntimeError(f"R2 not configured — set env vars: {missing}")
    return cfg


def _client() -> tuple[Any, str]:
    """Return (boto3 S3 client pointed at R2, bucket name)."""
    import boto3

    cfg = _config()
    client = boto3.client(
        "s3",
        endpoint_url=cfg["R2_ENDPOINT_URL"],
        aws_access_key_id=cfg["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=cfg["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
    )
    return client, cfg["R2_BUCKET"]


def _keys(name: str, version: str) -> tuple[str, str]:
    base = f"{name}/{version}"
    return f"{base}.parquet", f"{base}.manifest.json"


def push_artifact(name: str, version: str, *, local_root: Path | str) -> list[str]:
    """Upload ``<local_root>/<name>/<version>.{parquet,manifest.json}`` to R2.

    Returns the object keys uploaded."""
    client, bucket = _client()
    art_dir = Path(local_root) / name
    parquet_key, manifest_key = _keys(name, version)
    uploaded: list[str] = []
    for fname, key in (
        (f"{version}.parquet", parquet_key),
        (f"{version}.manifest.json", manifest_key),
    ):
        path = art_dir / fname
        if path.exists():
            client.upload_file(str(path), bucket, key)
            uploaded.append(key)
    return uploaded


def pull_artifact(name: str, version: str, *, local_root: Path | str) -> Path:
    """Download the artifact from R2 to local if missing; return the parquet path.

    A local hit returns immediately without touching R2 (so cached sandboxes are free)."""
    art_dir = Path(local_root) / name
    parquet_path = art_dir / f"{version}.parquet"
    if parquet_path.exists():
        return parquet_path
    art_dir.mkdir(parents=True, exist_ok=True)
    parquet_key, manifest_key = _keys(name, version)
    client, bucket = _client()
    client.download_file(bucket, parquet_key, str(parquet_path))
    with contextlib.suppress(Exception):  # manifest is optional; parquet is what matters
        client.download_file(bucket, manifest_key, str(art_dir / f"{version}.manifest.json"))
    return parquet_path
