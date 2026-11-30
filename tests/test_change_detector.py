"""A replacement is announced as an upgrade only when nothing that matters got worse: a lower resolution, fewer audio
channels or SDR in place of HDR keeps it quiet, and an announced change list carries no change for the worse.
Subtitle changes are not watched unless the configuration turns them on."""
from jellynouncer.change_detector import ChangeDetector
from jellynouncer.config_models import ConfigurationValidator, NotificationsConfig
from jellynouncer.database_models import DatabaseItem


def item(**specs):
    return DatabaseItem(item_id="m1", name="Heat", item_type="Movie", **specs)


def detector(**watch):
    return ChangeDetector(NotificationsConfig(watch_changes={"resolution": True, "video_codec": True,
                                                             "audio_channels": True, "hdr_status": True, **watch}))


def test_a_higher_resolution_is_announced_as_an_upgrade():
    changes = detector().detect_changes(item(video_height=1080), item(video_height=2160))

    assert [(change["type"], change["direction"]) for change in changes] == [("resolution", "upgrade")]


def test_a_lower_resolution_is_not_announced():
    assert detector().detect_changes(item(video_height=2160), item(video_height=1080)) == []


def test_a_worse_picture_is_not_announced_even_with_more_audio_channels():
    old = item(video_height=2160, audio_channels=2)
    new = item(video_height=1080, audio_channels=6)

    assert detector().detect_changes(old, new) == []


def test_hdr_replaced_by_sdr_is_not_announced():
    assert detector().detect_changes(item(video_range="HDR10"), item(video_range="SDR")) == []


def test_a_codec_change_alone_is_announced_as_a_change():
    changes = detector().detect_changes(item(video_codec="h264"), item(video_codec="hevc"))

    assert [(change["type"], change["direction"]) for change in changes] == [("video_codec", "change")]


def test_an_announced_upgrade_leaves_out_subtitles_that_were_removed():
    old = item(video_height=1080, subtitle_count=2, subtitle_languages=["eng", "fre"])
    new = item(video_height=2160, subtitle_count=1, subtitle_languages=["eng"])

    changes = detector(subtitles=True).detect_changes(old, new)

    assert [change["type"] for change in changes] == ["resolution"]


def test_subtitle_changes_are_not_watched_by_default():
    old, new = item(subtitle_count=0), item(subtitle_count=2, subtitle_languages=["eng", "fre"])
    config = {"notifications": {}}
    ConfigurationValidator()._ensure_watch_changes_defaults(config)

    assert config["notifications"]["watch_changes"]["subtitles"] is False
    assert ChangeDetector(NotificationsConfig()).detect_changes(old, new) == []
    assert ChangeDetector(NotificationsConfig(**config["notifications"])).detect_changes(old, new) == []
