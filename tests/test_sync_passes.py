"""The library sync runs a changes pass every few minutes and a full check once a day. A changes pass reads only the
items Jellyfin saved since the last complete pass began and marks nothing deleted; only a complete pass moves that
point, and only a complete full pass marks the stored items Jellyfin no longer has."""
import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from jellynouncer.database_models import DatabaseItem
from jellynouncer.jellyfin_api import ALL_ITEM_FIELDS, LIBRARY_KINDS, JellyfinAPI
from jellynouncer.sync_schedule import CHANGES, FULL, next_sync_pass

ZONE = timezone(timedelta(hours=-5))
MORNING = datetime(2026, 12, 1, 9, 0, tzinfo=ZONE)


def due(now=MORNING, changes_since=MORNING - timedelta(hours=1), last_full_check=MORNING - timedelta(hours=6),
        last_pass_ended=MORNING - timedelta(minutes=3), interval=10, hour=3):
    return next_sync_pass(now, changes_since, last_full_check, last_pass_ended, interval, hour)


def test_a_full_pass_runs_first_when_no_pass_has_completed():
    assert due(changes_since=None, last_full_check=None) == FULL


def test_the_full_check_runs_once_a_day_from_its_hour():
    yesterday = MORNING - timedelta(days=1)
    assert due(last_full_check=yesterday) == FULL
    assert due(now=MORNING.replace(hour=2), last_full_check=yesterday) is None
    assert due(last_full_check=MORNING.replace(hour=4)) is None


def test_a_full_check_that_ran_today_in_another_zone_counts_for_today():
    assert due(last_full_check=MORNING.replace(hour=4).astimezone(timezone.utc)) is None


def test_a_changes_pass_runs_after_a_start_and_then_every_interval():
    assert due(last_pass_ended=None) == CHANGES
    assert due(last_pass_ended=MORNING - timedelta(minutes=10)) == CHANGES
    assert due(last_pass_ended=MORNING - timedelta(minutes=9)) is None


def stream_api(responses):
    """A JellyfinAPI whose user_items returns or raises each of responses in turn and records every request."""
    api = JellyfinAPI.__new__(JellyfinAPI)
    api.logger = logging.getLogger("test.jellyfin")
    api.requests = []

    def user_items(params):
        api.requests.append(params)
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    async def connected():
        return True

    api.client = SimpleNamespace(jellyfin=SimpleNamespace(user_items=user_items))
    api.is_connected = connected
    return api


async def read_all(api, **options):
    return [batch async for batch in api.get_items_stream(batch_size=2, **options)]


async def test_a_changes_stream_asks_for_the_items_saved_since_then():
    api = stream_api([{"Items": [{"Id": "a"}], "TotalRecordCount": 1}])

    batches = await read_all(api, changed_since=datetime(2026, 12, 1, 4, 30, tzinfo=ZONE))

    assert batches == [([{"Id": "a"}], 1)]
    assert api.requests[0]["MinDateLastSaved"] == "2026-12-01T09:30:00Z"


async def test_a_full_stream_asks_for_every_item():
    api = stream_api([{"Items": [], "TotalRecordCount": 0}])

    await read_all(api)

    assert "MinDateLastSaved" not in api.requests[0]
    assert api.requests[0]["IncludeItemTypes"] == LIBRARY_KINDS


async def test_a_full_stream_reads_each_item_light_with_its_etag_and_a_changes_stream_reads_it_whole():
    api = stream_api([{"Items": [], "TotalRecordCount": 0}, {"Items": [], "TotalRecordCount": 0}])

    await read_all(api)
    await read_all(api, changed_since=datetime(2026, 12, 1, 4, 30, tzinfo=ZONE))

    full, changes = (request["Fields"].split(",") for request in api.requests)
    assert "Etag" in full and "MediaStreams" in full and "People" not in full
    assert changes == ALL_ITEM_FIELDS.split(",")


