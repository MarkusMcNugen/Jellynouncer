"""Every rating a post shows comes in one order with a link to the item's page there: Rotten Tomatoes from OMDb while it
still sends one, else Jellyfin's critic rating; Rotten Tomatoes and Metacritic pages from Wikidata by IMDb id, else
each site's search; and every template shows the same linked line."""
import json
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import pytest
from aiohttp import web

from jellynouncer import metadata_wikidata
from jellynouncer.config_models import MetadataServicesConfig
from jellynouncer.media_models import MediaItem
from jellynouncer.metadata_services import MetadataService
from jellynouncer.metadata_wikidata import rating_pages
from jellynouncer.ratings import rating_line, rating_links
from jellynouncer.template_files import create_template_environment
from jellynouncer.template_samples import common_variables, group_context, sample_item

OMDB = {"imdb_rating": "7.0", "metascore": "61", "ratings_dict": {}}
TMDB = {"rating_display": "7.0", "tmdb_id": 603, "media_type": "movie"}
PAGES = {"rotten_tomatoes": "m/the_matrix", "metacritic": "movie/the-matrix"}


def matrix(**fields):
    return MediaItem(item_id="m", name="The Matrix", item_type="Movie", imdb_id="tt0133093", **fields)


def test_ratings_come_in_order_each_linked_to_its_page():
    links = rating_links(matrix(critic_rating=88), {"omdb": OMDB, "tmdb": TMDB, "pages": PAGES})

    assert [(link["name"], link["value"], link["url"]) for link in links] == [
        ("IMDb", "7.0", "https://www.imdb.com/title/tt0133093/"),
        ("RT", "88%", "https://www.rottentomatoes.com/m/the_matrix"),
        ("MC", "61", "https://www.metacritic.com/movie/the-matrix/"),
        ("TMDb", "7.0/10", "https://www.themoviedb.org/movie/603"),
    ]


def test_omdbs_rotten_tomatoes_score_comes_before_jellyfins_and_search_pages_stand_in_for_unknown_ones():
    omdb = dict(OMDB, ratings_dict={"rotten_tomatoes": {"source": "Rotten Tomatoes", "value": "72%"}})
    links = {link["name"]: link for link in rating_links(matrix(critic_rating=88), {"omdb": omdb})}

    assert links["RT"]["value"] == "72%"
    assert links["RT"]["url"] == "https://www.rottentomatoes.com/search?search=The%20Matrix"
    assert links["MC"]["url"] == "https://www.metacritic.com/search/The%20Matrix/"


def test_a_source_without_a_score_is_left_out_and_the_line_links_each_rating():
    links = rating_links(matrix(), {"omdb": {"imdb_rating": "N/A", "metascore": "61"}})
    unlinked = rating_line([{"name": "IMDb", "value": "7.0", "url": None}])

    assert [link["name"] for link in links] == ["MC"]
    assert rating_line(links) == "[**MC:**\N{NO-BREAK SPACE}61](https://www.metacritic.com/search/The%20Matrix/)"
    assert unlinked == "**IMDb:**\N{NO-BREAK SPACE}7.0"


@pytest.mark.parametrize("name", ["new_item.j2", "new_item-full.j2", "upgraded_item.j2", "upgraded_item-full.j2"])
def test_every_single_item_template_shows_the_linked_ratings_line(name):
    item = sample_item("Movie")
    action = "upgraded_item" if name.startswith("upgraded") else "new_item"
    environment = create_template_environment(Path(__file__).resolve().parent.parent / "templates")
    post = json.loads(environment.get_template(name).render(**common_variables(action, item)))["embeds"][0]

    ratings = next(field["value"] for field in post["fields"] if field["name"] == "⭐ Ratings")
    assert ratings == rating_line(item["rating_links"])
    assert "[**RT:**" in ratings and "[**MC:**" in ratings


@pytest.mark.parametrize("name", ["new_items_by_event.j2", "new_items_by_type.j2", "new_items_grouped.j2",
                                  "upgraded_items_by_event.j2", "upgraded_items_by_type.j2", "upgraded_items_grouped.j2"])
def test_every_grouped_template_shows_the_linked_ratings_line(name):
    item = sample_item("Movie")
    action = "upgraded_item" if name.startswith("upgraded") else "new_item"
    environment = create_template_environment(Path(__file__).resolve().parent.parent / "templates")
    post = environment.get_template(name).render(**group_context(action, [item, sample_item("Movie", name="Dune")]))

    assert json.dumps(rating_line(item["rating_links"]))[1:-1] in post


@pytest.fixture
async def wikidata(monkeypatch):
    """A Wikidata stand-in on 127.0.0.1 answering every query with rows, and IMDb id tt0000002 with a server error,
    counting the queries."""
    server = SimpleNamespace(rows=[{"rt": {"value": "m/the_matrix"}, "mc": {"value": "movie/the-matrix"}}], queries=0)

    async def sparql(request):
        server.queries += 1
        server.query = request.query["query"]
        if '"tt0000002"' in server.query:
            return web.Response(status=500)
        return web.json_response({"results": {"bindings": server.rows}})

    app = web.Application()
    app.router.add_get("/sparql", sparql)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    host, port = runner.addresses[0][:2]
    monkeypatch.setattr(metadata_wikidata, "WIKIDATA_SPARQL", f"http://{host}:{port}/sparql")
    yield server
    await runner.cleanup()


async def test_wikidata_names_the_pages_by_imdb_id_and_rejects_anything_else(wikidata):
    async with aiohttp.ClientSession() as session:
        pages = await rating_pages(session, "tt0133093", 5)
        wikidata.rows = []
        nothing = await rating_pages(session, "tt0000001", 5)
        with pytest.raises(ValueError):
            await rating_pages(session, 'tt1" } ?x ?y ?z . {', 5)

    assert pages == PAGES
    assert nothing == {"rotten_tomatoes": None, "metacritic": None}
    assert '"tt0000001"' in wikidata.query and wikidata.queries == 2


async def test_the_metadata_service_reads_wikidata_once_and_goes_without_it_when_it_cannot(wikidata):
    service = MetadataService(MetadataServicesConfig())
    async with aiohttp.ClientSession() as session:
        service.session = session
        first = await service._fetch_rating_pages(matrix())
        second = await service._fetch_rating_pages(matrix())
        unreadable = MediaItem(item_id="x", name="X", item_type="Movie", imdb_id="tt0000002")
        missing = [await service._fetch_rating_pages(unreadable) for _ in range(2)]

    assert first == second == PAGES
    assert missing == [{}, {}]
    assert wikidata.queries == 3
