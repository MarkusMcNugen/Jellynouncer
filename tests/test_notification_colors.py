"""A notification's embed color is notifications.colors for its kind, a color the configuration leaves out taking its
default; an upgrade takes the color of its first change that has one; and a configuration without colors has the
documented ones."""
import pytest

from jellynouncer.config_models import DEFAULT_COLORS, NotificationsConfig
from jellynouncer.discord_services import DiscordNotifier


def notifier_with(colors) -> DiscordNotifier:
    notifier = object.__new__(DiscordNotifier)
    notifier.notifications_config = NotificationsConfig(colors=colors)
    return notifier


@pytest.mark.parametrize("action, changes, expected", [
    ("new_item", None, 111),
    ("upgraded_item", [{"type": "file_size"}, {"type": "hdr_status"}], DEFAULT_COLORS["hdr_upgrade"]),
    ("upgraded_item", [{"type": "subtitles"}], DEFAULT_COLORS["resolution_upgrade"]),
    ("upgraded_item", [{"type": "audio_channels"}], DEFAULT_COLORS["audio_upgrade"]),
    ("upgraded_item", None, DEFAULT_COLORS["resolution_upgrade"]),
    ("deleted_item", None, DEFAULT_COLORS["deleted_item"]),
])
def test_colors_follow_the_configuration_and_fall_back_to_the_defaults(action, changes, expected):
    assert notifier_with({"new_item": 111})._get_notification_color(action, changes) == expected


def test_a_configuration_without_colors_has_the_documented_ones():
    assert NotificationsConfig().colors == DEFAULT_COLORS


def test_a_configuration_naming_some_colors_has_the_defaults_for_the_rest():
    assert NotificationsConfig(colors={"new_item": 111}).colors == {**DEFAULT_COLORS, "new_item": 111}
