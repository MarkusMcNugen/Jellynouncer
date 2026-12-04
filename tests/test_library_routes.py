"""A library's route sends its items to the webhook it names, or announces nothing for none; a library without a
route, or a route to a webhook that is off, leaves its items to their kind. An item learns its library from its file's
folder, or from its ancestors in Jellyfin when no folder places it, before it is announced, and an item its library
keeps quiet leaves no history. The Configuration page lists
Jellyfin's libraries by id, name and kind."""
import logging
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from jellynouncer import web_api
from jellynouncer.discord_services import DiscordNotifier
from jellynouncer.library_routing import NO_ANNOUNCEMENTS
from jellynouncer.media_models import MediaItem
from jellynouncer.webhook_models import WebhookPayload


def webhook(url, enabled=True):
    return SimpleNamespace(url=url, enabled=enabled, forum_tag_ids=[])


def notifier(routes):
    discord = DiscordNotifier.__new__(DiscordNotifier)
    discord.logger = logging.getLogger("test.discord")
    discord.config = SimpleNamespace(library_routes=routes, webhooks={
        "default": webhook("https://d/general"), "movies": webhook("https://d/movies"),
        "tv": webhook("https://d/tv"), "music": webhook("https://d/music", enabled=False)})
    return discord


def test_a_library_route_wins_over_the_kind_and_none_announces_nothing():
    discord = notifier({"anime": "tv", "trash": NO_ANNOUNCEMENTS, "songs": "music"})

    assert discord._route("Movie", "anime") == ("tv", "https://d/tv")
    assert discord._route("Movie", "trash") == (NO_ANNOUNCEMENTS, None)
    assert discord._route("Movie", "other") == ("movies", "https://d/movies")
    assert discord._route("Movie", None) == ("movies", "https://d/movies")
    assert discord._route("Movie", "songs") == ("movies", "https://d/movies")


async def test_an_item_learns_its_library_from_its_folder(service):
    service.jellyfin.libraries = [{"id": "k", "name": "Movies - Kids", "kind": "movies", "locations": ["/media/kids"]}]
    item = MediaItem(item_id="u1", name="Up", item_type="Movie", file_path="/media/kids/Up (2009)/Up.mkv")

    await service._place_in_library(item)

    assert (item.library_id, item.library_name) == ("k", "Movies - Kids")


async def test_an_item_in_a_library_added_since_the_list_was_read_reads_it_again_at_most_once_a_minute(service):
    service.jellyfin.libraries = [{"id": "n", "name": "New", "kind": "movies", "locations": ["/media/new"]}]
    fresh = MediaItem(item_id="n1", name="Heat", item_type="Movie", file_path="/media/new/Heat.mkv")
    older = MediaItem(item_id="n2", name="Ronin", item_type="Movie", file_path="/media/new/Ronin.mkv")

    service._library_cache = (time.time() - 10, [])
    await service._place_in_library(fresh)
    service._library_cache = (time.time() - 120, [])
    await service._place_in_library(older)

    assert (fresh.library_id, older.library_id) == (None, "n")


async def test_an_item_without_a_file_finds_its_library_among_its_ancestors(service):
    service.jellyfin.libraries = [
        {"id": "k", "name": "Shows (Kids)", "kind": "tvshows", "locations": ["/data/tvshows/Kids Television"]},
        {"id": "t", "name": "Shows", "kind": "tvshows", "locations": ["/data/tvshows/Television"]}]
    service.jellyfin.ancestors = {"s1": ["series-1", "k", "root"]}
    season = MediaItem(item_id="s1", name="Season 2", item_type="Season")
    artist = MediaItem(item_id="a1", name="Queen", item_type="MusicArtist", file_path="/config/metadata/artists/Queen")

    await service._place_in_library(season)
    await service._place_in_library(artist)

    assert (season.library_id, season.library_name) == ("k", "Shows (Kids)")
    assert (artist.library_id, artist.library_name) == (None, None)


async def test_an_item_its_library_keeps_quiet_leaves_no_history_and_counts_as_filtered(service, web_db):
    service.jellyfin.add(MediaItem(item_id="q1", name="Up", item_type="Movie", file_path="/media/kids/Up.mkv"))

    async def quiet(item, action, changes=None, metadata=None):
        return {"success": False, "skipped": True, "error": "Its library is set to not announce",
                "webhook_url": None, "webhook_name": None}

    service.discord.send_notification = quiet
    await service.process_webhook(WebhookPayload(ItemId="q1", Name="Up", ItemType="Movie",
                                                 NotificationType="ItemAdded"))

    assert await web_db.get_recent_notifications(limit=10, hours=1) == []
    with web_db._connect() as conn:
        counts = conn.execute("SELECT SUM(library_items_filtered), SUM(notifications_failed), SUM(notifications_sent), "
                              "SUM(new_items) FROM notification_stats").fetchone()
    assert tuple(counts) == (1, 0, 0, 0)


class LibrariesJellyfin:
    """Returns Jellyfin's libraries as JellyfinAPI.get_libraries does, or raises the failure reading them"""

    def __init__(self, libraries=None, failure=None):
        self.libraries, self.failure = libraries, failure

    async def get_libraries(self):
        if self.failure:
            raise self.failure
        return self.libraries


async def test_the_configuration_page_lists_jellyfins_libraries_without_their_folders(monkeypatch):
    monkeypatch.setattr(web_api.web_service, "jellyfin", LibrariesJellyfin([
        {"id": "k", "name": "Movies - Kids", "kind": "movies", "locations": ["/media/kids"]},
        {"id": "c", "name": "Collections", "kind": "boxsets", "locations": []}]))

    listed = await web_api.get_jellyfin_libraries(current_user=None)

    assert listed == {"libraries": [{"id": "k", "name": "Movies - Kids", "kind": "movies"},
                                    {"id": "c", "name": "Collections", "kind": "boxsets"}]}


async def test_libraries_that_cannot_be_read_are_reported_as_such(monkeypatch):
    monkeypatch.setattr(web_api.web_service, "jellyfin", LibrariesJellyfin(failure=ConnectionError("refused")))
    with pytest.raises(HTTPException) as unreadable:
        await web_api.get_jellyfin_libraries(current_user=None)

    monkeypatch.setattr(web_api.web_service, "jellyfin", None)
    with pytest.raises(HTTPException) as unconnected:
        await web_api.get_jellyfin_libraries(current_user=None)

    assert (unreadable.value.status_code, unreadable.value.detail) == (502, "Jellyfin's libraries could not be read")
    assert (unconnected.value.status_code, unconnected.value.detail) == (503, "Jellyfin is not connected")