async def test_items_are_read_whole_a_hundred_to_a_request():
    api = stream_api([{"Items": [{"Id": str(n)} for n in range(100)]}, {"Items": [{"Id": "100"}]}])

    found = await api.get_items_whole([str(n) for n in range(101)])

    assert len(found) == 101
    assert [len(request["Ids"].split(",")) for request in api.requests] == [100, 1]
    assert all(request["Fields"] == ALL_ITEM_FIELDS for request in api.requests)


def listing_api(ids, most=2):
    """A JellyfinAPI whose library listing holds ids in that order and answers at most `most` of them a request,
    whatever the Limit, as a server that caps its pages does; it records every request."""
    api = JellyfinAPI.__new__(JellyfinAPI)
    api.requests = []

    def user_items(params):
        api.requests.append(params)
        start = params["StartIndex"]
        return {"Items": [{"Id": item_id} for item_id in ids[start:start + min(params["Limit"], most)]]}

    api.client = SimpleNamespace(jellyfin=SimpleNamespace(user_items=user_items))
    return api


async def test_the_ids_still_listed_are_found_by_reading_the_full_pass_listing_again_to_its_end():
    api = listing_api(["a", "b", "c", "d", "e"])

    listed = await api.get_listed_ids(["b", "e", "gone"], page_size=3)

    assert listed == {"b", "e"}
    assert [request["StartIndex"] for request in api.requests] == [0, 2, 4, 5]
    assert all(request["IncludeItemTypes"] == LIBRARY_KINDS and request["Recursive"]
               and request["EnableTotalRecordCount"] is False and "Fields" not in request
               for request in api.requests)


async def test_the_listing_ends_once_every_id_is_found_and_an_answer_without_items_raises():
    api = listing_api(["a", "b", "c"])

    assert await api.get_listed_ids(["a"], page_size=2) == {"a"}
    assert len(api.requests) == 1

    api.client.jellyfin.user_items = lambda params: None
    with pytest.raises(ConnectionError):
        await api.get_listed_ids(["a"])


async def test_a_stream_that_cannot_start_raises_instead_of_ending_empty():
    api = stream_api([ConnectionError("refused")])
    with pytest.raises(ConnectionError):
        await read_all(api)

    async def disconnected():
        return False

    api.is_connected = disconnected
    with pytest.raises(ConnectionError):
        await read_all(api)


async def test_a_stream_skips_a_later_batch_that_fails():
    api = stream_api([{"Items": [{"Id": "a"}, {"Id": "b"}], "TotalRecordCount": 4}, ValueError("timeout")])

    batches = await read_all(api)

    assert [len(items) for items, _total in batches] == [2]


async def test_an_item_the_sync_reads_is_stored_with_its_file():
    film = "/movies/Heat (1995)/Heat (1995) - 2160p.mkv"
    item = {"Id": "h1", "Name": "Heat", "Type": "Movie", "ProductionYear": 1995, "Path": film,
            "MediaSources": [{"Path": film, "Size": 1}]}
    api = stream_api([])

    def user_items(params):
        """Answers as Jellyfin does: an item's Path comes only when the request's Fields ask for it."""
        api.requests.append(params)
        fields = params.get("Fields", "").split(",")
        return {"Items": [{key: value for key, value in item.items() if key != "Path" or "Path" in fields}],
                "TotalRecordCount": 1}

    api.client = SimpleNamespace(jellyfin=SimpleNamespace(user_items=user_items))

    [([read], _total)] = await read_all(api)
    stored = await api.convert_to_database_item(read)

    assert stored.file_path == film


def deleted_ids(db):
    with closing(sqlite3.connect(db.db_path)) as conn:
        return sorted(row[0] for row in conn.execute("SELECT item_id FROM media_items WHERE deleted_at IS NOT NULL"))


def deleted_at(db, item_id):
    with closing(sqlite3.connect(db.db_path)) as conn:
        return conn.execute("SELECT deleted_at FROM media_items WHERE item_id = ?", (item_id,)).fetchone()[0]


