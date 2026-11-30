"""An OMDb request runs off the event loop: while the synchronous omdb library waits on the network, other
coroutines keep running."""
import asyncio
import threading
from types import SimpleNamespace

from jellynouncer.config_models import JellyfinConfig
from jellynouncer.jellyfin_api import JellyfinAPI
from jellynouncer.metadata_omdb import OMDbAPI
from jellynouncer.metadata_tmdb import TMDbAPI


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


async def test_a_tmdb_request_does_not_hold_the_event_loop():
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
