"""An OMDb request runs off the event loop: while the synchronous omdb library waits on the network, other
coroutines keep running."""
import asyncio
import threading
from types import SimpleNamespace

from jellynouncer.metadata_omdb import OMDbAPI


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
