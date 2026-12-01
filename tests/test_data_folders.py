"""server.data_dir and server.log_dir decide where Jellynouncer keeps its files, and DATA_DIR and LOG_DIR override
them: both services open the same web database in the data directory, the web interface keeps its sign-in token
secret and its SSL folder there, compiled templates are cached there, and the processes and the log viewer use the
log directory."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from jellynouncer import web_api
from jellynouncer.config_models import ConfigurationValidator, logging_settings
from jellynouncer.discord_services import DiscordNotifier

ROOT = Path(__file__).resolve().parent.parent
JELLYFIN = {"server_url": "http://jellyfin:8096", "api_key": "key", "user_id": "user"}


@pytest.mark.parametrize("variables, expected", [
    ({}, ("/srv/data", "/srv/logs", "DEBUG")),
    ({"DATA_DIR": "/env/data", "LOG_DIR": "/env/logs", "LOG_LEVEL": "WARNING"}, ("/env/data", "/env/logs", "WARNING")),
])
def test_the_folders_come_from_the_configuration_and_the_environment_overrides_them(monkeypatch, variables, expected):
    for name in ("DATA_DIR", "LOG_DIR", "LOG_LEVEL"):
        monkeypatch.delenv(name, raising=False)
    for name, value in variables.items():
        monkeypatch.setenv(name, value)

    config = ConfigurationValidator().validate_config_data({
        "jellyfin": JELLYFIN, "discord": {},
        "server": {"data_dir": "/srv/data", "log_dir": "/srv/logs", "log_level": "DEBUG"},
    })
    level, log_dir = logging_settings(config)

    assert (config.server.data_dir, log_dir, level) == expected


def test_without_a_configuration_the_log_settings_are_the_environment_or_the_defaults(monkeypatch):
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.setenv("LOG_DIR", "/env/logs")

    assert logging_settings() == ("INFO", "/env/logs")


async def test_both_services_open_the_web_database_in_the_data_directory(service, tmp_path, monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    config = SimpleNamespace(server=SimpleNamespace(data_dir=str(tmp_path)))
    web = web_api.WebInterfaceService()
    web.config = service.config = config

    await web.open_data_files()
    await service.open_web_database()

    assert web.web_db.db_path == service.web_db.db_path == tmp_path / "web_interface.db"
    assert (tmp_path / "web_interface.db").is_file()
    assert web.jwt_secret_key == (tmp_path / "jwt_secret").read_text(encoding="utf-8")
    assert web.ssl_manager.cert_dir == tmp_path / "ssl"


async def test_compiled_templates_are_cached_in_the_data_directory(tmp_path):
    config = ConfigurationValidator().validate_config_data(
        {"jellyfin": JELLYFIN, "discord": {}, "templates": {"directory": str(ROOT / "templates")}})
    notifier = DiscordNotifier(config.discord)

    await notifier.initialize(None, config.jellyfin, config.templates, config.notifications, data_dir=str(tmp_path))
    try:
        assert notifier.template_cache == str(tmp_path / "template_cache")
        assert (tmp_path / "template_cache").is_dir()
    finally:
        await notifier.cleanup()


def test_the_log_viewer_reads_the_configured_log_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(web_api.web_service, "config",
                        SimpleNamespace(server=SimpleNamespace(log_level="INFO", log_dir=str(tmp_path))))
    (tmp_path / "jellynouncer.log").write_text("line\n", encoding="utf-8")

    assert web_api.resolve_log_file("jellynouncer.log") == tmp_path / "jellynouncer.log"
