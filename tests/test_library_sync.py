"""A library sync that stops early returns; the initial sync runs from the background tasks and counts as done once
it has run through; a manual sync returns while it runs; and before the initial sync has run, an update webhook for
an item the database lacks stores the item without announcing it."""
import asyncio
from types import SimpleNamespace

from jellynouncer.webhook_models import WebhookPayload


async def test_a_sync_that_stops_early_returns(service):
    async def stream():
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
