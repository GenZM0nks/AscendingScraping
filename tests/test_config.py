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

    with pytest.raises(
        ValueError,
        match=r"url_allow must be a non-empty list"
    ):
        load_config(path)


def test_load_config_reads_crawl_section_and_entry_crawl_fields(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({
        "user_agent": "bot",
        "crawl": {"db_path": "out.db", "seed_queries": {"da": ["ost"]}},
        "allowlist": [
            {"name": "w", "base_url": "https://w.example",
             "url_allow": ["^https://w[.]example/"],
             "url_deny": ["Special:"], "language": "da",
             "links_within": "mw-content-text",
             "seeds": ["https://w.example/wiki/Start#x"]},
            {"name": "l", "base_url": "https://l.example",
             "url_allow": ["^https://l[.]example/"],
             "api": {"type": "mslearn", "url": "https://l.example/api",
                     "locales": {"en": "en-us", "da": "da-dk"}}},
        ],
    }, sort_keys=False))

    config = load_config(path)

    w, learn = config.allowlist.get("w"), config.allowlist.get("l")
    assert str(config.crawl.db_path) == "out.db"
    assert config.crawl.seed_queries == {"da": ("ost",)}
    assert w.url_deny == ("Special:",)
    assert w.languages == ("da",)
    assert [str(s) for s in w.seeds] == ["https://w.example/wiki/Start#x"]
    assert learn.languages == ("en", "da") and learn.url_deny == ()
    assert w.links_within == "mw-content-text"
    assert learn.links_within is None


@pytest.mark.parametrize("links_within", [
    "#main", "main article", "div.content", "9lives", "", 3, ["main"],
])
def test_load_config_rejects_bad_links_within(tmp_path, links_within):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({
        "user_agent": "bot",
        "allowlist": [{"name": "w", "base_url": "https://w.example",
                       "url_allow": ["^https://w[.]example/"],
                       "links_within": links_within}],
    }))

    with pytest.raises(ValueError, match="links_within"):
        load_config(path)


API_URL = "https://w.example/w/api.php"


@pytest.mark.parametrize("api, match", [
    ("mediawiki", r"api must be a mapping"),
    ({"url": API_URL}, r"api\.type"),
    ({"type": "", "url": API_URL}, r"api\.type"),
    ({"type": "mediawiki"}, r"api\.url"),
    ({"type": "mediawiki", "url": "ftp://w.example"}, r"api\.url"),
    ({"type": "mediawiki", "url": API_URL, "check_robots": "no"},
     r"api\.check_robots"),
    ({"type": "mslearn", "url": API_URL, "locales": ["da"]}, r"api\.locales"),
    ({"type": "mslearn", "url": API_URL, "locales": {"da": 1}},
     r"api\.locales"),
])
def test_load_config_rejects_bad_api(tmp_path, api, match):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({
        "user_agent": "bot",
        "allowlist": [{"name": "w", "base_url": "https://w.example",
                       "url_allow": ["^https://w[.]example/"],
                       "api": api}],
    }))

    with pytest.raises(ValueError, match=match):
        load_config(path)
