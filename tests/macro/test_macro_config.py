"""EODHD API key flows from env into Settings (no network)."""

from __future__ import annotations


def test_eodhd_api_key_reads_from_env(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("EODHD_API_KEY", "test.token.123")
    from quant.config import settings as get_settings

    get_settings.cache_clear()
    assert get_settings().eodhd_api_key == "test.token.123"
    get_settings.cache_clear()


def test_eodhd_api_key_defaults_empty(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # Bypass any local .env so we test the field's compiled-in default, not the
    # developer's key file.
    monkeypatch.delenv("EODHD_API_KEY", raising=False)
    from quant.config import Settings

    assert Settings(_env_file=None).eodhd_api_key == ""
