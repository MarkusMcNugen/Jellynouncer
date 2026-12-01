"""An OMDb request runs off the event loop: while the synchronous omdb library waits on the network, other
coroutines keep running."""
import asyncio
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from jellynouncer.config_models import JellyfinConfig, MetadataServicesConfig, TVDBConfig
from jellynouncer.jellyfin_api import JellyfinAPI
from jellynouncer.metadata_omdb import OMDbAPI
from jellynouncer import metadata_services, metadata_tvdb
from jellynouncer.metadata_services import MetadataService
from jellynouncer.metadata_tvdb import TVDB
from jellynouncer.metadata_tmdb import TMDbAPI


class TVDBAnswer:
    """One answer of a stand-in TVDB server, used as the context manager session.request returns."""

    def __init__(self, status, body=None, headers=None):
        self.status, self.body, self.headers, self.content_type = status, body or {}, headers or {}, "application/json"

    async def json(self):
        return self.body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False


class TVDBServer:
    """Answers TVDB requests in order and records each one's Authorization header."""

    def __init__(self, *answers):
        self.answers, self.authorizations, self.closed = list(answers), [], False

    def request(self, method, url, **kwargs):
        self.authorizations.append((kwargs.get("headers") or {}).get("Authorization"))
        return self.answers.pop(0)


def signed_in_tvdb(token, *answers):
    tvdb = TVDB(api_key="key", pin="1234", max_retries=3)
    tvdb.bearer_token, tvdb.token_expires_at = token, datetime.now(timezone.utc) + timedelta(days=1)
    tvdb.session = TVDBServer(*answers)
    return tvdb


async def test_tvdb_logs_in_again_when_its_token_is_refused():
    tvdb = signed_in_tvdb("stale", TVDBAnswer(401), TVDBAnswer(200, {"data": {"token": "fresh"}}),
                          TVDBAnswer(200, {"data": {"id": 81189}}))

    answer = await tvdb._make_request("GET", "/series/81189")

    assert answer == {"data": {"id": 81189}}
    assert tvdb.session.authorizations == ["Bearer stale", None, "Bearer fresh"]


@pytest.mark.parametrize("retry_after, answered, waits", [("3600", False, []), ("1.5", True, [1.5])])
async def test_tvdb_waits_out_a_short_rate_limit_and_not_a_long_one(monkeypatch, retry_after, answered, waits):
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(metadata_tvdb, "asyncio", SimpleNamespace(sleep=sleep, TimeoutError=asyncio.TimeoutError))
    tvdb = signed_in_tvdb("token", TVDBAnswer(429, headers={"Retry-After": retry_after}),
                          TVDBAnswer(200, {"data": {"id": 81189}}))

    if answered:
        assert await tvdb._make_request("GET", "/series/81189") == {"data": {"id": 81189}}
    else:
        with pytest.raises(metadata_tvdb.TVDBRateLimitError):
            await tvdb._make_request("GET", "/series/81189")
    assert slept == waits


def test_cached_ratings_expire_after_cache_duration_hours(monkeypatch):
    service = MetadataService(MetadataServicesConfig(cache_duration_hours=1))
    now = [1000.0]
    monkeypatch.setattr(metadata_services, "time", SimpleNamespace(time=lambda: now[0]))
    service._set_cached_metadata("omdb:tt0113277", {"imdbRating": "8.3"})

    now[0] += 3599
    assert service._get_cached_metadata("omdb:tt0113277") == {"imdbRating": "8.3"}
    now[0] += 2
    assert service._get_cached_metadata("omdb:tt0113277") is None


async def test_tvdb_logs_in_with_the_subscriber_pin_and_uses_its_own_settings():
    service = MetadataService(MetadataServicesConfig(
        tvdb=TVDBConfig(enabled=True, api_key="tvdb-key", subscriber_pin="1234"),
        tvdb_cache_ttl_hours=12, request_timeout_seconds=7, retry_attempts=2, rate_limit_wait_seconds=30))

    await service.initialize(None, None)

    client = service.tvdb_client
    assert (client.pin, client.cache_ttl, client.timeout.total, client.max_retries, client.max_rate_limit_wait) == (
        "1234", 12 * 3600, 7, 2, 30)


async def test_jellyfin_sees_the_configured_client_and_device(monkeypatch):
    identities = []

    class Configuration:
        def __init__(self):
            self.data = {}

        def app(self, *identity):
            identities.append(identity)

    class Client:
        def __init__(self):
            self.config = Configuration()
            server = {"ServerName": "Home", "Version": "10.10.7"}
            self.jellyfin = SimpleNamespace(try_server=lambda: server, get_system_info=lambda: server)

    monkeypatch.setattr("jellynouncer.jellyfin_api.JellyfinClient", Client)
    api = JellyfinAPI(JellyfinConfig.model_construct(
        server_url="http://jellyfin:8096", api_key="k" * 32, user_id="u" * 32, client_name="Jellynouncer",
        client_version="2.0.0", device_name="living-room", device_id="device-7"))

    assert await api.connect()
    assert identities == [("Jellynouncer", "2.0.0", "living-room", "device-7")]


async def test_a_jellyfin_request_does_not_hold_the_event_loop():
    api = JellyfinAPI(JellyfinConfig.model_construct(server_url="http://jellyfin:8096", api_key="k" * 32,
                                                     user_id="u" * 32))
    loop_ran = threading.Event()

    def get_item(item_id):
        # Answers only once another coroutine has run, which none can while this call holds the event loop
        return {"Id": item_id, "Name": "Heat"} if loop_ran.wait(timeout=5) else None

    async def connected():
        return True

    async def another_coroutine():
        loop_ran.set()

    api.is_connected = connected
    api.client = SimpleNamespace(jellyfin=SimpleNamespace(get_item=get_item))

    item, _ = await asyncio.gather(api.get_item("i1"), another_coroutine())

    assert item is not None and loop_ran.is_set()


async def test_a_tmdb_request_does_not_hold_the_event_loop(monkeypatch):
    # tmdbv3api writes TMDB_API_KEY into the environment; registered here so it is removed afterwards
    monkeypatch.setenv("TMDB_API_KEY", "unset")
    monkeypatch.delenv("TMDB_API_KEY")
    api = TMDbAPI(api_key="key", enabled=True)
    api.enabled = True  # as initialize() leaves it once TMDb answers
    loop_ran = threading.Event()

    def details(tmdb_id):
        # Answers only once another coroutine has run, which none can while this call holds the event loop
        return {"id": tmdb_id, "title": "Heat"} if loop_ran.wait(timeout=5) else None

    async def another_coroutine():
        loop_ran.set()

    response, _ = await asyncio.gather(api._make_request(details, 949), another_coroutine())

    assert response is not None and loop_ran.is_set()


async def test_an_omdb_request_does_not_hold_the_event_loop():
    api = OMDbAPI(api_key="key", enabled=True)
    loop_ran = threading.Event()

    def get(**kwargs):
        # Answers only once another coroutine has run, which none can while this call holds the event loop
        return {"Response": "True" if loop_ran.wait(timeout=5) else "False", "Title": "Heat", "imdbID": "tt0113277"}

    async def another_coroutine():
        loop_ran.set()

    api.client = SimpleNamespace(get=get)

    response, _ = await asyncio.gather(api._make_request(imdbid="tt0113277"), another_coroutine())

    assert response is not None and loop_ran.is_set()
