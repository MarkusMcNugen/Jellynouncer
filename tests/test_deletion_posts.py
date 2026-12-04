"""A deletion post is red unless notifications.colors.deleted_item says otherwise, also when no template renders; it
shows the removed file as notifications.deletion_file says, by its name by default, by its full path, or not at all;
and it titles an episode by its series and number, with the episode's own name below."""
from pathlib import Path

import pytest

from jellynouncer.config_models import DEFAULT_COLORS, DiscordConfig, NotificationsConfig, WebhookConfig
from jellynouncer.discord_services import DiscordNotifier, ThumbnailManager
from jellynouncer.media_models import MediaItem, deleted_file
from jellynouncer.template_files import create_template_environment

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
POSIX_PATH = "/media/Movies/Heat (1995)/Heat (1995) [Bluray-1080p].mkv"
WINDOWS_PATH = r"D:\Movies\Heat (1995)\Heat (1995) [Bluray-1080p].mkv"


@pytest.mark.parametrize("path, shows, expected", [
    (POSIX_PATH, "name", "Heat (1995) [Bluray-1080p].mkv"),
    (WINDOWS_PATH, "name", "Heat (1995) [Bluray-1080p].mkv"),
    (POSIX_PATH, "path", POSIX_PATH),
    (POSIX_PATH, "none", None),
    (None, "name", None),
    ("", "path", None),
])
def test_the_removed_file_is_shown_as_the_setting_says(path, shows, expected):
    assert deleted_file(path, shows) == expected


def notifier(templates=TEMPLATES, **notifications) -> DiscordNotifier:
    made = DiscordNotifier(DiscordConfig(webhooks={"default": WebhookConfig(
        name="General", url="https://discord.com/api/webhooks/1/default", enabled=True)}))
    made.thumbnail_manager = ThumbnailManager("http://jellyfin.local")
    made.template_dir = str(templates)
    made.jinja_env = create_template_environment(templates)
    made.templates_config = None
    made.notifications_config = NotificationsConfig(**notifications)
    return made


def heat() -> MediaItem:
    return MediaItem(item_id="heat", name="Heat", item_type="Movie", year=1995, file_path=POSIX_PATH)


async def deletion_post(made: DiscordNotifier, item: MediaItem) -> dict:
    return (await made.render_embed(item, "deleted_item", None))["embeds"][0]


async def test_a_deletion_is_red_unless_its_color_is_configured(tmp_path):
    no_templates = tmp_path / "none"
    no_templates.mkdir()

    assert DEFAULT_COLORS["deleted_item"] == 16711680
    assert (await deletion_post(notifier(), heat()))["color"] == 16711680
    assert (await deletion_post(notifier(colors={"deleted_item": 255}), heat()))["color"] == 255
    assert (await deletion_post(notifier(no_templates), heat()))["color"] == 16711680


@pytest.mark.parametrize("settings, shown", [({}, "Heat (1995) [Bluray-1080p].mkv"),
                                             ({"deletion_file": "path"}, POSIX_PATH),
                                             ({"deletion_file": "none"}, None)])
async def test_a_deletion_shows_the_file_as_configured(settings, shown):
    fields = (await deletion_post(notifier(**settings), heat()))["fields"]
    values = [field["value"] for field in fields]

    assert [field["value"] for field in fields if field["name"] == "📂 File"] == ([shown] if shown else [])
    assert (POSIX_PATH in values) == (settings.get("deletion_file") == "path")


async def test_a_deleted_episode_is_titled_by_its_series_and_number_with_its_name_below():
    numbered = MediaItem(item_id="pilot", name="Good News About Hell", item_type="Episode", series_name="Severance",
                         season_number=1, episode_number=1)
    unnumbered = MediaItem(item_id="extra", name="Behind the Scenes", item_type="Episode", series_name="Severance")

    post = await deletion_post(notifier(), numbered)

    assert post["title"] == "🗑️📺 Severance S01E01"
    assert post["description"].startswith("**Good News About Hell**")
    assert (await deletion_post(notifier(), unnumbered))["title"] == "🗑️📺 Severance"
