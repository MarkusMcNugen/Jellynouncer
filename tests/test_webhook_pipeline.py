"""WebhookService.process_webhook end to end, with real databases and stand-in Jellyfin and Discord clients."""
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


async def test_other_notification_for_a_stored_item_with_new_resolution_is_an_upgrade(service):
    await store(service, "b1", "Blade Runner", 1080)
    service.jellyfin.add(MediaItem(item_id="b1", name="Blade Runner", item_type="Movie", video_height=2160))

    result = await service.process_webhook(payload("b1", "Blade Runner", "ItemUpdated"))

    assert result["action"] == "upgraded_item", result
    assert [sent[0] for sent in service.discord.sent] == ["upgraded_item"]


async def test_item_deleted_is_queued_for_upgrade_detection(service):
    result = await service.process_webhook(payload("c1", "Contact", "ItemDeleted"))

    assert result["action"] == "deletion_queued", result
    assert "Contact_Movie" in service.pending_deletions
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
    assert "Enemy_Movie" not in service.pending_deletions
