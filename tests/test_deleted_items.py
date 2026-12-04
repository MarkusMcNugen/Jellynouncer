"""Deleted items are kept, marked deleted and left out of the synced counts; a complete sync marks the stored items it
did not see and no others; kept items go after database.deleted_item_retention_days; a deletion is announced only
once the item has stayed gone for notifications.deletion_wait_minutes; and an item that comes back, under its own id
or under a new one, is not announced."""
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from jellynouncer.config_models import DatabaseConfig, NotificationsConfig
from jellynouncer.database_models import DatabaseItem
from jellynouncer.media_models import MediaItem
from jellynouncer.webhook_models import WebhookPayload

NOW = datetime.now(timezone.utc)
LATER = NOW + timedelta(days=30)


def payload(item_id, name, notification_type):
    return WebhookPayload(ItemId=item_id, Name=name, ItemType="Movie", NotificationType=notification_type)


async def store(db, item_id, name):
    await db.save_item(DatabaseItem(item_id=item_id, name=name, item_type="Movie", video_height=1080))


@pytest.fixture
def settings(service, tmp_path):
    """Gives the service notification settings with the given changes, and the database settings."""
    def apply(**notifications):
        service.config = SimpleNamespace(notifications=NotificationsConfig(**notifications),
                                         database=DatabaseConfig(path=str(tmp_path / "items.db")))
    apply()
    return apply


async def test_a_deleted_item_is_kept_but_not_counted(database):
    await store(database, "k1", "Klute")
    await store(database, "k2", "Kes")

    await database.mark_deleted("k1", NOW)

    stats = await database.get_stats()
    assert (stats["total_items"], stats["item_counts"]) == (1, {"Movie": 1})
    assert (await database.get_item("k1")).name == "Klute"


async def test_a_complete_sync_marks_what_it_did_not_see_and_restores_what_it_saw(database):
    for item_id, name in (("s1", "Sicario"), ("s2", "Solaris"), ("s3", "Stalker")):
        await store(database, item_id, name)
    await database.mark_deleted("s1", NOW - timedelta(days=1))

    marked = await database.reconcile_sync({"s1", "s2"}, datetime.now(timezone.utc) + timedelta(seconds=1))

    assert marked == 1
    assert (await database.get_stats())["total_items"] == 2


async def test_an_item_stored_after_the_sync_started_is_not_marked(database):
    started = datetime.now(timezone.utc) - timedelta(minutes=1)
    await store(database, "w1", "Wanted")

    assert await database.reconcile_sync(set(), started) == 0


async def test_the_cleanup_removes_only_items_deleted_before_the_retention_period(database):
    await store(database, "p1", "Paprika")
    await store(database, "p2", "Persona")
    await database.mark_deleted("p1", NOW - timedelta(days=8))
    await database.mark_deleted("p2", NOW - timedelta(days=1))

    assert await database.purge_deleted(NOW - timedelta(days=7)) == 1
    assert (await database.get_item("p1"), (await database.get_item("p2")).name) == (None, "Persona")


async def test_a_lasting_deletion_is_announced_after_the_wait_and_not_before(service, settings):
    await store(service.db, "l1", "Lucy")

    await service.record_lasting_deletion(payload("l1", "Lucy", "ItemDeleted"))
    before = await service.announce_lasting_deletions()
    await service.db.schedule_deletion_announcement(
        "l1", payload("l1", "Lucy", "ItemDeleted").model_dump_json(), NOW - timedelta(minutes=61))
    after = await service.announce_lasting_deletions()

    assert (before, after) == (0, 1)
    assert [sent[0] for sent in service.discord.sent] == ["deleted_item"]


async def test_with_no_wait_a_deletion_is_announced_at_once(service, settings):
    settings(deletion_wait_minutes=0)
    await store(service.db, "o1", "Oldboy")

    await service.record_lasting_deletion(payload("o1", "Oldboy", "ItemDeleted"))

    assert [sent[0] for sent in service.discord.sent] == ["deleted_item"]


async def test_an_item_that_comes_back_within_the_wait_is_not_announced(service, settings):
    await store(service.db, "m1", "Memento")
    service.jellyfin.add(MediaItem(item_id="m1", name="Memento", item_type="Movie", video_height=1080))
    await service.record_lasting_deletion(payload("m1", "Memento", "ItemDeleted"))

    await service.process_webhook(payload("m1", "Memento", "ItemAdded"))

    assert await service.db.due_deletion_announcements(LATER) == []
    assert service.discord.sent == []
    assert (await service.db.get_stats())["total_items"] == 1


async def test_a_deleted_item_back_under_a_new_id_is_not_announced(service, settings):
    await store(service.db, "n1", "Nope")
    await service.record_lasting_deletion(payload("n1", "Nope", "ItemDeleted"))
    service.jellyfin.add(MediaItem(item_id="n2", name="Nope", item_type="Movie", video_height=1080))

    result = await service.process_webhook(payload("n2", "Nope", "ItemAdded"))

    assert result["action"] == "rename_filtered", result
    assert service.discord.sent == []
    assert (await service.db.get_item("n1"), (await service.db.get_item("n2")).name) == (None, "Nope")
    assert await service.db.due_deletion_announcements(LATER) == []


async def test_a_new_item_unlike_any_deleted_one_is_announced(service, settings):
    await store(service.db, "q1", "Quills")
    await service.record_lasting_deletion(payload("q1", "Quills", "ItemDeleted"))
    service.jellyfin.add(MediaItem(item_id="q2", name="Quiz Show", item_type="Movie", video_height=1080))

    result = await service.process_webhook(payload("q2", "Quiz Show", "ItemAdded"))

    assert result["action"] == "new_item", result


def deleted_ids(db) -> list:
    with closing(sqlite3.connect(db.db_path)) as conn:
        return sorted(row[0] for row in conn.execute("SELECT item_id FROM media_items WHERE deleted_at IS NOT NULL"))


@pytest.mark.parametrize("failing, marked", [(False, ["x2"]), (True, [])])
async def test_only_a_sync_without_an_error_marks_what_it_did_not_see(service, failing, marked):
    await store(service.db, "x1", "Xanadu")
    await store(service.db, "x2", "Xtro")

    async def stream(changed_since=None):
        yield [{"Id": "x1", "Name": "Xanadu"}, {"Id": "x3", "Name": "Xala"}], 2

    async def connected():
        return True

    async def convert(item_data):
        if failing and item_data["Id"] == "x3":
            raise ValueError("cannot convert")
        return DatabaseItem(item_id=item_data["Id"], name=item_data["Name"], item_type="Movie", video_height=1080)

    service.jellyfin.get_items_stream = stream
    service.jellyfin.is_connected = connected
    service.jellyfin.gone = {"x2"}
    service._convert_item_safe = convert

    await service.sync_jellyfin_library(background=True)

    assert deleted_ids(service.db) == marked
