"""Overview requests made while the Jellyfin statistics are stale share one background refresh."""
import asyncio

from jellynouncer import web_api


async def test_overview_requests_while_the_statistics_are_stale_share_one_refresh(monkeypatch):
    service = web_api.WebInterfaceService()
    release = asyncio.Event()
    refreshes = []

    async def refresh():
        refreshes.append(True)
        await release.wait()
        return {}

    monkeypatch.setattr(service, "refresh_jellyfin_stats", refresh)

    service.refresh_stats_in_background()
    first = service.stats_refresh
    service.refresh_stats_in_background()
    await asyncio.sleep(0)
    release.set()
    await first

    assert (refreshes, service.stats_refresh is first) == ([True], True)


async def test_shutdown_stops_the_periodic_statistics_refresh():
    service = object.__new__(web_api.WebInterfaceService)
    service.logger, service.stats_refresh = web_api.logger, None
    started = asyncio.Event()

    async def refresh_jellyfin_stats():
        started.set()
        await asyncio.sleep(3600)

    service.refresh_jellyfin_stats = refresh_jellyfin_stats
    service.periodic_refresh = asyncio.create_task(service._periodic_stats_refresh())
    await started.wait()

    await service.stop_background_tasks()

    assert service.periodic_refresh.cancelled()
