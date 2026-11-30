"""Jellyfin server statistics keep one snapshot, the newest, in each database; snapshots stored before are removed
when the web database opens."""
import sqlite3

from jellynouncer.web_database import WebDatabaseManager


def snapshots(db_path):
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute("SELECT total_items FROM jellyfin_stats ORDER BY id").fetchall()
    conn.close()
    return [row[0] for row in rows]


async def test_the_web_database_keeps_the_newest_snapshot(web_db):
    for total in (10, 20, 30):
        await web_db.save_jellyfin_stats({"server_name": "Jellyfin", "total_items": total})

    assert snapshots(web_db.db_path) == [30]
    assert (await web_db.get_latest_jellyfin_stats())["total_items"] == 30


async def test_snapshots_stored_before_are_removed_when_the_web_database_opens(tmp_path):
    path = tmp_path / "web.db"
    await WebDatabaseManager(path).initialize()
    with sqlite3.connect(path) as conn:
        conn.executemany("INSERT INTO jellyfin_stats (total_items, timestamp) VALUES (?, ?)",
                         [(total, f"2026-11-0{total}T00:00:00+00:00") for total in (1, 2, 3)])
    conn.close()

    await WebDatabaseManager(path).initialize()

    assert snapshots(path) == [3]


async def test_the_main_database_keeps_the_newest_snapshot(database):
    for total in (10, 20):
        await database.save_jellyfin_stats({"server_name": "Jellyfin", "total_items": total})

    assert snapshots(database.db_path) == [20]
