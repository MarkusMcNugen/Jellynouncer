"""Notification history rows are listed while recent and removed once older than the retention period."""
from datetime import datetime, timedelta


async def test_a_recorded_notification_is_listed_as_recent(web_db):
    await web_db.add_notification_to_history(item_id="item-1", item_name="Arrival", item_type="Movie",
                                             event_type="new", status="sent")

    recent = await web_db.get_recent_notifications(limit=10, hours=1)

    assert [(notification["id"], notification["event"]) for notification in recent] == [("item-1", "new")]


async def test_cleanup_removes_only_history_older_than_the_retention_period(web_db):
    await web_db.add_notification_to_history(item_id="recent", item_name="Recent", item_type="Movie",
                                             event_type="new", status="sent")
    eight_days_ago = (datetime.now() - timedelta(days=8)).isoformat(" ")
    with web_db._connect() as conn:
        conn.execute("INSERT INTO notification_history (item_id, item_name, event_type, status, timestamp) "
                     "VALUES ('old', 'Old', 'new', 'sent', ?)", (eight_days_ago,))

    await web_db.cleanup_old_notifications(days=7)

    with web_db._connect() as conn:
        remaining = [row[0] for row in conn.execute("SELECT item_id FROM notification_history")]
    assert remaining == ["recent"]
