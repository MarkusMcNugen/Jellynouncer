"""Jellyfin going offline and coming back each send one server status notification; the one for its return says how
long it was down and how many notifications are waiting out a Discord rate limit. Both name Jellyfin by the address
people open it at. The connection check asks Jellyfin each time it runs and keeps why it failed, and the offline
notification gives that reason in plain words with the address Jellynouncer tried. A request through the Jellyfin
client library fails with the library's own error: an unreachable server with its unreachable error, which names the
cause, and a refused key with its unauthorized error, after which the key stays in the client for the next request."""
import asyncio
import logging
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from jellyfin_apiclient_python.exceptions import HTTPException

from jellynouncer.config_models import JellyfinConfig
from jellynouncer.jellyfin_api import JellyfinAPI, connection_failure_reason


def wrapped(error, *wrappers):
    """error inside each of wrappers in turn, each caused by the one before, as requests and aiohttp wrap the
    operating system's error."""
    for wrapper in wrappers:
        wrapper.__cause__, error = error, wrapper
    return error


@pytest.mark.parametrize("cause,reason", [
    (ConnectionRefusedError(111, "Connection refused"), "Connection refused"),
    (socket.gaierror(-2, "Name or service not known"), "The server's name could not be looked up"),
    (TimeoutError("timed out"), "No answer in time"),
    (OSError(113, "No route to host"), "No route to host"),
])
def test_a_connection_failure_is_named_by_the_cause_its_wrappers_hold(cause, reason):
    error = wrapped(cause, RuntimeError("Failed to establish a new connection"),
                    ConnectionError("HTTPConnectionPool(host='jellyfin', port=8096): Max retries exceeded"))

    assert connection_failure_reason(error) == reason


def test_a_failure_without_a_system_error_is_named_by_its_message_without_the_address_asked():
    error = RuntimeError("401 Client Error: Unauthorized for url: http://jellyfin:8096/System/Info/Public\nmore")

    assert connection_failure_reason(error) == "401 Client Error: Unauthorized"


async def test_the_connection_check_asks_jellyfin_each_time_and_keeps_why_it_failed():
    api = JellyfinAPI(JellyfinConfig.model_construct(server_url="http://jellyfin:8096", api_key="k" * 32,
                                                     user_id="u" * 32))
    answers = [{"ServerName": "Home"}, ConnectionRefusedError(111, "Connection refused")]

    def try_server():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    api.client = SimpleNamespace(jellyfin=SimpleNamespace(try_server=try_server, get_system_info=try_server))

    assert await api.is_connected()
    assert api.last_connection_error is None
    api.last_connection_check -= api.connection_check_interval + 1

    assert not await api.is_connected()
    assert connection_failure_reason(api.last_connection_error) == "Connection refused"


def jellyfin_at(address):
    return JellyfinAPI(JellyfinConfig.model_construct(server_url=address, api_key="k" * 32, user_id="u" * 32))


def refused_address():
    """An address on this machine where nothing listens, so a connection to it is refused at once."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"http://127.0.0.1:{port}"


class RefusingJellyfin(BaseHTTPRequestHandler):
    """Answers every request 401, as Jellyfin answers an API key it does not accept."""

    def do_GET(self):
        self.send_response(401)
        self.send_header("Content-Length", "0")
        self.end_headers()


@pytest.fixture
def refusing_jellyfin():
    """The address of a server on this machine that answers every request 401, stopped when the test ends."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), RefusingJellyfin)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=10)


def test_an_unreachable_server_fails_with_the_client_librarys_error_naming_the_cause():
    client = jellyfin_at(refused_address())._new_client()

    # The request every client call makes, tried once: Windows takes about 2 s to report each refused connection,
    # and the library's calls try six times
    with pytest.raises(HTTPException) as raised:
        client.jellyfin._http("GET", "Users", {"retry": 0})

    assert raised.value.status == "ServerUnreachable"
    assert connection_failure_reason(raised.value) == "Connection refused"


def test_a_refused_key_stays_in_the_client_for_the_next_request(refusing_jellyfin, caplog):
    client = jellyfin_at(refusing_jellyfin)._new_client()
    caplog.set_level(logging.WARNING)

    with pytest.raises(HTTPException) as raised:
        client.jellyfin.get_users()

    assert raised.value.status == "Unauthorized"
    assert client.config.data["auth.token"] == "k" * 32
    assert any("refused the API key" in record.getMessage() for record in caplog.records)


async def test_an_offline_notification_says_why_with_the_address_tried(service):
    sent = []

    async def send_server_status(data):
        sent.append(data)

    async def is_connected():
        return False

    service.config = SimpleNamespace(jellyfin=JellyfinConfig(
        server_url="http://jellyfin:8096", api_key="0123456789abcdef" * 2, user_id="fedcba9876543210" * 2,
        live_events=False), notifications=service.config.notifications)
    service.discord.send_server_status = send_server_status
    service.jellyfin.is_connected = is_connected
    service.jellyfin.last_connection_error = wrapped(ConnectionRefusedError(111, "Connection refused"),
                                                     ConnectionError("Max retries exceeded"))

    await service._check_server_status()

    assert sent[0]["error_details"] == "Connection refused at jellyfin:8096"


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

    jellyfin = JellyfinConfig(server_url="http://jellyfin:8096", api_key="0123456789abcdef" * 2,
                              user_id="fedcba9876543210" * 2, public_url="https://jellyfin.example.com",
                              live_events=False)
    service.config = SimpleNamespace(jellyfin=jellyfin, notifications=service.config.notifications)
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
    assert [status["jellyfin_url"] for status in sent] == ["https://jellyfin.example.com"] * 2
    assert sent[1]["downtime_duration"] == "2h 5m"
    assert sent[1]["queue_status"] == {"total": 1}
