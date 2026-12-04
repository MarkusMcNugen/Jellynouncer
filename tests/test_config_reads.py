"""A process validates a configuration file once while the file's bytes and the environment overrides stay the same:
a later read gets its own copy of that configuration, and a changed file or override is read and validated again. A
value a library set in the environment for itself is no override, so it changes nothing."""
import json
from pathlib import Path

import pytest

from jellynouncer import config_models
from jellynouncer.config_models import ConfigurationValidator

ROOT = Path(__file__).resolve().parent.parent
OVERRIDES = ("JELLYFIN_SERVER_URL", "JELLYFIN_API_KEY", "JELLYFIN_USER_ID", "JELLYFIN_PUBLIC_URL", "DISCORD_WEBHOOK_URL",
             "DISCORD_WEBHOOK_URL_MOVIES", "DISCORD_WEBHOOK_URL_TV", "DISCORD_WEBHOOK_URL_MUSIC", "OMDB_API_KEY",
             "TMDB_API_KEY", "TVDB_API_KEY", "TVDB_SUBSCRIBER_PIN", "MDBLIST_API_KEY", "DATABASE_PATH", "LOG_LEVEL",
             "PORT")


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    """The shipped config.json with a Jellyfin server and a webhook filled in, as a file, with none of the overrides
    above set; returns the file, its settings and the paths each validator has parsed, one entry per parse."""
    for name in OVERRIDES:
        monkeypatch.delenv(name, raising=False)
    settings = json.loads((ROOT / "config" / "config.json").read_text(encoding="utf-8"))
    settings["jellyfin"].update(server_url="http://jellyfin:8096", api_key="0123456789abcdef" * 2,
                                user_id="fedcba9876543210" * 2)
    settings["discord"]["webhooks"]["default"]["url"] = "https://discord.com/api/webhooks/1/general"
    settings["templates"]["directory"] = str(ROOT / "templates")
    path = tmp_path / "config.json"
    path.write_text(json.dumps(settings), encoding="utf-8")

    parsed = []
    parse = ConfigurationValidator._load_config_file

    def counted(self, config_path, contents):
        parsed.append(config_path)
        return parse(self, config_path, contents)

    monkeypatch.setattr(ConfigurationValidator, "_load_config_file", counted)
    return path, settings, parsed


def test_a_second_read_of_the_unchanged_file_is_a_copy_of_the_first(config_file):
    path, _, parsed = config_file
    first = ConfigurationValidator().load_and_validate_config(str(path))
    first.server.port = 1

    second = ConfigurationValidator().load_and_validate_config(str(path))

    assert parsed == [str(path)]
    assert (second.server.port, second is first) == (1984, False)


def test_a_changed_file_is_read_again(config_file):
    path, settings, parsed = config_file
    ConfigurationValidator().load_and_validate_config(str(path))
    settings["server"]["port"] = 2000
    path.write_text(json.dumps(settings), encoding="utf-8")

    config = ConfigurationValidator().load_and_validate_config(str(path))

    assert (parsed, config.server.port) == ([str(path)] * 2, 2000)


def test_a_changed_environment_override_is_read_again(config_file, monkeypatch):
    path, _, parsed = config_file
    ConfigurationValidator().load_and_validate_config(str(path))
    monkeypatch.setenv("PORT", "2001")

    config = ConfigurationValidator().load_and_validate_config(str(path))

    assert (parsed, config.server.port) == ([str(path)] * 2, 2001)


def test_a_value_a_library_set_for_itself_changes_nothing(config_file, monkeypatch):
    path, _, parsed = config_file
    ConfigurationValidator().load_and_validate_config(str(path))
    monkeypatch.setitem(config_models.LIBRARY_ENVIRONMENT, "TMDB_API_KEY", "the library's own key")
    monkeypatch.setenv("TMDB_API_KEY", "the library's own key")

    ConfigurationValidator().load_and_validate_config(str(path))

    assert parsed == [str(path)]
