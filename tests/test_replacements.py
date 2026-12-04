"""A replaced file is announced once, whichever of its two events Jellyfin sends first: as an upgrade when the new
copy is better, not at all when it is the same file. An addition no deletion follows is announced as new once the
window passes. A deletion announcement describes the stored item, a deletion still waiting at shutdown is kept for
after the restart, and the filtered count grows only when a deletion is dropped."""
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from jellynouncer.config_models import DatabaseConfig, NotificationsConfig
from jellynouncer.database_models import DatabaseItem
from jellynouncer.media_models import MediaItem
from jellynouncer.template_files import create_template_environment
from jellynouncer.webhook_models import WebhookPayload

SLOT = dict(series_name="The Universe", season_number=2, episode_number=17)
LATER = datetime.now(timezone.utc) + timedelta(days=1)


def episode_payload(item_id, notification_type):
    return WebhookPayload(ItemId=item_id, Name="Gravity", ItemType="Episode", SeriesName="The Universe",
                          SeasonNumber=2, EpisodeNumber=17, NotificationType=notification_type)


def episode(item_id, height, path=None):
    return MediaItem(item_id=item_id, name="Gravity", item_type="Episode", video_height=height, file_path=path,
                     **SLOT)


async def store_episode(db, item_id, height, path=None):
    await db.save_item(DatabaseItem(item_id=item_id, name="Gravity", item_type="Episode", video_height=height,
                                    file_path=path, **SLOT))


@pytest.fixture
def settings(service, tmp_path):
    """Gives the service notification settings with the given changes, and the database settings."""
    def apply(**notifications):
        service.config = SimpleNamespace(notifications=NotificationsConfig(**notifications),
                                         database=DatabaseConfig(path=str(tmp_path / "items.db")))
    apply()
    return apply


async def deletes_filtered(service):
    return (await service.web_db.get_notification_stats(24))["totals"]["total_deletes_filtered"]


async def test_a_better_copy_added_before_the_old_one_is_deleted_is_one_upgrade(service, settings):
    await store_episode(service.db, "old", 720)
    service.jellyfin.add(episode("new", 1080))

    held = await service.process_webhook(episode_payload("new", "ItemAdded"))
    paired = await service.process_webhook(episode_payload("old", "ItemDeleted"))

    assert (held["action"], paired["action"]) == ("addition_held", "upgraded_item")
    assert [sent[0] for sent in service.discord.sent] == ["upgraded_item"]
    assert await service.db.get_item("old") is None
    assert (service.pending_additions, service.pending_deletions) == ({}, {})
    assert await deletes_filtered(service) == 1


async def test_the_same_file_added_before_the_old_one_is_deleted_is_not_announced(service, settings):
    await store_episode(service.db, "old", 1080)
    service.jellyfin.add(episode("new", 1080))

    await service.process_webhook(episode_payload("new", "ItemAdded"))
    paired = await service.process_webhook(episode_payload("old", "ItemDeleted"))

    assert paired["action"] == "rename_filtered", paired
    assert service.discord.sent == []


async def test_a_better_copy_added_after_the_old_one_is_deleted_is_one_upgrade(service, settings):
    await store_episode(service.db, "old", 720)
    service.jellyfin.add(episode("new", 1080))

    await service.process_webhook(episode_payload("old", "ItemDeleted"))
    paired = await service.process_webhook(episode_payload("new", "ItemAdded"))

    assert paired["action"] == "upgraded_item", paired
    assert [sent[0] for sent in service.discord.sent] == ["upgraded_item"]
    assert await deletes_filtered(service) == 1


SEASON = "/tv/The Universe/Season 02/"


async def test_a_better_copy_the_sync_stored_before_the_deletion_came_is_one_upgrade(service, settings):
    await store_episode(service.db, "old", 720, SEASON + "Gravity 720p.mkv")
    await store_episode(service.db, "new", 1080, SEASON + "Gravity 1080p.mkv")
    service.jellyfin.add(episode("new", 1080, SEASON + "Gravity 1080p.mkv"))

    await service.process_webhook(episode_payload("old", "ItemDeleted"))
    await service._settle_expired_holds(time.time() + service.deletion_timeout + 1)
    await service.process_webhook(episode_payload("new", "ItemAdded"))

    assert [sent[0] for sent in service.discord.sent] == ["upgraded_item"]
    assert await service.db.get_item("old") is None
    assert await service.db.due_deletion_announcements(LATER) == []


async def test_a_better_copy_added_after_the_window_pairs_with_the_deletion_still_waiting(service, settings):
    await store_episode(service.db, "old", 720, SEASON + "Gravity 720p.mkv")
    service.jellyfin.add(episode("new", 1080, SEASON + "Gravity 1080p.mkv"))

    await service.process_webhook(episode_payload("old", "ItemDeleted"))
    await service._settle_expired_holds(time.time() + service.deletion_timeout + 1)
    paired = await service.process_webhook(episode_payload("new", "ItemAdded"))

    assert paired["action"] == "upgraded_item", paired
    assert [sent[0] for sent in service.discord.sent] == ["upgraded_item"]
    assert await service.db.due_deletion_announcements(LATER) == []


async def test_a_copy_in_another_folder_does_not_make_a_deletion_a_replacement(service, settings):
    await store_episode(service.db, "gone", 720, SEASON + "Gravity.mkv")
    await store_episode(service.db, "other", 1080, "/tv-4k/The Universe/Season 02/Gravity.mkv")

    await service.process_webhook(episode_payload("gone", "ItemDeleted"))
    await service._settle_expired_holds(time.time() + service.deletion_timeout + 1)

    assert service.discord.sent == []
    assert [row[0] for row in await service.db.due_deletion_announcements(LATER)] == ["gone"]


