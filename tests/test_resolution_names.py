"""Posts name a video's resolution as Jellyfin does, from its width and height, with the classes above 1080p named 4K
and 8K or, with notifications.resolution_names "height", 2160p and 4320p; an upgrade compares those classes, so a
new copy that only crops the picture differently is no resolution change."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from jellynouncer.change_detector import ChangeDetector
from jellynouncer.config_models import DiscordConfig, NotificationsConfig, WebhookConfig
from jellynouncer.discord_services import DiscordNotifier
from jellynouncer.media_models import MediaItem, resolution_name
from jellynouncer.template_files import create_template_environment
from jellynouncer.template_samples import common_variables, sample_item

# Width, height, interlaced, and the name Jellyfin's MediaStream.GetResolutionText gives that video
JELLYFIN_NAMES = [
    (1920, 800, False, "1080p"),
    (1920, 1080, False, "1080p"),
    (1916, 1076, False, "1080p"),
    (1440, 1080, False, "1080p"),
    (1280, 960, False, "720p"),
    (1280, 718, False, "720p"),
    (3840, 1600, False, "4K"),
    (3840, 2160, False, "4K"),
    (7680, 4320, False, "8K"),
    (1024, 576, False, "576p"),
    (720, 576, False, "576p"),
    (720, 480, True, "480i"),
    (1920, 1080, True, "1080i"),
    (720, 400, False, "404p"),
    (624, 352, False, "360p"),
]


@pytest.mark.parametrize("width, height, interlaced, name", JELLYFIN_NAMES)
def test_a_resolution_is_named_as_jellyfin_names_it(width, height, interlaced, name):
    assert resolution_name(width, height, interlaced) == name


def test_the_classes_above_1080p_are_named_by_height_when_the_setting_asks():
    assert [resolution_name(width, height, names="height") for width, height in
            ((3840, 1600), (7680, 4320), (1920, 800))] == ["2160p", "4320p", "1080p"]


def test_without_a_width_the_height_names_it_and_without_a_height_nothing_does():
    assert resolution_name(None, 1080) == "1080p"
    assert resolution_name(16000, 9000) == "9000p"
    assert resolution_name(1920, None) is None


def test_the_setting_takes_only_its_two_names():
    assert NotificationsConfig().resolution_names == "jellyfin"
    with pytest.raises(ValidationError):
        NotificationsConfig(resolution_names="pixels")


def film(item_id, width, height, video_range="SDR"):
    return MediaItem(item_id=item_id, name="Dune", item_type="Movie", video_width=width, video_height=height,
                     video_codec="hevc", video_range=video_range)


def changes(old, new, **settings):
    return ChangeDetector(NotificationsConfig(**settings)).detect_changes(old, new)


def test_a_new_copy_that_only_crops_the_picture_differently_is_no_change():
    assert changes(film("old", 1920, 800), film("new", 1920, 804)) == []


def test_a_cropped_hdr_copy_of_a_letterboxed_sdr_one_is_announced_as_its_hdr_upgrade():
    found = changes(film("old", 1920, 1080), film("new", 1920, 800, "HDR10"))

    assert [(change["type"], change["direction"]) for change in found] == [("hdr_status", "upgrade")]


def test_a_resolution_upgrade_names_both_classes_by_the_setting():
    found = changes(film("old", 1920, 800), film("new", 3840, 1600))
    by_height = changes(film("old", 1920, 800), film("new", 3840, 1600), resolution_names="height")

    assert [(change["old_value"], change["new_value"], change["direction"]) for change in found] == [
        ("1080p", "4K", "upgrade")]
    assert by_height[0]["description"] == "Resolution changed from 1080p to 2160p"


def test_a_lower_resolution_class_keeps_a_replacement_from_being_announced():
    assert changes(film("old", 3840, 2160), film("new", 1920, 1080, "HDR10")) == []


def test_the_notifier_names_the_resolution_by_its_setting():
    notifier = DiscordNotifier(DiscordConfig(webhooks={
        "default": WebhookConfig(name="General", url="https://discord.com/api/webhooks/1/a", enabled=True)}))
    widescreen = film("new", 3840, 1600)

    names = []
    for setting in ("jellyfin", "height"):
        notifier.notifications_config = NotificationsConfig(resolution_names=setting)
        names.append(notifier._item_template_dict(widescreen, None)["resolution"])

    assert names == ["4K", "2160p"]


def test_a_post_shows_a_widescreen_film_as_jellyfin_names_it():
    templates = Path(__file__).resolve().parent.parent / "templates"
    item = sample_item("Movie", video_width=1920, video_height=800)
    rendered = create_template_environment(templates).get_template("new_item.j2").render(
        **common_variables("new_item", item))

    quality = next(field["value"] for field in json.loads(rendered)["embeds"][0]["fields"]
                   if field["name"] == "📐 Quality")
    assert quality == "1080p HDR10"
