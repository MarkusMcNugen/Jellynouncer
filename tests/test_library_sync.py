"""A library sync that stops early returns; the initial sync runs from the background tasks and counts as done once
it has run through, and one that did not logs why; a manual sync returns while it runs; and before the initial sync
has run, an update webhook for an item the database lacks stores the item without announcing it."""
import asyncio
import logging
from datetime import timedelta
from types import SimpleNamespace

from jellynouncer.webhook_models import WebhookPayload


async def test_a_sync_that_stops_early_returns(service):
    async def stream(changed_since=None):
        for _ in range(40):
            yield [{"Id": "x", "Name": "X"}], 40

    async def connected():
        return True

    async def unconvertible(item_data):
        raise ValueError("cannot convert")

    service.jellyfin.get_items_stream = stream
    service.jellyfin.is_connected = connected
    service._convert_item_safe = unconvertible

    result = await asyncio.wait_for(service.sync_jellyfin_library(background=True), timeout=10)

    assert result["status"] == "error"
    assert not service.sync_in_progress


async def test_background_tasks_run_the_initial_sync_first(service, monkeypatch):
    checked = []

    async def check():
        checked.append(True)

    monkeypatch.setattr(service, "_check_initial_sync", check)
    service.shutdown_event.set()

    await service.background_tasks()

    assert checked == [True]


async def test_an_initial_sync_that_ran_through_with_some_failures_counts_as_done(service, tmp_path, monkeypatch):
    async def partial(background=False):
        return {"status": "partial"}

    service.config = SimpleNamespace(server=SimpleNamespace(data_dir=str(tmp_path)),
                                     notifications=service.config.notifications)
    service.initial_sync_complete = False
    monkeypatch.setattr(service, "sync_jellyfin_library", partial)

    await service._check_initial_sync()

    assert service.initial_sync_complete
    assert (tmp_path / "init_complete").exists()


async def test_a_first_sync_that_did_not_run_through_is_tried_again_after_the_sync_interval(service, tmp_path,
                                                                                         monkeypatch):
    results = iter([{"status": "warning"}, {"status": "success"}])

    async def sync(background=False):
        return next(results)

    service.config = SimpleNamespace(server=SimpleNamespace(data_dir=str(tmp_path)),
                                     database=SimpleNamespace(sync_interval_minutes=10),
                                     notifications=service.config.notifications)
    service.initial_sync_complete = False
    monkeypatch.setattr(service, "sync_jellyfin_library", sync)

    await service._perform_initial_sync()
    ended = service._last_pass_ended
    due_at_once, due_later = (service._initial_sync_due(ended + timedelta(minutes=minutes)) for minutes in (1, 10))
    await service._perform_initial_sync()

    assert (due_at_once, due_later) == (False, True)
    assert service.initial_sync_complete
    assert (tmp_path / "init_complete").exists()


async def test_a_first_sync_that_did_not_run_through_logs_why(service, tmp_path, monkeypatch):
    async def empty(background=False):
        return {"status": "warning", "message": "No items found in library"}

    service.config = SimpleNamespace(server=SimpleNamespace(data_dir=str(tmp_path)),
                                     database=SimpleNamespace(sync_interval_minutes=10),
                                     notifications=service.config.notifications)
    service.initial_sync_complete = False
    monkeypatch.setattr(service, "sync_jellyfin_library", empty)
    warnings = []
    handler = logging.Handler(logging.WARNING)
    handler.emit = lambda record: warnings.append(record.getMessage())
    service.logger.addHandler(handler)
    try:
        await service._perform_initial_sync()
    finally:
        service.logger.removeHandler(handler)

    assert not service.initial_sync_complete
    assert [warning for warning in warnings if "first library sync" in warning] == [
        "The first library sync did not run through, so it runs again after the sync interval: "
        "No items found in library"]


async def test_shutting_down_stops_the_deletion_task(service):
    await service.process_webhook(WebhookPayload(ItemId="z1", Name="Zodiac", ItemType="Movie",
                                                 NotificationType="ItemDeleted"))
    task = service.deletion_cleanup_task

    await service.cleanup()

    assert task.done()


async def test_a_manual_sync_returns_while_the_sync_runs(service, monkeypatch):
    release = asyncio.Event()

    async def slow_sync(background=False):
        await release.wait()
        return {"status": "success"}

    monkeypatch.setattr(service, "sync_jellyfin_library", slow_sync)

    started = await asyncio.wait_for(service.trigger_manual_sync(), timeout=1)
    again = await service.trigger_manual_sync()
    release.set()
    await service.manual_sync_task

    assert (started["status"], again["status"]) == ("success", "warning")
