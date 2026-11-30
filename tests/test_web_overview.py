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
