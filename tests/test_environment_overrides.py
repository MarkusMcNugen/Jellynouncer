"""Each environment variable the configuration reads sets the setting it names, and the configuration still
validates with it set; a variable a library wrote into the environment is not taken for one."""
import pytest

from jellynouncer.config_models import ConfigurationValidator
from jellynouncer.metadata_tmdb import TMDbAPI

FILE = {
    "jellyfin": {"server_url": "http://jellyfin:8096", "api_key": "0123456789abcdef" * 2,
                 "user_id": "fedcba9876543210" * 2},
    "discord": {"webhooks": {"default": {"name": "General", "enabled": True,
                                         "url": "https://discord.com/api/webhooks/1/general"}}},
}


@pytest.mark.parametrize("variable, value, setting", [
    ("TVDB_CACHE_TTL_HOURS", "12", lambda config: config.metadata_services.tvdb_cache_ttl_hours == 12),
    ("TVDB_SUBSCRIBER_PIN", "4321", lambda config: config.metadata_services.tvdb.subscriber_pin == "4321"),
    ("TMDB_API_KEY", "tmdb-from-env", lambda config: config.metadata_services.tmdb.api_key == "tmdb-from-env"),
    ("OMDB_API_KEY", "omdb-from-env", lambda config: config.metadata_services.omdb.api_key == "omdb-from-env"),
    ("MDBLIST_API_KEY", "mdb-from-env", lambda config: config.metadata_services.mdblist.api_key == "mdb-from-env"),
    ("BACKUP_MAX_COUNT", "4", lambda config: config.backup.max_backups == 4),
    ("FILTER_DELETES", "false", lambda config: config.notifications.filter_deletes is False),
])
def test_an_environment_variable_sets_its_setting(monkeypatch, variable, value, setting):
    monkeypatch.setenv(variable, value)

    assert setting(ConfigurationValidator().validate_config_data(FILE))


def test_the_key_tmdbv3api_keeps_in_the_environment_is_not_an_override(monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "unset")
    monkeypatch.delenv("TMDB_API_KEY")
    TMDbAPI(api_key="running-key", enabled=True)
    saved = {**FILE, "metadata_services": {"tmdb": {"enabled": True, "api_key": "saved-key"}}}

    config = ConfigurationValidator().validate_config_data(saved)

    assert config.metadata_services.tmdb.api_key == "saved-key"