async def test_a_copy_the_sync_stored_after_the_window_pairs_when_its_late_addition_comes(service, settings):
    await store_episode(service.db, "old", 720, SEASON + "Gravity 720p.mkv")
    service.jellyfin.add(episode("new", 1080, SEASON + "Gravity 1080p.mkv"))

    await service.process_webhook(episode_payload("old", "ItemDeleted"))
    await service._settle_expired_holds(time.time() + service.deletion_timeout + 1)
    await store_episode(service.db, "new", 1080, SEASON + "Gravity 1080p.mkv")
    paired = await service.process_webhook(episode_payload("new", "ItemAdded"))

    assert paired["action"] == "upgraded_item", paired
    assert [sent[0] for sent in service.discord.sent] == ["upgraded_item"]
    assert await service.db.due_deletion_announcements(LATER) == []


async def test_a_waiting_deletion_whose_copy_the_sync_stored_is_announced_as_its_upgrade(service, settings):
    await store_episode(service.db, "old", 720, SEASON + "Gravity 720p.mkv")
    service.jellyfin.add(episode("new", 1080, SEASON + "Gravity 1080p.mkv"))

    await service.process_webhook(episode_payload("old", "ItemDeleted"))
    await service._settle_expired_holds(time.time() + service.deletion_timeout + 1)
    await store_episode(service.db, "new", 1080, SEASON + "Gravity 1080p.mkv")
    settings(deletion_wait_minutes=0)
    announced = await service.announce_lasting_deletions()

    assert announced == 0
    assert [sent[0] for sent in service.discord.sent] == ["upgraded_item"]
    assert await service.db.due_deletion_announcements(LATER) == []


async def test_an_addition_no_deletion_follows_is_announced_as_new_after_the_window(service, settings):
    await store_episode(service.db, "regular", 1080)
    service.jellyfin.add(episode("second", 2160))

    held = await service.process_webhook(episode_payload("second", "ItemAdded"))
    await service._settle_expired_holds(time.time() + service.deletion_timeout + 1)

    assert held["action"] == "addition_held", held
    assert [sent[0] for sent in service.discord.sent] == ["new_item"]
    assert (await service.db.get_item("regular")).name == "Gravity"


async def test_two_films_with_one_title_and_different_years_are_not_paired(service, settings):
    await service.db.save_item(DatabaseItem(item_id="dune84", name="Dune", item_type="Movie", year=1984,
                                            video_height=480))
    service.jellyfin.add(MediaItem(item_id="dune21", name="Dune", item_type="Movie", year=2021, video_height=2160))

    result = await service.process_webhook(WebhookPayload(ItemId="dune21", Name="Dune", ItemType="Movie",
                                                          Year=2021, NotificationType="ItemAdded"))

    assert result["action"] == "new_item", result


async def test_a_deletion_announcement_describes_the_stored_episode(service, settings):
    settings(deletion_wait_minutes=0)
    await store_episode(service.db, "gone", 1080)

    await service.record_lasting_deletion(WebhookPayload(ItemId="gone", Name="Gravity", ItemType="Episode",
                                                         NotificationType="ItemDeleted"))

    announced = service.discord.items[-1]
    assert (announced.series_name, announced.season_number, announced.episode_number) == ("The Universe", 2, 17)


async def test_a_deletion_that_is_announced_is_not_counted_as_filtered(service, settings):
    settings(deletion_wait_minutes=0)
    await store_episode(service.db, "gone", 1080)

    await service.process_webhook(episode_payload("gone", "ItemDeleted"))
    await service._settle_expired_holds(time.time() + service.deletion_timeout + 1)

    assert [sent[0] for sent in service.discord.sent] == ["deleted_item"]
    assert await deletes_filtered(service) == 0


async def test_a_deletion_still_waiting_at_shutdown_is_kept_for_after_the_restart(service, settings):
    await store_episode(service.db, "gone", 1080)
    await service.process_webhook(episode_payload("gone", "ItemDeleted"))

    await service._settle_held_events()

    assert [row[0] for row in await service.db.due_deletion_announcements(LATER)] == ["gone"]
    assert service.discord.sent == []


@pytest.mark.parametrize("fields, title", [
    (SLOT, "🗑️📺 The Universe S02E17"),
    ({}, "🗑️📺 Unknown series"),
])
def test_the_deletion_post_names_the_series_and_episode_and_never_says_none(fields, title):
    environment = create_template_environment(Path(__file__).resolve().parent.parent / "templates")
    rendered = environment.get_template("deleted_item.j2").render(
        item=MediaItem(item_id="gone", name="Gravity", item_type="Episode", **fields), color=0,
        timestamp="2026-12-01T07:42:53Z", timestamp_unix=1796111000, server_icon_url="")

    post = json.loads(rendered)["embeds"][0]
    assert post["title"] == title and post["description"].startswith("**Gravity**"), post
    assert "None" not in post["title"] + post["description"], post


def test_a_template_default_replaces_a_value_that_is_missing(tmp_path):
    environment = create_template_environment(tmp_path)
    template = environment.from_string(
        "{{ name | default('Unknown Series') }}|{{ empty | default('none', true) }}|{{ given | d('x') }}")

    assert template.render(name=None, empty="", given="The Universe") == "Unknown Series|none|The Universe"
