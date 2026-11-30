"""WebDatabaseManager's notification statistics, read back from the hourly rows it writes."""
import sqlite3


def hour_rows(web_db):
    with sqlite3.connect(web_db.db_path) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute("SELECT * FROM notification_stats")]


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
