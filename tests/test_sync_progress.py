"""A library sync records its progress as it stores each batch, logs it, and removes the record when it ends; the
background tasks remove a record that a stopped sync left; and the overview describes a sync from its record."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from jellynouncer import web_api
from jellynouncer.database_models import DatabaseItem


def test_the_overview_describes_a_sync_from_its_progress_record():
    now = datetime.now(timezone.utc)
    started = (now - timedelta(seconds=100)).isoformat()
    record = {"sync_type": "initial", "started_at": started, "items_total": 1000, "items_stored": 250,
              "updated_at": (now - timedelta(seconds=5)).isoformat()}

    fields = web_api.sync_progress_fields(record, now)

    assert fields == {"is_syncing": True, "sync_progress": 25.0, "items_processed": 250, "items_total": 1000,
                      "items_per_second": 2.5, "eta_seconds": 300, "sync_started_at": started}


def test_without_a_progress_record_the_overview_describes_no_sync():
    assert web_api.sync_progress_fields(None, datetime.now(timezone.utc)) == {}


async def test_a_sync_records_and_logs_its_progress_per_batch_and_removes_the_record_at_the_end(service, monkeypatch):
    recorded, logged = [], []

    async def stream(changed_since=None):
        for batch in range(3):
            yield [{"Id": f"{batch}a", "Name": "A"}, {"Id": f"{batch}b", "Name": "B"}], 6

    async def connected():
        return True

    async def convert(item_data):
        return DatabaseItem(item_id=item_data["Id"], name=item_data["Name"], item_type="Movie")

    async def save(items):
        progress = (await service.db.get_stats())["sync_progress"]
        recorded.append((progress["sync_type"], progress["items_total"], progress["items_stored"]))
        return {"successful": len(items), "failed": 0, "new": len(items)}

    service.jellyfin.get_items_stream = stream
    service.jellyfin.is_connected = connected
    service._convert_item_safe = convert
    monkeypatch.setattr(service.db, "save_items_batch", save)
    handler = logging.Handler(logging.INFO)
    handler.emit = lambda record: logged.append(record.getMessage())
    previous_level = service.logger.level
    service.logger.addHandler(handler)
    service.logger.setLevel(logging.INFO)
    try:
        result = await asyncio.wait_for(service.sync_jellyfin_library(background=True), timeout=10)
    finally:
        service.logger.removeHandler(handler)
        service.logger.setLevel(previous_level)

    assert result["status"] == "success"
    assert recorded == [("background", 0, 0), ("background", 6, 2), ("background", 6, 4)]
    assert (await service.db.get_stats())["sync_progress"] is None
    assert [line.split(" items stored")[0] for line in logged if line.startswith("Library sync: ")] == [
        "Library sync: 2 of 6", "Library sync: 4 of 6", "Library sync: 6 of 6"]


async def test_the_background_tasks_remove_a_progress_record_a_stopped_sync_left(service, monkeypatch):
    async def check():
        pass

    await service.db.record_sync_progress("initial", datetime.now(timezone.utc), 1000, 250)
    monkeypatch.setattr(service, "_check_initial_sync", check)
    service.shutdown_event.set()

    await service.background_tasks()

    assert (await service.db.get_stats())["sync_progress"] is None
