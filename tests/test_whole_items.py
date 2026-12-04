"""Every field Jellyfin has for an item reaches templates: an item made from Jellyfin's data carries it whole, with its
common fields under lowercase names. The library sync stores each item whole, and a full pass reads an item whole
again only when its stored copy is missing or out of date, so an item Jellyfin no longer has is still described in
full."""
import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from jellynouncer.config_models import DatabaseConfig, NotificationsConfig
from jellynouncer.database_manager import DatabaseManager
from jellynouncer.database_models import DatabaseItem, unpack_item
from jellynouncer.jellyfin_api import JellyfinAPI, common_fields
from jellynouncer.media_models import MediaItem
from jellynouncer.webhook_models import WebhookPayload

HEAT = {
    "Id": "h1", "Name": "Heat", "Type": "Movie", "Etag": "e1", "ProductionYear": 1995,
    "OriginalTitle": "Heat", "OriginalLanguage": "en", "CommunityRating": 7.9, "CriticRating": 88,
    "Taglines": ["A Los Angeles Crime Saga"], "ProductionLocations": ["United States of America"],
    "ExternalUrls": [{"Name": "IMDb", "Url": "https://www.imdb.com/title/tt0113277"}],
    "RemoteTrailers": [{"Url": "https://example.com/heat-trailer", "Name": "Trailer"}],
    "People": [{"Name": "Al Pacino", "Role": "Vincent Hanna", "Type": "Actor"},
               {"Name": "Michael Mann", "Type": "Director"}],
    "ProviderIds": {"Imdb": "tt0113277", "Tmdb": "949"}, "Container": "mkv", "IsHD": True,
    "Path": "/movies/Heat (1995)/Heat (1995).mkv",
    "MediaStreams": [{"Type": "Video", "Height": 2160, "Width": 3840, "Codec": "hevc"}],
}


def converter():
    """A JellyfinAPI that converts item data, on a server named Home."""
    api = JellyfinAPI.__new__(JellyfinAPI)
    api.logger = logging.getLogger("test.jellyfin")
    api.config = SimpleNamespace(server_url="http://jellyfin:8096")

    async def system_info():
        return {"Id": "s1", "ServerName": "Home", "Version": "10.11.0"}

    api.get_system_info = system_info
    return api


async def test_an_item_made_from_jellyfins_data_carries_it_whole_with_its_common_fields():
    item = await converter().convert_to_media_item(HEAT)

    assert item.jellyfin == HEAT
    assert (item.original_title, item.original_language, item.community_rating, item.critic_rating) == \
           ("Heat", "en", 7.9, 88)
    assert item.tagline == "A Los Angeles Crime Saga" and item.taglines == ["A Los Angeles Crime Saga"]
    assert [person["Name"] for person in item.people] == ["Al Pacino", "Michael Mann"]
    assert item.provider_ids == {"Imdb": "tt0113277", "Tmdb": "949"}
    assert (item.remote_trailers[0]["Name"], item.external_urls[0]["Name"]) == ("Trailer", "IMDb")
    assert (item.container, item.is_hd, item.production_locations) == ("mkv", True, ["United States of America"])


def whole(item_id, name, etag, **fields):
    item = DatabaseItem(item_id=item_id, name=name, item_type="Movie", **fields)
    item.hold_whole_item({"Id": item_id, "Name": name, "Etag": etag})
    return item


async def test_a_whole_copy_is_stored_and_kept_when_the_item_is_saved_again_without_one(database):
    item = DatabaseItem(item_id="h1", name="Heat", item_type="Movie")
    item.hold_whole_item(HEAT)
    await database.save_item(item)

    await database.save_item(DatabaseItem(item_id="h1", name="Heat", item_type="Movie", video_height=2160))
    await database.save_items_batch([DatabaseItem(item_id="h1", name="Heat", item_type="Movie", video_height=1080)])
    stored = await database.get_item("h1")

    assert unpack_item(stored.jellyfin_item) == HEAT and stored.video_height == 1080
    assert await database.stored_whole_etags(["h1", "gone"]) == {"h1": "e1"}


