"""A post's footer names the Jellyfin server, then exactly the services whose details the post shows: OMDb only when the
post shows something from OMDb, MDBList when a score came from it, what any item of a grouped post shows, and nothing
from a template that failed before the one that rendered."""
import shutil
from pathlib import Path

import pytest

from jellynouncer.config_models import DiscordConfig, NotificationsConfig, TemplatesConfig, WebhookConfig
from jellynouncer.discord_services import DiscordNotifier, PendingNotification, ThumbnailManager
from jellynouncer.media_models import MediaItem
from jellynouncer.source_credits import SourceData, credit_line
from jellynouncer.template_files import create_template_environment

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
OMDB_RATED = {"imdb_rating": "8.3", "plot": None}
OMDB_EMPTY = {"imdb_rating": "N/A", "plot": None, "title": "Pilot"}
TMDB = {"tmdb_id": 949, "media_type": "movie", "overview": "A group of professional thieves.", "rating_display": "7.9"}


def notifier(templates=TEMPLATES, templates_config=None) -> DiscordNotifier:
    made = DiscordNotifier(DiscordConfig(webhooks={"default": WebhookConfig(
        name="General", url="https://discord.com/api/webhooks/1/default", enabled=True)}))
    made.thumbnail_manager = ThumbnailManager("http://jellyfin.local")
    made.template_dir = str(templates)
    made.jinja_env = create_template_environment(templates)
    made.templates_config = templates_config
    made.notifications_config = NotificationsConfig()
    return made


def film() -> MediaItem:
    return MediaItem(item_id="heat", name="Heat", item_type="Movie", year=1995, imdb_id="tt0113277", server_name="Home")


def episode(item_id="pilot") -> MediaItem:
    return MediaItem(item_id=item_id, name="Pilot", item_type="Episode", series_name="Severance", season_number=1,
                     episode_number=1, overview="Mark leads a team.", server_name="Home")


async def footer(made: DiscordNotifier, item: MediaItem, metadata: dict) -> str:
    return (await made.render_embed(item, "new_item", None, metadata=metadata))["embeds"][0]["footer"]["text"]


def test_reading_a_value_notes_its_service_only_when_the_value_holds_something():
    shown = set()
    omdb = SourceData("omdb", {"plot": None, "rated": "N/A", "genres_list": [], "imdb_rating": "8.3"}, shown)

    assert (omdb["plot"], omdb.get("rated"), omdb.get("genres_list"), omdb.get("missing")) == (None, "N/A", [], None)
    assert shown == set()
    assert omdb["imdb_rating"] == "8.3" and shown == {"omdb"}


def test_credits_keep_one_order():
    assert credit_line({"mdblist", "tmdb", "tvdb", "omdb"}) == " • IMDb via OMDb • TheTVDB • TMDb • MDBList"
    assert credit_line(set()) == ""


@pytest.mark.parametrize("metadata, expected", [
    ({"omdb": OMDB_RATED, "tmdb": TMDB}, "Home • IMDb via OMDb • TMDb"),
    ({"mdblist": {"tomatoes": {"score": 56, "value": 56, "url": None}}}, "Home • MDBList"),
    ({}, "Home"),
])
async def test_a_post_credits_the_services_whose_details_it_shows(metadata, expected):
    assert await footer(notifier(), film(), metadata) == expected


async def test_an_episode_showing_nothing_from_omdb_does_not_credit_it():
    assert await footer(notifier(), episode(), {"omdb": OMDB_EMPTY}) == "Home"


async def test_a_compact_post_credits_omdb_for_the_imdb_rating_it_shows():
    compact = TemplatesConfig(directory=str(TEMPLATES), new_item_template="new_item-compact.j2")

    assert await footer(notifier(templates_config=compact), film(), {"omdb": OMDB_RATED}) == "Home • IMDb via OMDb"


@pytest.mark.parametrize("entries, expected", [
    ([(film(), {"omdb": OMDB_RATED}), (episode(), {"omdb": OMDB_EMPTY})], "Home • IMDb via OMDb"),
    ([(episode("pilot"), {"omdb": OMDB_EMPTY}), (episode("finale"), {"omdb": OMDB_EMPTY})], "Home"),
])
def test_a_grouped_post_credits_what_any_of_its_items_shows(entries, expected):
    pending = [PendingNotification(action="new_item", item=item, metadata=metadata) for item, metadata in entries]

    post = notifier().render_group("event", "new_item", pending)

    assert post["embeds"][0]["footer"]["text"] == expected


async def test_a_template_that_fails_leaves_no_credit_behind(tmp_path):
    shutil.copy(TEMPLATES / "new_item.j2", tmp_path)
    (tmp_path / "custom.j2").write_text('{"embeds": [{"title": "{{ item.tvdb.overview }}{{ missing() }}"}]}',
                                        encoding="utf-8")
    custom = TemplatesConfig(directory=str(tmp_path), new_item_template="custom.j2")
    made = notifier(tmp_path, custom)

    assert await footer(made, film(), {"tvdb": {"overview": "Thieves and the detective after them."},
                                       "omdb": OMDB_RATED}) == "Home • IMDb via OMDb"
