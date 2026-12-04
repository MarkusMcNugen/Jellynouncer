"""WebDatabaseManager's notification statistics, read back from the hourly rows it writes."""
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from jellynouncer.web_database import WebDatabaseManager, content_counter

# How notification_stats names the UTC hour a row counts
HOUR_BUCKET = "%Y-%m-%d %H:00"


def hour_rows(web_db):
    with web_db._connect() as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute("SELECT * FROM notification_stats ORDER BY id")]


@pytest.mark.parametrize("item_type,counter", [("Audio", "music"), ("MusicAlbum", "music"), ("MusicVideo", "music"),
                                               ("AudioBook", None), ("Book", None)])
def test_music_counts_songs_albums_and_music_videos_but_no_books(item_type, counter):
    assert content_counter(item_type) == counter


async def test_record_webhook_event_counts_every_item_type(web_db):
    for item_type in ("Movie", "Series", "Season", "Episode", "Audio"):
        await web_db.record_webhook_event("webhook_received", item_type)

    rows = hour_rows(web_db)

    assert len(rows) == 1
    row = rows[0]
    assert row["webhooks_received"] == 5
    assert (row["movies"], row["series"], row["seasons"], row["episodes"], row["music"]) == (1, 1, 1, 1, 1)


async def test_record_webhook_event_counts_notifications_by_channel(web_db):
    await web_db.record_webhook_event("notification_sent", "Movie", channel="movies")
    await web_db.record_webhook_event("notification_sent", "Episode", channel="tv")
    await web_db.record_webhook_event("notification_sent", "Audio", channel="music")
    await web_db.record_webhook_event("notification_sent", "Book")

    row = hour_rows(web_db)[0]

    assert row["notifications_sent"] == 4
    assert (row["sent_to_movies"], row["sent_to_tv"], row["sent_to_music"], row["sent_to_default"]) == (1, 1, 1, 1)


async def test_sent_notifications_are_counted_under_their_webhook_name(web_db):
    for name in ("movies", "tv", "default", "movies", "anime"):
        await web_db.record_notification_event("new", "Movie", True, name)

    [row] = hour_rows(web_db)

    assert row["notifications_sent"] == 5
    assert (row["sent_to_movies"], row["sent_to_tv"], row["sent_to_music"], row["sent_to_default"]) == (2, 1, 0, 2)


async def test_an_item_is_counted_under_its_type_once_whatever_its_events(web_db):
    for event in ("webhook_received", "metadata_only", "webhook_processed"):
        await web_db.record_webhook_event(event, "Episode")
    await web_db.record_notification_event("upgraded", "Episode", True, "tv")

    [row] = hour_rows(web_db)

    assert row["episodes"] == 1


async def test_events_are_counted_in_their_utc_hour(web_db):
    before = datetime.now(timezone.utc).strftime(HOUR_BUCKET)
    await web_db.record_webhook_event("webhook_received", "Movie")
    after = datetime.now(timezone.utc).strftime(HOUR_BUCKET)

    [row] = hour_rows(web_db)

    assert row["hour_bucket"] in (before, after)


async def test_an_hour_has_one_row(web_db):
    await web_db.record_webhook_event("webhook_received", "Movie")
    [row] = hour_rows(web_db)

    with pytest.raises(sqlite3.IntegrityError), web_db._connect() as conn:
        conn.execute("INSERT INTO notification_stats (hour_bucket) VALUES (?)", (row["hour_bucket"],))


async def test_opening_the_database_keeps_the_first_row_of_each_hour(tmp_path):
    path = tmp_path / "web.db"
    earlier = WebDatabaseManager(path)
    await earlier.initialize()
    with earlier._connect() as conn:
        conn.execute("DROP INDEX idx_notification_stats_hour_unique")
        conn.executemany("INSERT INTO notification_stats (hour_bucket, webhooks_received) VALUES (?, ?)",
                         [("2026-11-30 14:00", 3), ("2026-11-30 15:00", 2), ("2026-11-30 14:00", 1)])

    reopened = WebDatabaseManager(path)
    await reopened.initialize()

    assert [(row["hour_bucket"], row["webhooks_received"]) for row in hour_rows(reopened)] == [
        ("2026-11-30 14:00", 3), ("2026-11-30 15:00", 2)]


async def test_hourly_stats_cover_the_last_utc_hours_with_their_offset(web_db):
    current_hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    with web_db._connect() as conn:
        conn.executemany("INSERT INTO notification_stats (hour_bucket, webhooks_received) VALUES (?, ?)",
                         [((current_hour - timedelta(hours=back)).strftime(HOUR_BUCKET), count)
                          for back, count in ((0, 1), (23, 2), (24, 4), (-2, 8))])

    stats = await web_db.get_notification_stats(hours=24)

    assert [datetime.fromisoformat(entry["hour"]) for entry in stats["hourly"]] == [
        current_hour - timedelta(hours=back) for back in range(24)]
    assert (stats["hourly"][0]["webhooks_received"], stats["hourly"][23]["webhooks_received"]) == (1, 2)
    assert stats["totals"]["total_webhooks_received"] == 3
