"""Collaboration with ChatGPT again."""

import pytest
import yaml

from ascendingscraping.config.config import (
    PolitenessConfiguration,
    _enforce_minimum_politeness_config,
    load_config
)


def test_politeness_config_uses_dataclass_defaults_when_values_are_missing():
    assert _enforce_minimum_politeness_config({}) == PolitenessConfiguration()


def test_politeness_config_clamps_values_below_minimum():
    config = _enforce_minimum_politeness_config({
        "delay_seconds": 0,
        "max_crawl_delay_seconds": -1,
        "timeout_seconds": 0.5,
        "max_retries": 0,
    })

    assert config == PolitenessConfiguration(
        delay_seconds=1.0,
        max_crawl_delay_seconds=1.0,
        timeout_seconds=1.0,
        max_retries=1,
    )


def test_politeness_config_invalid_values_fall_back_to_defaults(capsys):
    config = _enforce_minimum_politeness_config({
        "delay_seconds": "slow",
        "max_crawl_delay_seconds": float("nan"),
        "timeout_seconds": True,
        "max_retries": None,
    })

    assert config == PolitenessConfiguration()
    assert capsys.readouterr().out.count("using default") == 4


def test_load_config_reads_yaml_and_applies_defaults(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        yaml.safe_dump({"user_agent": "  TestBot/1.0  "}),
        encoding="utf-8",
    )

    config = load_config(path)

    assert config.user_agent == "TestBot/1.0"
    assert config.max_pages == 50
    assert config.max_failed_pages == 10
    assert config.politeness == PolitenessConfiguration()
    assert list(config.allowlist) == []


def test_load_config_rejects_blank_user_agent(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("user_agent: '   '\n", encoding="utf-8")

    with pytest.raises(ValueError, match="user_agent is required"):
        load_config(path)


@pytest.mark.parametrize("max_pages", [0, -1])
def test_load_config_rejects_max_pages_below_one(tmp_path, max_pages):
    path = tmp_path / "config.yaml"
    path.write_text(
        yaml.safe_dump({"user_agent": "TestBot/1.0", "max_pages": max_pages}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="max_pages must be >= 1"):
        load_config(path)


def test_load_config_rejects_scalar_url_allow(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        yaml.safe_dump({
            "user_agent": "TestBot/1.0",
            "allowlist": [{
                "name": "example",
                "base_url": "https://example.com/",
                "url_allow": r"^https://example\.com/public/",
            }],
        }),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=r"url_allow must be a non-empty list"):
        load_config(path)
