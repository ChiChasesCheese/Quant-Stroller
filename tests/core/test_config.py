from quant.config import load_yaml, market_config, settings


def test_load_yaml_base() -> None:
    cfg = load_yaml("base")
    assert "runtime" in cfg
    assert "risk" in cfg
    assert cfg["risk"]["max_position_pct"] > 0


def test_market_config_us_stock() -> None:
    cfg = market_config("us.stock")
    assert cfg["calendar"] == "XNYS"
    assert cfg["session"]["regular_open"] == "09:30"


def test_market_config_crypto_24x7() -> None:
    cfg = market_config("crypto.spot")
    assert cfg["calendar"] == "24x7"


def test_settings_defaults() -> None:
    s = settings()
    # Paper-first default
    assert "paper" in s.alpaca_base_url
    assert str(s.quant_duckdb_path).endswith(".duckdb")