async def test_a_database_made_before_the_whole_copy_gets_its_columns(tmp_path):
    db = DatabaseManager(DatabaseConfig(path=str(tmp_path / "older.db")))
    await db.initialize()
    with closing(sqlite3.connect(db.db_path)) as conn:
        conn.execute("ALTER TABLE media_items DROP COLUMN jellyfin_item")
        conn.execute("ALTER TABLE media_items DROP COLUMN jellyfin_etag")
        conn.commit()

    await db.initialize()

    assert await db.save_item(whole("h1", "Heat", "e1"))
    assert unpack_item((await db.get_item("h1")).jellyfin_item)["Etag"] == "e1"


def serve(service, batch):
    """The service's Jellyfin streams batch as one batch of a sync pass, and each item converts to a DatabaseItem."""
    async def stream(changed_since=None):
        yield batch, len(batch)

    async def connected():
        return True

    async def convert(item_data):
        return DatabaseItem(item_id=item_data["Id"], name=item_data["Name"], item_type="Movie")

    service.jellyfin.get_items_stream = stream
    service.jellyfin.is_connected = connected
    service._convert_item_safe = convert


async def stored_copy(service, item_id):
    return unpack_item((await service.db.get_item(item_id)).jellyfin_item)


async def test_a_full_pass_reads_whole_only_the_items_whose_stored_copy_is_missing_or_out_of_date(service):
    await service.db.save_item(whole("same", "same", "e1"))
    await service.db.save_item(whole("changed", "changed", "e1"))
    await service.db.save_item(DatabaseItem(item_id="light", name="light", item_type="Movie"))
    read = [("same", "e1"), ("changed", "e2"), ("light", "e3"), ("new", "e4")]
    for item_id, etag in read[1:]:
        service.jellyfin.whole[item_id] = {"Id": item_id, "Name": item_id, "Etag": etag, "Overview": item_id + " whole"}
    serve(service, [{"Id": item_id, "Name": item_id, "Etag": etag} for item_id, etag in read])

    await service.sync_jellyfin_library(background=True)

    assert service.jellyfin.whole_reads == ["changed", "light", "new"]
    assert await stored_copy(service, "same") == {"Id": "same", "Name": "same", "Etag": "e1"}
    assert [(await stored_copy(service, item_id))["Overview"] for item_id in ("changed", "light", "new")] == \
           ["changed whole", "light whole", "new whole"]


async def test_a_changes_pass_stores_each_item_whole_as_it_read_it(service):
    read = {"Id": "h1", "Name": "Heat", "Etag": "e1", "Overview": "A Los Angeles crime saga"}
    serve(service, [read])

    await service.sync_jellyfin_library(background=True, changed_since=datetime.now(timezone.utc) - timedelta(hours=1))

    assert service.jellyfin.whole_reads == []
    assert await stored_copy(service, "h1") == read


async def test_a_deleted_item_is_announced_with_every_field_of_its_stored_whole_copy(service, tmp_path):
    service.config = SimpleNamespace(notifications=NotificationsConfig(deletion_wait_minutes=0),
                                     database=DatabaseConfig(path=str(tmp_path / "items.db")))
    stored = DatabaseItem(item_id="h1", name="Heat", item_type="Movie", year=1995)
    stored.hold_whole_item(HEAT)
    await service.db.save_item(stored)

    await service.record_lasting_deletion(WebhookPayload(ItemId="h1", Name="Heat", ItemType="Movie",
                                                         NotificationType="ItemDeleted"))

    [announced] = service.discord.items
    assert announced.jellyfin == HEAT
    assert (announced.original_title, announced.taglines) == ("Heat", ["A Los Angeles Crime Saga"])


async def test_an_upgrade_posts_the_item_as_converted_stores_it_whole_and_logs_no_error(service, caplog):
    await service.db.save_item(DatabaseItem(item_id="h1", name="Heat", item_type="Movie", video_height=1080))
    upgraded = MediaItem(item_id="h1", name="Heat", item_type="Movie", video_height=2160, jellyfin=HEAT,
                         **common_fields(HEAT))
    service.jellyfin.add(upgraded)

    with caplog.at_level(logging.ERROR):
        result = await service.process_webhook(WebhookPayload(ItemId="h1", Name="Heat", ItemType="Movie",
                                                              NotificationType="ItemAdded"))

    assert result["action"] == "upgraded_item", result
    assert service.discord.items == [upgraded]
    assert [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR] == []
    assert await stored_copy(service, "h1") == HEAT
