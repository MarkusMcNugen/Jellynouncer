"""MDBList, the optional ratings service: its ratings are read by IMDb id however MDBList writes its numbers, its current
Rotten Tomatoes and Metacritic scores come before OMDb's and Jellyfin's, a failure never puts the key in the log, and
the Configuration page masks its key like the others."""
import logging
from types import SimpleNamespace

import aiohttp
import pytest
from aiohttp import web

from jellynouncer import metadata_mdblist
from jellynouncer.config_models import SECRET_FIELDS, MetadataServicesConfig
from jellynouncer.media_models import MediaItem
from jellynouncer.metadata_mdblist import MDBListRateLimited, mdblist_ratings
from jellynouncer.metadata_services import MetadataService
from jellynouncer.ratings import rating_links

KEY = "secret-mdblist-key"
ANSWER = {"type": "movie", "ratings": [
    {"source": "imdb", "value": 7.0, "score": 70, "votes": 1000, "url": None},
    {"source": "tomatoes", "value": "72", "score": "72", "votes": None, "url": "https://www.rottentomatoes.com/m/x"},
    {"source": "metacritic", "value": 61, "score": 61, "votes": None, "url": "https://www.metacritic.com/movie/x"},
    {"source": "letterboxd", "value": "N/A", "score": None, "votes": None, "url": None},
    {"source": "popcorn", "value": "", "score": None},
]}


@pytest.fixture
async def mdblist(monkeypatch):
    """An MDBList stand-in on 127.0.0.1: ANSWER for tt0000001, 404 for tt0000004, 429 for tt0000002 and 500 for
    tt0000003, recording each request's key."""
    server = SimpleNamespace(keys=[])

    async def title(request):
        server.keys.append(request.query.get("apikey"))
        imdb_id = request.match_info["imdb_id"]
        if imdb_id == "tt0000002":
            return web.Response(status=429, headers={"X-RateLimit-Reset": "1796111000"})
        if imdb_id == "tt0000003":
            return web.Response(status=500)
        if imdb_id == "tt0000004":
            return web.Response(status=404)
        return web.json_response(ANSWER)

    app = web.Application()
    app.router.add_get("/imdb/{media_type}/{imdb_id}", title)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    host, port = runner.addresses[0][:2]
    monkeypatch.setattr(metadata_mdblist, "MDBLIST_API", f"http://{host}:{port}")
    yield server
    await runner.cleanup()


async def test_ratings_are_read_however_mdblist_writes_its_numbers(mdblist):
    async with aiohttp.ClientSession() as session:
        ratings = await mdblist_ratings(session, KEY, "tt0000001", "movie", 5)
        unknown = await mdblist_ratings(session, KEY, "tt0000004", "movie", 5)
        with pytest.raises(MDBListRateLimited):
            await mdblist_ratings(session, KEY, "tt0000002", "movie", 5)
        with pytest.raises(ValueError):
            await mdblist_ratings(session, KEY, "not-an-id", "movie", 5)

    assert ratings == {"imdb": {"value": 7.0, "score": 70.0, "url": None},
                       "tomatoes": {"value": 72.0, "score": 72.0, "url": "https://www.rottentomatoes.com/m/x"},
                       "metacritic": {"value": 61.0, "score": 61.0, "url": "https://www.metacritic.com/movie/x"}}
    assert unknown == {}
    assert mdblist.keys == [KEY, KEY, KEY]


def test_mdblists_rotten_tomatoes_and_metacritic_come_first_and_link_to_its_pages_without_wikidatas():
    item = MediaItem(item_id="x", name="X", item_type="Movie", imdb_id="tt0000001", critic_rating=40)
    metadata = {"omdb": {"imdb_rating": "6.9", "metascore": "50"},
                "mdblist": {"tomatoes": {"value": 72.0, "score": 72.0, "url": "https://www.rottentomatoes.com/m/x"},
                            "metacritic": {"value": 61.0, "score": 61.0, "url": None},
                            "tmdb": {"value": 7.3, "score": None, "url": None}}}

    links = {link["name"]: (link["value"], link["url"]) for link in rating_links(item, metadata)}

    assert links == {"IMDb": ("6.9", "https://www.imdb.com/title/tt0000001/"),
                     "RT": ("72%", "https://www.rottentomatoes.com/m/x"),
                     "MC": ("61", "https://www.metacritic.com/search/X/"),
                     "TMDb": ("7.3/10", None)}


async def test_a_failed_lookup_logs_neither_the_key_nor_the_address_and_is_not_kept(mdblist, caplog):
    service = MetadataService(MetadataServicesConfig(mdblist={"enabled": True, "api_key": KEY}))
    caplog.set_level(logging.DEBUG)
    async with aiohttp.ClientSession() as session:
        service.session = session
        found = await service._fetch_mdblist_ratings(MediaItem(item_id="a", name="A", item_type="Movie",
                                                               imdb_id="tt0000001"))
        again = await service._fetch_mdblist_ratings(MediaItem(item_id="a", name="A", item_type="Movie",
                                                               imdb_id="tt0000001"))
        failed = [await service._fetch_mdblist_ratings(MediaItem(item_id=imdb, name=imdb, item_type="Series",
                                                                 imdb_id=imdb))
                  for imdb in ("tt0000002", "tt0000003", "tt0000003")]

    logged = "\n".join(record.getMessage() for record in caplog.records if record.name.startswith("jellynouncer"))
    assert found == again and "tomatoes" in found
    assert failed == [{}, {}, {}]
    assert len(mdblist.keys) == 4
    assert KEY not in logged and "apikey" not in logged
    assert "MDBList answered 500" in logged


def test_the_mdblist_key_is_masked_like_the_other_keys():
    assert ("metadata_services", "mdblist", "api_key") in SECRET_FIELDS
