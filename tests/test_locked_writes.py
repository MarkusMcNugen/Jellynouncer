"""A write that webhooks and deletions rely on outlasts a write lock another connection holds past its busy timeout:
it is tried again, with a warning each time, until the lock is let go or LOCKED_WRITE_LIMIT_SECONDS pass, and a
deletion whose recording still fails stays pending and is recorded in a later round."""
import asyncio
import logging
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from jellynouncer import database_manager
from jellynouncer.database_models import DatabaseItem
from jellynouncer.media_models import MediaItem
from jellynouncer.webhook_models import WebhookPayload

NOW = datetime.now(timezone.utc)
LATER = NOW + timedelta(days=30)


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    """Each connection waits 50 ms for another's write lock, and a write that must not fail keeps trying for 3 s."""
    pragmas = tuple("PRAGMA busy_timeout=50" if pragma.startswith("PRAGMA busy_timeout") else pragma
                    for pragma in database_manager.CONNECTION_PRAGMAS)
    monkeypatch.setattr(database_manager, "CONNECTION_PRAGMAS", pragmas)
    monkeypatch.setattr(database_manager, "LOCKED_WRITE_LIMIT_SECONDS", 3, raising=False)


class WriteLock:
    """The database's write lock, taken by a connection of its own, as a long write elsewhere holds it."""

    def __init__(self, path):
        self.connection = sqlite3.connect(path, isolation_level=None)

    def take(self):
        self.connection.execute("BEGIN IMMEDIATE")

    def release(self):
        self.connection.execute("COMMIT")


@pytest.fixture
def write_lock(database):
    """A WriteLock on the test database, let go when the test ends however it ends."""
    lock = WriteLock(database.db_path)
    yield lock
    lock.connection.close()


async def release_after(lock, seconds):
    await asyncio.sleep(seconds)
    lock.release()


def payload(item_id, name, notification_type):
    return WebhookPayload(ItemId=item_id, Name=name, ItemType="Movie", NotificationType=notification_type)


async def store(db, item_id, name):
    await db.save_item(DatabaseItem(item_id=item_id, name=name, item_type="Movie", video_height=1080))


def deleted_ids(db) -> list:
    with closing(sqlite3.connect(db.db_path)) as conn:
        return sorted(row[0] for row in conn.execute("SELECT item_id FROM media_items WHERE deleted_at IS NOT NULL"))


async def announced_ids(db) -> list:
    return [item_id for item_id, _ in await db.due_deletion_announcements(LATER)]


def lock_warnings(caplog) -> list:
    return [record.getMessage() for record in caplog.records
            if record.levelno == logging.WARNING and "stayed locked" in record.getMessage()]


async def nothing(db):
    return None


async def check_saved(db):
    assert await db.get_item("w2") is not None


async def check_marked(db):
    assert deleted_ids(db) == ["w1"]


async def mark(db):
    await db.mark_deleted("w1", NOW)


async def check_restored(db):
    assert deleted_ids(db) == []


async def schedule(db):
    await db.schedule_deletion_announcement("w1", payload("w1", "Wall Street", "ItemDeleted").model_dump_json(), NOW)


async def check_scheduled(db):
    assert await announced_ids(db) == ["w1"]


async def check_unscheduled(db):
    assert await announced_ids(db) == []


async def check_removed(db):
    assert await db.get_item("w1") is None


# For each write webhooks and deletions rely on: what is in place before it, the write, and what it leaves
WRITES = {
    "save_item": (nothing, lambda db: db.save_item(DatabaseItem(item_id="w2", name="Wall-E", item_type="Movie")),
                  check_saved),
    "mark_deleted": (nothing, lambda db: db.mark_deleted("w1", NOW), check_marked),
    "restore_item": (mark, lambda db: db.restore_item("w1"), check_restored),
    "schedule_deletion_announcement": (nothing, schedule, check_scheduled),
    "remove_deletion_announcement": (schedule, lambda db: db.remove_deletion_announcement("w1"), check_unscheduled),
    "delete_item": (nothing, lambda db: db.delete_item("w1"), check_removed),
}


@pytest.mark.parametrize("before, write, check", WRITES.values(), ids=WRITES.keys())
async def test_each_write_webhooks_and_deletions_rely_on_waits_out_a_held_lock(database, write_lock, caplog, before,
                                                                               write, check):
    await store(database, "w1", "Wall Street")
    await before(database)
    caplog.set_level(logging.WARNING)
    write_lock.take()

    await asyncio.gather(write(database), release_after(write_lock, 0.4))

    await check(database)
    assert lock_warnings(caplog), "no warning said the database stayed locked"


async def test_a_write_locked_past_the_limit_fails_once_the_limit_passes(database, write_lock, monkeypatch):
    monkeypatch.setattr(database_manager, "LOCKED_WRITE_LIMIT_SECONDS", 0.3, raising=False)
    write_lock.take()
    started = time.monotonic()

    with pytest.raises(sqlite3.OperationalError, match="locked"):
        await database.mark_deleted("w1", NOW)

    assert time.monotonic() - started >= 0.3


async def test_a_new_item_whose_webhook_comes_during_a_held_lock_is_announced_and_stored(service, write_lock):
    service.jellyfin.add(MediaItem(item_id="n1", name="Nomadland", item_type="Movie", video_height=1080))
    write_lock.take()

    result, _ = await asyncio.gather(service.process_webhook(payload("n1", "Nomadland", "ItemAdded")),
                                     release_after(write_lock, 0.4))

    assert result["action"] == "new_item", result
    assert [sent[0] for sent in service.discord.sent] == ["new_item"]
    assert await service.db.get_item("n1") is not None


async def test_a_deletion_settled_during_a_held_lock_is_recorded_once_the_lock_goes(service, write_lock):
    await store(service.db, "d1", "Dune")
    await service.process_webhook(payload("d1", "Dune", "ItemDeleted"))
    write_lock.take()

    await asyncio.gather(service._settle_expired_holds(time.time() + service.deletion_timeout + 1),
                         release_after(write_lock, 0.4))

    assert service.pending_deletions == {}
    assert deleted_ids(service.db) == ["d1"]
    assert await announced_ids(service.db) == ["d1"]


async def test_a_deletion_whose_recording_outlasts_the_limit_stays_pending_and_is_recorded_later(service, write_lock,
                                                                                                monkeypatch):
    monkeypatch.setattr(database_manager, "LOCKED_WRITE_LIMIT_SECONDS", 0.3, raising=False)
    await store(service.db, "g1", "Gattaca")
    await service.process_webhook(payload("g1", "Gattaca", "ItemDeleted"))
    write_lock.take()

    await service._settle_expired_holds(time.time() + service.deletion_timeout + 1)
    held_through_the_lock = list(service.pending_deletions)
    write_lock.release()
    await service._settle_expired_holds(time.time() + service.deletion_timeout + 1)

    assert held_through_the_lock, "the deletion left the pending list while its recording failed"
    assert service.pending_deletions == {}
    assert deleted_ids(service.db) == ["g1"]
    assert await announced_ids(service.db) == ["g1"]
