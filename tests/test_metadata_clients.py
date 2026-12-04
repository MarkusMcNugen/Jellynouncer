"""An OMDb request runs off the event loop: while the synchronous omdb library waits on the network, other
coroutines keep running."""
import asyncio
import logging
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from tmdbv3api.exceptions import TMDbException

from jellynouncer.config_models import JellyfinConfig, MetadataServicesConfig, TVDBConfig
from jellynouncer.jellyfin_api import JellyfinAPI
from jellynouncer.media_models import MediaItem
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


@pytest.mark.parametrize("client, method, fetch, answer", [
    ("omdb_client", "get_metadata_for_item", "_fetch_omdb_metadata",
     SimpleNamespace(imdb_id="tt2", plot=None, ratings=None, ratings_dict=None)),
    ("tvdb_client", "get_episode_metadata", "_fetch_tvdb_metadata", SimpleNamespace(tvdb_id=2, overview=None)),
    ("tmdb_client", "get_metadata_for_item", "_fetch_tmdb_metadata", SimpleNamespace(tmdb_id=2, overview=None)),
])
async def test_an_answer_without_a_plot_overview_or_ratings_is_kept_and_logs_no_error(caplog, client, method, fetch,
                                                                                       answer):
    service = MetadataService(MetadataServicesConfig())

    async def answered(*_):
        return answer

    setattr(service, client, SimpleNamespace(**{method: answered}))
    caplog.set_level(logging.DEBUG)
    episode = MediaItem(item_id="e1", name="Pilot", item_type="Episode", tvdb_id="2", imdb_id="tt2")

    assert await getattr(service, fetch)(episode) is answer
    assert [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING] == []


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
            self.auth = SimpleNamespace(revoke_token=lambda: None)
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


def test_a_title_tmdb_does_not_have_is_no_error_and_is_not_asked_again(monkeypatch, caplog):
    # tmdbv3api writes TMDB_API_KEY into the environment; registered here so it is removed afterwards
    monkeypatch.setenv("TMDB_API_KEY", "unset")
    monkeypatch.delenv("TMDB_API_KEY")
    api = TMDbAPI(api_key="key", enabled=True)
    api.enabled = True
    calls = []

    def missing(tmdb_id):
        calls.append(tmdb_id)
        raise TMDbException("The resource you requested could not be found.")

    def refused(tmdb_id):
        calls.append(tmdb_id)
        raise TMDbException("Invalid API key: You must be granted a valid key.")

    caplog.set_level(logging.DEBUG)
    caplog.clear()
    missing_answer = api._request_now(missing, 1)
    quiet = [record for record in caplog.records if record.levelno >= logging.WARNING]
    refused_answer = api._request_now(refused, 2)

    assert missing_answer is None and refused_answer is None
    assert calls == [1, 2, 2]
    assert quiet == []
    assert [record.levelname for record in caplog.records if record.levelno >= logging.WARNING] == ["WARNING", "ERROR"]


@pytest.mark.parametrize("lookup", ["get_series_metadata", "get_season_metadata", "get_episode_metadata"])
async def test_a_title_tvdb_does_not_have_logs_no_warning(caplog, lookup):
    tvdb = signed_in_tvdb("token", TVDBAnswer(404))
    caplog.set_level(logging.DEBUG)

    assert await getattr(tvdb, lookup)(11157871) is None
    assert [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING] == []


async def test_an_episode_tmdb_does_not_have_logs_no_warning(monkeypatch, caplog):
    # tmdbv3api writes TMDB_API_KEY into the environment; registered here so it is removed afterwards
    monkeypatch.setenv("TMDB_API_KEY", "unset")
    monkeypatch.delenv("TMDB_API_KEY")
    api = TMDbAPI(api_key="key", enabled=True)
    api.enabled = True

    async def nothing(item):
        return None

    api._get_episode_metadata = nothing
    caplog.set_level(logging.DEBUG)
    caplog.clear()

    assert await api.get_metadata_for_item(MediaItem(item_id="e1", name="Pilot", item_type="Episode")) is None
    assert [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING] == []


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
