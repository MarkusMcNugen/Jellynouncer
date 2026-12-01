"""Settings Jellynouncer does not read are retired: a configuration holding them still loads and the log names them
once, saving the Configuration page removes them from config.json, and the shipped config.json holds none."""
import copy
import json
import logging
from pathlib import Path

import pytest

from jellynouncer import config_models, web_api
from jellynouncer.config_models import RETIRED_SETTINGS, ConfigurationValidator

ROOT = Path(__file__).resolve().parent.parent

# Every retired setting, with the values configuration files carried them with
OLD_SETTINGS = {
    "discord": {
        "routing": {"enabled": False, "movie_types": ["Movie"], "tv_types": ["Episode", "Season", "Series"],
                    "music_types": ["Audio", "MusicAlbum", "MusicArtist"], "fallback_webhook": "default"},
        "rate_limit": {"requests_per_period": 5, "period_seconds": 2, "channel_limit_per_minute": 30},
    },
    "server": {"host": "0.0.0.0", "environment": "production", "development_mode": False,
               "show_docker_interfaces": False, "allowed_hosts": []},
    "web_interface": {"enabled": True, "host": "0.0.0.0", "jwt_secret": None, "auth_enabled": False,
                      "username": None, "password": None},
    "ssl": {"force_https": False},
    "metadata_services": {
        "omdb": {"base_url": "http://www.omdbapi.com/"},
        "tmdb": {"base_url": "https://api.themoviedb.org/3/"},
        "tvdb": {"base_url": "https://api4.thetvdb.com/v4/", "access_mode": "auto"},
    },
    "backup": {"notification_on_success": False, "notification_on_failure": True},
}


def old_configuration() -> dict:
    """A configuration that validates and holds every retired setting."""
    config = copy.deepcopy(OLD_SETTINGS)
    config["jellyfin"] = {"server_url": "http://jellyfin:8096", "api_key": "jf-key", "user_id": "user-1"}
    config["templates"] = {"directory": str(ROOT / "templates")}
    return config


def holds(config: dict, dotted: str) -> bool:
    """Whether a configuration dict holds the setting at a dotted path such as discord.routing."""
    node = config
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


@pytest.fixture
def config_file(tmp_path, monkeypatch, web_db):
    """config/config.json under a temporary working directory, holding every retired setting, beside a web
    database holding the default security settings."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(web_api.web_service, "config", None)
    monkeypatch.setattr(web_api.web_service, "web_db", web_db)
    path = tmp_path / "config" / "config.json"
    path.parent.mkdir()
    path.write_text(json.dumps(old_configuration()), encoding="utf-8")
    return path


def test_every_retired_setting_is_in_the_old_settings():
    assert sorted(name for name in RETIRED_SETTINGS if holds(OLD_SETTINGS, name)) == sorted(RETIRED_SETTINGS)


def report_lines(monkeypatch) -> list:
    """Validates the old configuration twice and returns the lines the log named retired settings in."""
    logger = ConfigurationValidator().logger
    messages = []
    handler = logging.Handler(logging.INFO)
    handler.emit = lambda record: messages.append(record.getMessage())
    previous_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        ConfigurationValidator().validate_config_data(old_configuration())
        ConfigurationValidator().validate_config_data(old_configuration())
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
    return [message for message in messages if "no longer reads" in message]


def test_a_service_process_forked_after_the_launcher_reported_reports_again_in_its_own_log(monkeypatch):
    monkeypatch.setattr(config_models, "REPORTED_RETIRED_SETTINGS", {})
    launcher_reports = report_lines(monkeypatch)
    monkeypatch.setattr(config_models.os, "getpid", lambda: 4242)

    assert (len(launcher_reports), len(report_lines(monkeypatch))) == (1, 1)


def test_a_configuration_holding_retired_settings_loads_and_the_log_names_them_once(monkeypatch):
    monkeypatch.setattr(config_models, "REPORTED_RETIRED_SETTINGS", {})

    reports = report_lines(monkeypatch)
    config = ConfigurationValidator().validate_config_data(old_configuration())

    assert len(reports) == 1
    assert [name for name in RETIRED_SETTINGS if name not in reports[0]] == []
    assert not holds(config.model_dump(), "discord.routing") and not holds(config.model_dump(), "server.host")


async def test_saving_the_configuration_page_removes_retired_settings_from_config_json(config_file):
    page = await web_api.get_config(current_user=None)

    await web_api.update_full_config(config_data=page, current_user=None)

    saved = json.loads(config_file.read_text(encoding="utf-8"))
    assert [name for name in RETIRED_SETTINGS if holds(saved, name)] == []


async def test_saving_one_setting_removes_retired_settings_from_config_json(config_file):
    await web_api.web_service.update_config("server", "port", 1990)

    saved = json.loads(config_file.read_text(encoding="utf-8"))
    assert [name for name in RETIRED_SETTINGS if holds(saved, name)] == []
    assert saved["server"]["port"] == 1990


def test_the_shipped_configuration_holds_no_retired_setting():
    shipped = json.loads((ROOT / "config" / "config.json").read_text(encoding="utf-8"))

    assert [name for name in RETIRED_SETTINGS if holds(shipped, name)] == []
