"""DatabaseManager reads back what it stores."""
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


def test_from_dict_ignores_columns_the_model_does_not_define():
    row = {"item_id": "m1", "name": "Heat", "item_type": "Movie", "genres": '["Crime"]', "tv_shows": 0,
           "content_hash": "abc", "timestamp_created": "2026-01-01T00:00:00+00:00"}

    item = DatabaseItem.from_dict(row)

    assert (item.item_id, item.content_hash, item.timestamp_created) == ("m1", "abc", "2026-01-01T00:00:00+00:00")
