"""WebhookService.process_webhook end to end, with real databases and stand-in Jellyfin and Discord clients."""
import sqlite3

from jellynouncer.database_models import DatabaseItem
from jellynouncer.media_models import MediaItem
from jellynouncer.webhook_models import WebhookPayload


def payload(item_id, name, notification_type, item_type="Movie"):
    return WebhookPayload(ItemId=item_id, Name=name, ItemType=item_type, NotificationType=notification_type)


async def store(service, item_id, name, height):
    await service.db.save_item(DatabaseItem(item_id=item_id, name=name, item_type="Movie", video_height=height))


async def test_item_added_for_a_stored_item_with_new_resolution_is_an_upgrade(service):
    await store(service, "a1", "Arrival", 1080)
    service.jellyfin.add(MediaItem(item_id="a1", name="Arrival", item_type="Movie", video_height=2160))

    result = await service.process_webhook(payload("a1", "Arrival", "ItemAdded"))

    assert result["action"] == "upgraded_item", result
    assert [sent[0] for sent in service.discord.sent] == ["upgraded_item"]


async def test_a_playback_webhook_is_ignored_without_a_jellyfin_request(service):
    await store(service, "b1", "Blade Runner", 1080)
    service.jellyfin.add(MediaItem(item_id="b1", name="Blade Runner", item_type="Movie", video_height=2160))

    result = await service.process_webhook(payload("b1", "Blade Runner", "PlaybackProgress"))

    assert result["status"] == "ignored", result
    assert service.jellyfin.requested == []
    assert service.discord.sent == []
    assert (await service.db.get_item("b1")).video_height == 1080


async def test_a_webhook_without_a_notification_type_is_handled_as_an_addition(service):
    await store(service, "c1", "Contact", 1080)
    service.jellyfin.add(MediaItem(item_id="c1", name="Contact", item_type="Movie", video_height=2160))

    result = await service.process_webhook(payload("c1", "Contact", None))

    assert result["action"] == "upgraded_item", result
    assert [sent[0] for sent in service.discord.sent] == ["upgraded_item"]


async def test_item_deleted_is_queued_for_upgrade_detection(service):
    result = await service.process_webhook(payload("c1", "Contact", "ItemDeleted"))

    assert result["action"] == "deletion_queued", result
    assert [info["item_id"] for info in service.pending_deletions.values()] == ["c1"]
    assert service.discord.sent == []


async def test_item_deleted_without_filtering_sends_the_deletion(service):
    service.config.notifications.filter_deletes = False

    result = await service.process_webhook(payload("d1", "Dune", "ItemDeleted"))

    assert result["action"] == "item_deleted", result
    assert [sent[0] for sent in service.discord.sent] == ["deleted_item"]


async def test_delete_then_add_with_different_content_is_processed(service):
    await store(service, "e1", "Enemy", 1080)
    deleted = await service.process_webhook(payload("e1", "Enemy", "ItemDeleted"))
    service.jellyfin.add(MediaItem(item_id="e2", name="Enemy", item_type="Movie", video_height=2160))

    result = await service.process_webhook(payload("e2", "Enemy", "ItemAdded"))

    assert deleted["action"] == "deletion_queued", deleted
    assert result["status"] == "success", result
    assert service.pending_deletions == {}


async def test_deletions_of_same_named_episodes_in_two_series_are_both_kept(service):
    for item_id, series in (("p1", "Severance"), ("p2", "Silo")):
        await service.process_webhook(WebhookPayload(ItemId=item_id, Name="Pilot", ItemType="Episode",
                                                     SeriesName=series, SeasonNumber=1, EpisodeNumber=1,
                                                     NotificationType="ItemDeleted"))

    assert sorted(info["item_id"] for info in service.pending_deletions.values()) == ["p1", "p2"]


async def test_a_replaced_file_with_a_better_picture_is_announced_as_an_upgrade(service):
    await store(service, "r1", "Ronin", 1080)
    await service.process_webhook(payload("r1", "Ronin", "ItemDeleted"))
    service.jellyfin.add(MediaItem(item_id="r2", name="Ronin", item_type="Movie", video_height=2160))

    result = await service.process_webhook(payload("r2", "Ronin", "ItemAdded"))

    assert result["action"] == "upgraded_item", result
    assert [sent[0] for sent in service.discord.sent] == ["upgraded_item"]
    assert (await service.db.get_item("r1"), (await service.db.get_item("r2")).video_height) == (None, 2160)


def stats_row(service):
    with service.web_db._connect() as conn:
        conn.row_factory = sqlite3.Row
        [row] = conn.execute("SELECT * FROM notification_stats").fetchall()
    return row


async def test_an_announced_item_is_counted_once_in_the_statistics(service):
    service.discord.webhook_name = "movies"
    service.jellyfin.add(MediaItem(item_id="f1", name="Fargo", item_type="Movie", video_height=2160))

    result = await service.process_webhook(payload("f1", "Fargo", "ItemAdded"))

    row = stats_row(service)
    assert result["action"] == "new_item", result
    assert (row["webhooks_received"], row["webhooks_processed"], row["notifications_sent"], row["new_items"]) == (
        1, 1, 1, 1)
    assert (row["movies"], row["sent_to_movies"], row["sent_to_default"]) == (1, 1, 0)


async def test_an_added_item_without_changes_is_counted_as_a_metadata_update(service):
    await store(service, "g1", "Gattaca", 2160)
    service.jellyfin.add(MediaItem(item_id="g1", name="Gattaca", item_type="Movie", video_height=2160))

    result = await service.process_webhook(payload("g1", "Gattaca", "ItemAdded"))

    row = stats_row(service)
    assert result["action"] == "metadata_updated", result
    assert (row["webhooks_received"], row["webhooks_processed"], row["metadata_only_updates"]) == (1, 1, 1)


async def test_a_statistics_write_that_fails_does_not_fail_the_webhook(service):
    with service.web_db._connect() as conn:
        conn.execute("DROP TABLE notification_stats")
    service.jellyfin.add(MediaItem(item_id="i1", name="Inception", item_type="Movie", video_height=2160))

    result = await service.process_webhook(payload("i1", "Inception", "ItemAdded"))

    assert result["action"] == "new_item", result
    assert [sent[0] for sent in service.discord.sent] == ["new_item"]


async def test_an_added_item_jellyfin_cannot_return_is_counted_as_failed(service):
    result = await service.process_webhook(payload("h1", "Hereditary", "ItemAdded"))

    row = stats_row(service)
    assert result["action"] == "fetch_failed", result
    assert (row["webhooks_received"], row["webhooks_processed"], row["webhooks_failed"]) == (1, 0, 1)
