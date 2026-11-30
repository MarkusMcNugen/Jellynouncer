"""Jellyfin going offline and coming back each send one server status notification; the one for its return says how
long it was down and how many notifications are waiting out a Discord rate limit."""
import asyncio
from types import SimpleNamespace


async def test_a_server_that_comes_back_is_reported_with_its_downtime(service):
    sent = []
    connected = False

    async def send_server_status(data):
        sent.append(data)

    async def is_connected():
        return connected

    async def system_info():
        return {"ServerName": "Jellyfin"}

    async def health():
        return {"status": "healthy"}

    service.config = SimpleNamespace(jellyfin=SimpleNamespace(server_url="http://jellyfin:8096"),
                                     notifications=service.config.notifications)
    service.discord.send_server_status = send_server_status
    service.discord.notification_queue = asyncio.Queue()
    service.discord.notification_queue.put_nowait({"item_name": "waiting"})
    service.jellyfin.is_connected = is_connected
    service.jellyfin.get_system_info = system_info
    service.health_check = health

    await service._check_server_status()
    service.offline_since -= 2 * 3600 + 5 * 60
    connected = True
    await service._check_server_status()
    await service._check_server_status()

    assert [status["is_online"] for status in sent] == [False, True]
    assert sent[1]["downtime_duration"] == "2h 5m"
    assert sent[1]["queue_status"] == {"total": 1}
