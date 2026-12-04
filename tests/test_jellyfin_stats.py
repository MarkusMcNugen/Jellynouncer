"""Jellyfin's item total in the server statistics is the total of the listing a full pass reads, and each view is
counted with the same kinds; the statistics keep one snapshot, the newest, in each database, and snapshots stored
before are removed when the web database opens. Neither database's statistics hold a system_info column, and a
database that has one loses it when it opens."""
import logging
import sqlite3
from types import SimpleNamespace

from jellynouncer.config_models import DatabaseConfig
from jellynouncer.database_manager import DatabaseManager
from jellynouncer.jellyfin_api import LIBRARY_KINDS, JellyfinAPI
from jellynouncer.web_database import WebDatabaseManager


def snapshots(db_path):
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute("SELECT total_items FROM jellyfin_stats ORDER BY id").fetchall()
    conn.close()
    return [row[0] for row in rows]


def statistics_columns(db_path):
    with sqlite3.connect(db_path) as conn:
        names = [row[1] for row in conn.execute("PRAGMA table_info(jellyfin_stats)")]
    conn.close()
    return names


def add_system_info_column(db_path):
    if "system_info" not in statistics_columns(db_path):
        with sqlite3.connect(db_path) as conn:
            conn.execute("ALTER TABLE jellyfin_stats ADD COLUMN system_info TEXT")
        conn.close()


async def test_a_web_database_with_a_system_info_column_loses_it_and_keeps_its_snapshot(tmp_path):
    path = tmp_path / "web.db"
    await WebDatabaseManager(path).initialize()
    add_system_info_column(path)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO jellyfin_stats (total_items, system_info) VALUES (7, '{}')")
    conn.close()

    web_db = WebDatabaseManager(path)
    await web_db.initialize()

    assert "system_info" not in statistics_columns(path)
    assert "system_info" not in await web_db.get_latest_jellyfin_stats()
    assert snapshots(path) == [7]


async def test_a_main_database_with_a_system_info_column_loses_it_and_stores_its_next_snapshot(tmp_path):
    config = DatabaseConfig(path=str(tmp_path / "jellynouncer.db"))
    first = DatabaseManager(config)
    await first.initialize()
    await first.close()
    add_system_info_column(config.path)

    database = DatabaseManager(config)
    await database.initialize()
    await database.save_jellyfin_stats({"server_name": "Jellyfin", "total_items": 7})

    assert "system_info" not in statistics_columns(config.path)
    assert snapshots(config.path) == [7]


async def test_the_item_total_is_the_full_pass_listing_total_and_each_view_counts_the_same_kinds():
    """Answers as a server whose Playlists view holds an episode its Shows library also has."""
    api = JellyfinAPI.__new__(JellyfinAPI)
    api.logger = logging.getLogger("test.jellyfin")
    requests = []
    views = {"shows": 10, "playlists": 1}

    def user_items(params):
        requests.append(params)
        if "ParentId" in params:
            return {"TotalRecordCount": views[params["ParentId"]]}
        return {"TotalRecordCount": 10 if params["IncludeItemTypes"] == LIBRARY_KINDS else 0}

    async def no_system_info():
        return None

    api.get_system_info = no_system_info
    api.client = SimpleNamespace(jellyfin=SimpleNamespace(
        user_items=user_items, get_users=lambda: [], get_plugins=lambda: [],
        get_views=lambda: {"Items": [{"Name": "Shows", "Id": "shows", "CollectionType": "tvshows"},
                                     {"Name": "Playlists", "Id": "playlists", "CollectionType": "playlists"}]}))

    stats = await api.get_server_stats()

    assert stats["total_items"] == 10
    assert stats["library_stats"]["Playlists"]["item_count"] == 1
    assert all(request["IncludeItemTypes"] == LIBRARY_KINDS for request in requests if "ParentId" in request)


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