@pytest.fixture
def library(service):
    """Gives the service a Jellyfin whose stream yields the given batches (or raises the given error) and records the
    changed_since of each pass, and stores two items the stream does not include."""
    passes = []

    def serve(batches, total=None, error=None):
        async def stream(changed_since=None):
            passes.append(changed_since)
            if error:
                raise error
            for batch in batches:
                yield [{"Id": item_id, "Name": item_id} for item_id in batch], total or sum(map(len, batches))

        async def connected():
            return True

        async def convert(item_data):
            return DatabaseItem(item_id=item_data["Id"], name=item_data["Name"], item_type="Movie", video_height=1080)

        service.jellyfin.get_items_stream = stream
        service.jellyfin.is_connected = connected
        service._convert_item_safe = convert

    return SimpleNamespace(serve=serve, passes=passes)


@pytest.fixture
async def stored(service):
    for item_id in ("old1", "old2"):
        await service.db.save_item(DatabaseItem(item_id=item_id, name=item_id, item_type="Movie", video_height=1080))


async def test_a_changes_pass_reads_from_the_mark_stores_and_marks_nothing_deleted(service, library, stored):
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    library.serve([["new1"]])

    result = await service.sync_jellyfin_library(background=True, changed_since=since)
    changes_since, last_full_check = await service.db.sync_marks()

    assert library.passes == [since]
    assert result["status"] == "success"
    assert deleted_ids(service.db) == []
    assert changes_since > since and last_full_check is None


async def test_a_changes_pass_with_nothing_changed_still_moves_the_mark(service, library, stored):
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    library.serve([])

    result = await service.sync_jellyfin_library(background=True, changed_since=since)

    assert result["status"] == "success"
    assert (await service.db.sync_marks())[0] > since


async def test_a_failed_pass_leaves_the_mark(service, library, stored):
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    library.serve([["new1"]])
    await service.sync_jellyfin_library(background=True, changed_since=since)
    mark = (await service.db.sync_marks())[0]
    library.serve([], error=ConnectionError("Jellyfin went away"))

    result = await service.sync_jellyfin_library(background=True, changed_since=mark)

    assert result["status"] == "error"
    assert (await service.db.sync_marks())[0] == mark


async def test_a_complete_full_pass_marks_what_it_did_not_see_and_records_the_full_check(service, library, stored):
    library.serve([["old1", "new1"]])
    service.jellyfin.gone = {"old2"}

    await service.sync_jellyfin_library(background=True)
    changes_since, last_full_check = await service.db.sync_marks()

    assert deleted_ids(service.db) == ["old2"]
    assert changes_since is not None and last_full_check == changes_since


async def test_a_stored_item_the_pass_missed_is_kept_and_one_marked_deleted_earlier_is_restored(service, library,
                                                                                                 stored):
    await service.db.save_item(DatabaseItem(item_id="old3", name="old3", item_type="Movie", video_height=1080))
    await service.db.mark_deleted("old3", datetime.now(timezone.utc) - timedelta(days=1))
    library.serve([["old1", "new1"]])

    await service.sync_jellyfin_library(background=True)

    assert deleted_ids(service.db) == []
    assert {"old2", "old3"} <= set(service.jellyfin.whole_reads)


async def test_a_stored_item_jellyfin_has_but_does_not_list_is_marked_deleted(service, library, stored):
    await service.db.save_item(DatabaseItem(item_id="old3", name="old3", item_type="Movie", video_height=1080))
    await service.db.mark_deleted("old3", datetime.now(timezone.utc) - timedelta(days=1))
    marked_earlier = deleted_at(service.db, "old3")
    library.serve([["old1", "new1"]])
    service.jellyfin.unlisted = {"old2", "old3"}

    await service.sync_jellyfin_library(background=True)

    assert deleted_ids(service.db) == ["old2", "old3"]
    assert deleted_at(service.db, "old3") == marked_earlier
    assert not {"old2", "old3"} & set(service.jellyfin.whole_reads)


async def test_a_full_pass_that_skipped_a_batch_marks_nothing_and_leaves_the_marks(service, library, stored):
    library.serve([["old1", "new1"]], total=4)

    await service.sync_jellyfin_library(background=True)

    assert deleted_ids(service.db) == []
    assert await service.db.sync_marks() == (None, None)
