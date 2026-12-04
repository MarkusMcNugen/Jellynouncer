"""Settings saved to the configuration file reach the running webhook service without a restart: the next
notification is routed and judged with them, the notification queue carries over, and a file that does not validate
leaves the running settings in place."""
import json
import time
from pathlib import Path

import pytest

from jellynouncer.change_detector import ChangeDetector
from jellynouncer.config_models import ConfigurationValidator
from jellynouncer.database_models import DatabaseItem
from jellynouncer.discord_services import DiscordNotifier
from jellynouncer.media_models import MediaItem
from jellynouncer.webhook_models import WebhookPayload

ROOT = Path(__file__).resolve().parent.parent
GENERAL = "https://discord.com/api/webhooks/1/general"
MOVIES = "https://discord.com/api/webhooks/2/movies"
ENV_OVERRIDES = ("JELLYFIN_SERVER_URL", "JELLYFIN_API_KEY", "JELLYFIN_USER_ID", "JELLYFIN_PUBLIC_URL",
                 "DISCORD_WEBHOOK_URL", "DISCORD_WEBHOOK_URL_MOVIES", "DISCORD_WEBHOOK_URL_TV",
                 "DISCORD_WEBHOOK_URL_MUSIC", "OMDB_API_KEY", "TMDB_API_KEY", "TVDB_API_KEY", "TVDB_SUBSCRIBER_PIN",
                 "MDBLIST_API_KEY", "DATABASE_PATH", "LOG_LEVEL", "PORT")


def saved_settings(tmp_path):
    """The shipped config.json with a Jellyfin server and a general webhook filled in."""
    settings = json.loads((ROOT / "config" / "config.json").read_text(encoding="utf-8"))
    settings["jellyfin"].update(server_url="http://jellyfin:8096", api_key="0123456789abcdef" * 2,
                                user_id="fedcba9876543210" * 2)
    settings["discord"]["webhooks"]["default"]["url"] = GENERAL
    settings["templates"]["directory"] = str(ROOT / "templates")
    settings["database"]["path"] = str(tmp_path / "items.db")
    return settings


@pytest.fixture
async def running(service, tmp_path, monkeypatch):
    """The service running with the settings saved_settings writes, a real Discord notifier among its parts."""
    for name in ENV_OVERRIDES:
        monkeypatch.delenv(name, raising=False)
    settings = saved_settings(tmp_path)
    service.config_file.write_text(json.dumps(settings), encoding="utf-8")
    service.config = ConfigurationValidator().load_and_validate_config(str(service.config_file))
    service._applied_config_digest = service._config_digest()
    service.change_detector = ChangeDetector(service.config.notifications)
    service.discord = DiscordNotifier(service.config.discord)
    await service.discord.initialize(None, service.config.jellyfin, service.config.templates,
                                     service.config.notifications)
    yield settings
    await service.discord.cleanup()


def save(service, settings):
    service.config_file.write_text(json.dumps(settings), encoding="utf-8")


def a_better_copy():
    """A stored 1080p film and the 2160p copy that replaced it."""
    return (DatabaseItem(item_id="h1", name="Heat", item_type="Movie", video_height=1080),
            MediaItem(item_id="h1", name="Heat", item_type="Movie", video_height=2160))


async def test_a_saved_change_reaches_the_next_notification(service, running):
    queue = service.discord.notification_queue
    running["discord"]["webhooks"]["movies"].update(url=MOVIES, enabled=True)
    running["notifications"]["watch_changes"]["resolution"] = False
    save(service, running)

    assert await service.apply_saved_settings()

    assert service.discord.get_webhook_url("Movie") == MOVIES
    assert service.change_detector.detect_changes(*a_better_copy()) == []
    assert service.discord.notification_queue is queue


async def test_a_changed_public_address_reaches_the_next_notification_and_keeps_the_connection(service, running):
    connection = service.jellyfin
    running["jellyfin"]["public_url"] = "https://jellyfin.example.com"
    save(service, running)

    assert await service.apply_saved_settings()

    variables = service.discord._common_template_variables("new_item", None, None)
    assert variables["jellyfin_url"] == "https://jellyfin.example.com"
    assert service.discord.thumbnail_manager.base_url == "http://jellyfin:8096"
    assert service.jellyfin is connection


async def test_an_unchanged_file_is_not_applied_again(service, running):
    assert not await service.apply_saved_settings()


async def test_a_file_that_does_not_validate_leaves_the_running_settings(service, running):
    service.config_file.write_text("{ not json", encoding="utf-8")

    assert not await service.apply_saved_settings()
    assert service.discord.get_webhook_url("Movie") == GENERAL

    running["discord"]["webhooks"]["movies"].update(url=MOVIES, enabled=True)
    save(service, running)

    assert await service.apply_saved_settings()
    assert service.discord.get_webhook_url("Movie") == MOVIES


async def test_a_webhook_is_handled_with_the_settings_saved_before_it(service, running):
    running["notifications"]["watch_changes"]["resolution"] = False
    save(service, running)
    stored, current = a_better_copy()
    await service.db.save_item(stored)
    service.jellyfin.add(current)
    sent = []

    async def send_notification(item, action, changes=None, metadata=None):
        sent.append(action)
        return {"success": True, "webhook_name": "default"}

    service.discord.send_notification = send_notification

    result = await service.process_webhook(
        WebhookPayload(ItemId="h1", Name="Heat", ItemType="Movie", NotificationType="ItemAdded"))

    assert result["action"] == "metadata_updated", result
    assert sent == []


async def test_the_database_is_vacuumed_at_the_configured_interval(service, running):
    service.last_vacuum = time.time() - 2 * 3600

    service.config.database.vacuum_interval_hours = 1
    assert service._vacuum_due()
    service.config.database.vacuum_interval_hours = 24
    assert not service._vacuum_due()
