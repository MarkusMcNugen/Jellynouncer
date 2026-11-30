"""DatabaseManager reads back what it stores, waits for another writer's lock instead of failing, and writes only
the rows of a batch that changed."""
import asyncio
import sqlite3

from jellynouncer.database_models import DatabaseItem


def movie(item_id="m1", height=2160):
    return DatabaseItem(item_id=item_id, name="Heat", item_type="Movie", year=1995, video_height=height,
                        video_codec="hevc", subtitle_count=2, subtitle_languages=["eng", "fre"],
                        subtitle_formats=["srt"])


async def test_get_item_returns_the_stored_item(database):
    stored = movie()
    assert await database.save_item(stored)

    loaded = await database.get_item("m1")

    assert loaded is not None
    assert (loaded.name, loaded.video_height, loaded.video_codec) == ("Heat", 2160, "hevc")
    assert loaded.subtitle_languages == ["eng", "fre"]
    assert loaded.subtitle_formats == ["srt"]
    assert loaded.content_hash == stored.content_hash


async def test_get_item_returns_none_for_an_unknown_id(database):
    assert await database.get_item("missing") is None


async def test_get_items_by_type_returns_stored_items(database):
    await database.save_item(movie("m1"))
    await database.save_item(movie("m2", height=1080))

    loaded = await database.get_items_by_type("Movie")

    assert sorted(item.item_id for item in loaded) == ["m1", "m2"]


def stored_timestamp(database, item_id):
    with sqlite3.connect(database.db_path) as conn:
        timestamp = conn.execute("SELECT timestamp_created FROM media_items WHERE item_id = ?", (item_id,)).fetchone()
    conn.close()
    return timestamp[0]


async def test_every_connection_waits_thirty_seconds_for_another_writers_lock(database):
    async with database._connect() as first, database._connect() as second:
        timeouts = [(await (await db.execute("PRAGMA busy_timeout")).fetchone())[0] for db in (first, second)]

    assert timeouts == [30000, 30000]


async def test_a_save_waits_for_another_writers_lock(database):
    holder = sqlite3.connect(database.db_path)
    holder.execute("BEGIN IMMEDIATE")
    asyncio.get_running_loop().call_later(0.5, holder.commit)

    try:
        assert await database.save_item(movie())
    finally:
        holder.close()

    assert (await database.get_item("m1")).name == "Heat"


async def test_a_save_that_keeps_the_timestamp_keeps_the_stored_one(database):
    await database.save_item(movie())
    first = stored_timestamp(database, "m1")

    assert await database.save_item(movie(height=1080), update_timestamp=False)

    assert stored_timestamp(database, "m1") == first
    assert (await database.get_item("m1")).video_height == 1080


async def test_a_batch_writes_only_changed_and_new_items_and_counts_each_once(database):
    await database.save_items_batch([movie("m1"), movie("m2")])

    result = await database.save_items_batch([movie("m1"), movie("m2", height=1080), movie("m3")])

    assert {key: result[key] for key in ("successful", "failed", "new", "updated")} == {
        "successful": 3, "failed": 0, "new": 1, "updated": 1}
    assert [(await database.get_item(item_id)).video_height for item_id in ("m1", "m2", "m3")] == [2160, 1080, 2160]


def test_from_dict_ignores_columns_the_model_does_not_define():
    row = {"item_id": "m1", "name": "Heat", "item_type": "Movie", "genres": '["Crime"]', "tv_shows": 0,
           "content_hash": "abc", "timestamp_created": "2026-01-01T00:00:00+00:00"}

    item = DatabaseItem.from_dict(row)

    assert (item.item_id, item.content_hash, item.timestamp_created) == ("m1", "abc", "2026-01-01T00:00:00+00:00")
