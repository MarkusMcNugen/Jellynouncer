"""The config API shows every secret as a placeholder, a placeholder sent back keeps the stored secret, the
configuration file never ends up holding a placeholder, and a rejected configuration never repeats a secret."""
import json
import logging
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import HTTPException

from jellynouncer import web_api
from jellynouncer.config_models import HIDDEN, ConfigurationValidator, is_placeholder, secret_slots

ROOT = Path(__file__).resolve().parent.parent
WEBHOOK = "https://discord.com/api/webhooks/1/stored-token"
SECRET_VALUES = ("jf-key", "stored-token", "omdb-key", "tvdb-key", "tvdb-pin", "pfx-password")
ENV_OVERRIDES = ("JELLYFIN_SERVER_URL", "JELLYFIN_API_KEY", "JELLYFIN_USER_ID", "JELLYFIN_PUBLIC_URL",
                 "DISCORD_WEBHOOK_URL", "DISCORD_WEBHOOK_URL_MOVIES", "DISCORD_WEBHOOK_URL_TV",
                 "DISCORD_WEBHOOK_URL_MUSIC", "OMDB_API_KEY", "TMDB_API_KEY", "TVDB_API_KEY", "TVDB_SUBSCRIBER_PIN",
                 "MDBLIST_API_KEY", "DATABASE_PATH", "LOG_LEVEL", "PORT")


def stored_config(tmp_path):
    """The shipped config.json with every secret set except the TMDb key."""
    config = json.loads((ROOT / "config" / "config.json").read_text(encoding="utf-8"))
    config["jellyfin"].update(server_url="http://jellyfin:8096", api_key="jf-key", user_id="user-1")
    config["discord"]["webhooks"]["default"]["url"] = WEBHOOK
    config["metadata_services"]["omdb"]["api_key"] = "omdb-key"
    config["metadata_services"]["tvdb"].update(api_key="tvdb-key", subscriber_pin="tvdb-pin")
    config["ssl"] = {"pfx_password": "pfx-password"}
    config["database"]["path"] = str(tmp_path / "data" / "items.db")
    config["templates"]["directory"] = str(ROOT / "templates")
    return config


def secrets_of(config):
    return {name: container[key] for container, key, name in secret_slots(config)}


@contextmanager
def logged(*loggers):
    messages = []
    handler = logging.Handler(logging.DEBUG)
    handler.emit = lambda record: messages.append(record.getMessage())
    for logger in loggers:
        logger.addHandler(handler)
    try:
        yield messages
    finally:
        for logger in loggers:
            logger.removeHandler(handler)


@pytest.fixture
def config_file(tmp_path, monkeypatch, web_db):
    """config/config.json under a temporary working directory, with no environment overrides set, beside a web
    database holding the default security settings."""
    for name in ENV_OVERRIDES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(web_api.web_service, "config", None)
    monkeypatch.setattr(web_api.web_service, "web_db", web_db)
    path = tmp_path / "config" / "config.json"
    path.parent.mkdir()
    return path


async def open_config_page(config_file, stored):
    config_file.write_text(json.dumps(stored), encoding="utf-8")
    web_api.web_service.config = ConfigurationValidator().validate_config_data(stored)
    return await web_api.get_config(current_user=None)


async def test_the_config_page_gets_no_secret(config_file, tmp_path):
    page = await open_config_page(config_file, stored_config(tmp_path))

    text = json.dumps(page)
    for secret in SECRET_VALUES:
        assert secret not in text
    assert page["discord"]["webhooks"]["default"]["url"] == HIDDEN
    assert page["ssl"]["pfx_password"] == HIDDEN
    assert page["metadata_services"]["tmdb"]["api_key"] is None
    assert page["discord"]["webhooks"]["movies"]["url"] is None
    assert page["jellyfin"]["server_url"] == "http://jellyfin:8096"


async def test_saving_the_config_page_unchanged_keeps_every_stored_secret(config_file, tmp_path):
    stored = stored_config(tmp_path)
    page = await open_config_page(config_file, stored)

    await web_api.update_full_config(config_data=page, current_user=None)

    saved = json.loads(config_file.read_text(encoding="utf-8"))
    assert secrets_of(saved) == secrets_of(stored)
    assert HIDDEN not in json.dumps(saved)
    assert web_api.web_service.config.ssl.pfx_password == "pfx-password"


