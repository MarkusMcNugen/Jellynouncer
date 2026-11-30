"""Notification history rows are listed while recent and removed once older than the retention period."""
from datetime import datetime, timedelta, timezone

from jellynouncer.web_database import WebDatabaseManager


async def test_a_notification_is_recorded_in_utc_with_its_offset(web_db):
    await web_db.add_notification_to_history(item_id="item-1", item_name="Arrival", item_type="Movie",
                                             event_type="new", status="sent")

    [notification] = await web_db.get_recent_notifications(limit=10, hours=1)

    recorded = datetime.fromisoformat(notification["timestamp"])
    assert recorded.utcoffset() == timedelta(0)
    assert abs(datetime.now(timezone.utc) - recorded) < timedelta(minutes=1)


async def test_a_stored_webhook_url_is_removed_when_the_database_opens(tmp_path):
    path = tmp_path / "web.db"
    earlier = WebDatabaseManager(path)
    await earlier.initialize()
    with earlier._connect() as conn:
        conn.execute("INSERT INTO notification_history (item_id, item_name, event_type, status, discord_webhook, "
                     "timestamp) VALUES ('a', 'A', 'new', 'sent', 'https://discord.com/api/webhooks/1/token', ?)",
                     (datetime.now(timezone.utc).isoformat(),))

    reopened = WebDatabaseManager(path)
    await reopened.initialize()

    [notification] = await reopened.get_recent_notifications(limit=10, hours=1)
    assert notification["discord_webhook"] is None


async def test_sent_notifications_are_counted_under_their_webhook_name(web_db):
    for name in ("movies", "tv", "default", "movies"):
        await web_db.add_notification_to_history(item_id=name, item_name=name, item_type="Movie",
                                                 event_type="new", status="sent", discord_webhook=name)

    with web_db._connect() as conn:
        counts = conn.execute("SELECT SUM(sent_to_movies), SUM(sent_to_tv), SUM(sent_to_default) "
                              "FROM notification_stats").fetchone()
    assert counts == (2, 1, 1)


async def test_a_local_time_row_is_converted_to_utc_when_the_database_opens(tmp_path):
    path = tmp_path / "web.db"
    earlier = WebDatabaseManager(path)
    await earlier.initialize()
    local = datetime.now().replace(microsecond=0) - timedelta(minutes=5)
    with earlier._connect() as conn:
        conn.execute("INSERT INTO notification_history (item_id, item_name, event_type, status, timestamp) "
                     "VALUES ('local', 'Local', 'new', 'sent', ?)", (local.isoformat(" "),))

    reopened = WebDatabaseManager(path)
    await reopened.initialize()

    [notification] = await reopened.get_recent_notifications(limit=10, hours=1)
    assert datetime.fromisoformat(notification["timestamp"]) == local.astimezone(timezone.utc)


async def test_a_recorded_notification_is_listed_as_recent(web_db):
    await web_db.add_notification_to_history(item_id="item-1", item_name="Arrival", item_type="Movie",
                                             event_type="new", status="sent")

    recent = await web_db.get_recent_notifications(limit=10, hours=1)

    assert [(notification["id"], notification["event"]) for notification in recent] == [("item-1", "new")]


async def test_cleanup_removes_only_history_older_than_the_retention_period(web_db):
    await web_db.add_notification_to_history(item_id="recent", item_name="Recent", item_type="Movie",
                                             event_type="new", status="sent")
    eight_days_ago = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    with web_db._connect() as conn:
        conn.execute("INSERT INTO notification_history (item_id, item_name, event_type, status, timestamp) "
                     "VALUES ('old', 'Old', 'new', 'sent', ?)", (eight_days_ago,))

    await web_db.cleanup_old_notifications(days=7)

    with web_db._connect() as conn:
        remaining = [row[0] for row in conn.execute("SELECT item_id FROM notification_history")]
    assert remaining == ["recent"]
