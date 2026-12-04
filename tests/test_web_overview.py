"""Overview requests made while the Jellyfin statistics are stale share one background refresh, and every field of
the overview is one something fills."""
import asyncio

from jellynouncer import web_api


async def test_the_overview_answers_only_with_fields_something_fills(database, web_db):
    """Fresh Jellyfin statistics, the library database and the web database's history make the whole overview; the
    host's own figures fill system_health."""
    service = web_api.WebInterfaceService()
    service.db, service.web_db = database, web_db
    await web_db.save_jellyfin_stats({"server_name": "Jellyfin", "total_items": 1})

    overview = (await service.get_overview_stats()).model_dump()

    assert set(overview) == {"total_items", "items_today", "recent_notifications", "system_health", "jellyfin_stats",
                             "historical_stats", "synced_items", "webhook_stats", "notification_stats",
                             "filtering_stats", "channel_routing"}
    assert set(overview["system_health"]) == {"database", "database_size_mb", "uptime_hours", "cpu_usage",
                                              "memory_usage", "disk_usage"}
    assert "system_info" not in overview["jellyfin_stats"]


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


async def test_the_refresh_request_joins_the_shared_refresh_and_answers_with_the_current_figures(monkeypatch):
    service = web_api.WebInterfaceService()
    release = asyncio.Event()
    refreshes = []

    async def refresh():
        refreshes.append(True)
        await release.wait()
        return {}

    async def overview():
        return {"total_items": 1}

    monkeypatch.setattr(service, "refresh_jellyfin_stats", refresh)
    monkeypatch.setattr(service, "get_overview_stats", overview)
    monkeypatch.setattr(web_api, "web_service", service)

    service.refresh_stats_in_background()
    running = service.stats_refresh
    answer = await web_api.refresh_overview(current_user=None)
    release.set()
    await running

    assert (answer["stats"], refreshes, service.stats_refresh is running) == ({"total_items": 1}, [True], True)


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