async def test_the_config_page_shows_a_configuration_restored_or_edited_since_it_was_read(config_file, tmp_path):
    stored = stored_config(tmp_path)
    await open_config_page(config_file, stored)
    stored["server"]["log_level"] = "DEBUG"
    config_file.write_text(json.dumps(stored), encoding="utf-8")

    page = await web_api.get_config(current_user=None)

    assert page["server"]["log_level"] == "DEBUG"


async def test_the_config_page_shows_the_security_settings_in_force(config_file, tmp_path):
    stored = stored_config(tmp_path)
    stored["web_interface"]["auth_enabled"] = False
    await web_api.web_service.web_db.update_security_settings(auth_enabled=True, require_webhook_auth=True)

    page = await open_config_page(config_file, stored)

    assert (page["web_interface"]["auth_enabled"], page["web_interface"]["require_webhook_auth"]) == (True, True)


async def test_a_save_with_webhook_authentication_ticked_is_accepted_and_kept_out_of_the_file(config_file, tmp_path):
    page = await open_config_page(config_file, stored_config(tmp_path))
    page["web_interface"].update(auth_enabled=True, require_webhook_auth=True)

    await web_api.update_full_config(config_data=page, current_user=None)

    saved = json.loads(config_file.read_text(encoding="utf-8"))
    assert "require_webhook_auth" not in saved["web_interface"]


async def test_a_save_validates_the_configuration_with_the_environment_overrides(config_file, tmp_path, monkeypatch):
    stored = stored_config(tmp_path)
    stored["jellyfin"].update(server_url=None, api_key=None, user_id=None)
    monkeypatch.setenv("JELLYFIN_SERVER_URL", "http://jellyfin:8096")
    monkeypatch.setenv("JELLYFIN_API_KEY", "env-key")
    monkeypatch.setenv("JELLYFIN_USER_ID", "user-1")
    page = await open_config_page(config_file, stored)

    await web_api.update_full_config(config_data=page, current_user=None)

    saved = json.loads(config_file.read_text(encoding="utf-8"))
    assert saved["jellyfin"]["api_key"] is None
    assert web_api.web_service.config.jellyfin.api_key == "env-key"


async def test_a_save_clears_a_placeholder_the_file_holds(config_file, tmp_path, monkeypatch):
    stored = stored_config(tmp_path)
    stored["jellyfin"]["api_key"] = HIDDEN
    stored["metadata_services"]["omdb"]["api_key"] = "**HIDDEN**"
    monkeypatch.setenv("JELLYFIN_API_KEY", "env-key")
    page = await open_config_page(config_file, stored)

    await web_api.update_full_config(config_data=page, current_user=None)

    saved = json.loads(config_file.read_text(encoding="utf-8"))
    assert saved["jellyfin"]["api_key"] is None
    assert saved["metadata_services"]["omdb"]["api_key"] is None
    assert web_api.web_service.config.jellyfin.api_key == "env-key"


def test_a_placeholder_in_the_file_is_never_used_as_a_secret(tmp_path, monkeypatch):
    for name in ENV_OVERRIDES:
        monkeypatch.delenv(name, raising=False)
    stored = stored_config(tmp_path)
    stored["metadata_services"]["omdb"]["api_key"] = HIDDEN
    stored["ssl"]["pfx_password"] = "**HIDDEN**"
    validator = ConfigurationValidator()

    with logged(validator.logger) as messages:
        config = validator.validate_config_data(stored)

    assert config.metadata_services.omdb.api_key is None
    assert config.ssl.pfx_password is None
    assert stored["metadata_services"]["omdb"]["api_key"] == HIDDEN
    assert any("metadata_services.omdb.api_key" in message for message in messages)
    assert any("ssl.pfx_password" in message for message in messages)


def test_an_environment_override_replaces_a_placeholder_in_the_file(tmp_path, monkeypatch):
    for name in ENV_OVERRIDES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OMDB_API_KEY", "env-omdb")
    stored = stored_config(tmp_path)
    stored["metadata_services"]["omdb"]["api_key"] = HIDDEN

    config = ConfigurationValidator().validate_config_data(stored)

    assert config.metadata_services.omdb.api_key == "env-omdb"


async def test_a_rejected_save_repeats_no_stored_secret(config_file, tmp_path):
    stored = stored_config(tmp_path)
    page = await open_config_page(config_file, stored)
    page["ssl"].update(enabled=True, cert_type="pfx", cert_path=None)

    with logged(web_api.logger) as messages, pytest.raises(HTTPException) as raised:
        await web_api.update_full_config(config_data=page, current_user=None)

    assert raised.value.status_code == 422
    shown = json.dumps(raised.value.detail) + "\n".join(messages)
    assert "cert_path is required for PFX certificates" in shown
    for secret in SECRET_VALUES:
        assert secret not in shown
    assert json.loads(config_file.read_text(encoding="utf-8")) == stored


async def test_one_setting_sent_as_the_placeholder_keeps_the_stored_secret(config_file, tmp_path):
    stored = stored_config(tmp_path)
    config_file.write_text(json.dumps(stored), encoding="utf-8")

    await web_api.web_service.update_config("jellyfin", "api_key", HIDDEN)

    assert json.loads(config_file.read_text(encoding="utf-8"))["jellyfin"]["api_key"] == "jf-key"
    assert web_api.web_service.config.jellyfin.api_key == "jf-key"


async def test_a_rejected_setting_repeats_no_stored_secret(config_file, tmp_path):
    stored = stored_config(tmp_path)
    config_file.write_text(json.dumps(stored), encoding="utf-8")

    with logged(web_api.web_service.logger) as messages, pytest.raises(ValueError) as raised:
        await web_api.web_service.update_config("ssl", "enabled", True)

    shown = str(raised.value) + "\n".join(messages)
    assert "cert_type must be specified when SSL is enabled" in shown
    assert "pfx-password" not in shown
    assert json.loads(config_file.read_text(encoding="utf-8")) == stored


async def test_a_save_leaves_a_setting_an_environment_variable_sets_as_the_file_has_it(config_file, tmp_path,
                                                                                      monkeypatch):
    stored = stored_config(tmp_path)
    stored["server"]["log_level"] = "INFO"
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    page = await open_config_page(config_file, stored)

    await web_api.update_full_config(config_data=page, current_user=None)

    saved = json.loads(config_file.read_text(encoding="utf-8"))
    assert (page["server"]["log_level"], saved["server"]["log_level"]) == ("DEBUG", "INFO")
    assert web_api.web_service.config.server.log_level == "DEBUG"


async def test_the_page_learns_which_settings_environment_variables_set(config_file, monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("PORT", "not-a-number")

    overrides = (await web_api.get_config_environment(current_user=None))["overrides"]

    assert overrides.get("server.log_level") == "LOG_LEVEL"
    assert "server.port" not in overrides and "jellyfin.server_url" not in overrides


async def test_one_setting_an_environment_variable_sets_is_refused(config_file, tmp_path, monkeypatch):
    stored = stored_config(tmp_path)
    config_file.write_text(json.dumps(stored), encoding="utf-8")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    with pytest.raises(ValueError, match="LOG_LEVEL environment variable"):
        await web_api.web_service.update_config("server", "log_level", "WARNING")

    assert json.loads(config_file.read_text(encoding="utf-8")) == stored


async def test_a_masked_metadata_key_is_checked_as_the_stored_key(config_file, tmp_path, monkeypatch):
    checked = []

    async def check(service, api_key, pin):
        checked.append((service, api_key, pin))
        return None

    monkeypatch.setattr(web_api, "metadata_key_check", check)
    page = await open_config_page(config_file, stored_config(tmp_path))

    result = await web_api.test_metadata_service("tvdb", page["metadata_services"]["tvdb"], current_user=None)

    assert result["success"] and checked == [("tvdb", "tvdb-key", "tvdb-pin")]


async def test_a_refused_metadata_key_reports_the_services_reason(config_file, tmp_path, monkeypatch):
    async def refuse(service, api_key, pin):
        return "Invalid API key!"

    monkeypatch.setattr(web_api, "metadata_key_check", refuse)
    await open_config_page(config_file, stored_config(tmp_path))

    with pytest.raises(HTTPException) as raised:
        await web_api.test_metadata_service("omdb", {"api_key": "wrong"}, current_user=None)

    assert (raised.value.status_code, raised.value.detail) == (400, "OMDb refused the key: Invalid API key!")


def test_both_placeholder_spellings_are_placeholders_and_other_values_are_not():
    assert is_placeholder("***HIDDEN***") and is_placeholder("**HIDDEN**")
    assert not is_placeholder("HIDDEN") and not is_placeholder(None)
    assert not is_placeholder(["***HIDDEN***"]) and not is_placeholder({"key": "value"})
