#!/usr/bin/env python3
"""
Jellynouncer Database Manager

This module handles all SQLite database operations including table creation,
item storage/retrieval, and maintenance tasks. It provides an async-first interface
for database operations with comprehensive error handling and performance optimizations.

The DatabaseManager class encapsulates all database logic, providing a clean interface
for other service components while handling the complexities of SQLite configuration,
connection management, and data serialization.

Classes:
    DatabaseManager: Enhanced SQLite database manager with WAL mode and error handling

Author: Mark Newton
Project: Jellynouncer
License: MIT
"""

import os
import json
import logging
import sqlite3
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from dataclasses import asdict
from typing import Dict, Any, AsyncIterator, Awaitable, Callable, Iterable, Optional, List, Tuple, TypeVar

import aiosqlite

from .config_models import DatabaseConfig
from .database_models import DatabaseItem
from .utils import get_logger

# DatabaseItem fields stored in media_items as JSON text.
JSON_LIST_FIELDS = ("subtitle_languages", "subtitle_formats")

# Settings SQLite keeps per connection, applied to every connection: a writer waits up to 30 s for another's lock
# instead of failing at once, and WAL commits sync at checkpoints only
CONNECTION_PRAGMAS = ("PRAGMA busy_timeout=30000", "PRAGMA synchronous=NORMAL", "PRAGMA temp_store=memory",
                      "PRAGMA mmap_size=268435456")

# How long a write that webhooks and deletions rely on keeps being tried while another connection holds the write
# lock; each try first waits out the connection's busy timeout
LOCKED_WRITE_LIMIT_SECONDS = 600

WriteResult = TypeVar("WriteResult")


def database_locked(error: sqlite3.OperationalError) -> bool:
    """Whether error is SQLite's busy error, any of its extended codes included: another connection held the write
    lock past this one's busy timeout."""
    return error.sqlite_errorcode & 0xFF == sqlite3.SQLITE_BUSY


def media_row(item: DatabaseItem, stored: Optional[Dict[str, Any]], update_timestamp: bool) -> Dict[str, Any]:
    """The media_items row for an item: its fields with the JSON list fields serialized; timestamp_created set to now
    when update_timestamp is True, else kept from the stored row when there is one; and, when the item carries no
    whole copy, the stored row's whole copy and its Etag, so a sync pass that read the item light leaves them."""
    row = asdict(item)
    for field_name in JSON_LIST_FIELDS:
        if row.get(field_name) is not None:
            row[field_name] = json.dumps(row[field_name])
    if update_timestamp:
        row["timestamp_created"] = datetime.now(timezone.utc).isoformat()
    elif stored and stored.get("timestamp_created"):
        row["timestamp_created"] = stored["timestamp_created"]
    if row["jellyfin_item"] is None and stored and stored.get("jellyfin_item") is not None:
        row["jellyfin_item"], row["jellyfin_etag"] = stored["jellyfin_item"], stored.get("jellyfin_etag")
    return row


def upsert_sql(row: Dict[str, Any]) -> str:
    return f"INSERT OR REPLACE INTO media_items ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})"


def _decode_json_list(value: Optional[str]) -> Optional[List[str]]:
    """Returns the list stored as JSON text, None for an empty column, and [] for text that is not JSON."""
    if not value:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return []


class DatabaseManager:
    """
    Enhanced SQLite database manager with WAL mode and comprehensive error handling.

    This class manages all database operations for the Jellynouncer service,
    including table creation, item storage/retrieval, and maintenance tasks.
    It provides an async-first interface optimized for concurrent webhook processing.

    **Understanding Async/Await for Beginners:**

    Async/await is Python's way of handling asynchronous operations - tasks that
    might take time to complete (like database operations) without blocking the
    entire program. Key concepts:

    - `async def`: Defines an asynchronous function that can be paused and resumed
    - `await`: Pauses execution until the awaited operation completes
    - Database operations are I/O-bound and benefit greatly from async handling
    - Multiple webhook requests can be processed concurrently

    **SQLite WAL Mode:**

    WAL (Write-Ahead Logging) is a SQLite feature that improves concurrent access:
    - Allows multiple readers while a writer is active
    - Better performance for applications with mixed read/write workloads
    - Reduces lock contention during webhook processing
    - Automatic checkpointing maintains database consistency

    **Key Features:**
    - WAL (Write-Ahead Logging) mode for better concurrent access
    - Batch operations for improved performance
    - Content hash-based change detection
    - Automatic database maintenance (VACUUM, ANALYZE)
    - Comprehensive error handling and logging
    - JSON serialization for complex data types
    - Connection pooling through aiosqlite

    **Table Schema:**
    The media_items table stores comprehensive metadata with the following structure:
    - Primary key: item_id (TEXT)
    - Core fields: name, item_type, year, etc.
    - Technical specs: video_height, video_codec, audio_channels, etc.
    - JSON fields: genres, studios, tags, artists (stored as JSON strings)
    - Timestamps: date_created, date_modified, timestamp
    - Content tracking: content_hash, file_path, file_size

    Attributes:
        config (DatabaseConfig): Database configuration settings
        logger (logging.Logger): Logger instance for database operations
        db_path (str): Full path to SQLite database file
        wal_mode (bool): Whether WAL mode is enabled

    Example:
        ```python
        # Initialize database manager
        db_config = DatabaseConfig(path="/data/jellynouncer.db", wal_mode=True)
        db_manager = DatabaseManager(db_config, logger)

        # Initialize database (creates tables, enables WAL mode)
        await db_manager.initialize()

        # Save a media item
        item = DatabaseItem(
            item_id="abc123",
            name="The Matrix",
            item_type="Movie",
            video_height=1080,
            video_codec="h264"
        )
        success = await db_manager.save_item(item)

        # Retrieve item later
        retrieved = await db_manager.get_item("abc123")
        if retrieved:
            logger.info(f"Found: {retrieved.name} ({retrieved.video_height}p)")

        # Batch operations for efficiency
        items = [item1, item2, item3]
        results = await db_manager.save_items_batch(items)
        ```

    Note:
        WAL mode creates additional files (.wal, .shm) alongside the main database.
        These are automatically managed by SQLite and improve concurrent performance.
        The class handles all WAL-specific configuration and maintenance automatically.
    """

    def __init__(self, config: DatabaseConfig):
        """
        Initialize database manager with configuration and logging.

        Sets up the database manager with the provided configuration, ensuring
        the parent directory exists and initializing tracking variables.

        Args:
            config (DatabaseConfig): Database configuration with path and WAL settings

        Note:
            This constructor only sets up the initial state. Actual database
            initialization (creating tables, enabling WAL) happens in the
            async initialize() method.
        """
        self.config = config
        self.logger = get_logger("jellynouncer.database")
        self.db_path = config.path
        self.wal_mode = config.wal_mode

        # Ensure the parent directory exists for the database file
        database_dir = os.path.dirname(self.db_path)
        if database_dir:  # Only create if there's actually a directory path
            os.makedirs(database_dir, exist_ok=True)
            self.logger.debug(f"Ensured database directory exists: {database_dir}")

    @asynccontextmanager
    async def _connect(self) -> AsyncIterator[aiosqlite.Connection]:
        """A connection to the database with CONNECTION_PRAGMAS applied, closed when the block ends. Each pragma's
        cursor is closed, so no statement is left in progress: VACUUM refuses to run while one is."""
        async with aiosqlite.connect(self.db_path) as db:
            for pragma in CONNECTION_PRAGMAS:
                async with db.execute(pragma):
                    pass
            yield db

    async def _write_until_unlocked(self, what: str, write: Callable[[], Awaitable[WriteResult]]) -> WriteResult:
        """Runs write, a write that webhooks and deletions rely on, and runs it again each time the database stays
        locked past the connection's busy timeout, with a warning naming what, until LOCKED_WRITE_LIMIT_SECONDS have
        passed. Returns what write returns; any other error, or a lock still held at the limit, is raised."""
        started = time.monotonic()
        while True:
            try:
                return await write()
            except sqlite3.OperationalError as error:
                waited = time.monotonic() - started
                if not database_locked(error) or waited >= LOCKED_WRITE_LIMIT_SECONDS:
                    raise
                self.logger.warning(f"The database stayed locked for {waited:.0f} s while {what}; trying again")

    async def initialize(self) -> None:
        """
        Initialize database tables and configure SQLite settings.

        This method sets up the database schema and configures SQLite for
        optimal performance and reliability. It handles WAL mode activation,
        table creation, and initial performance optimizations.

        **Async Database Operations:**
        Database operations are async because they involve file I/O which can
        block the program. Using async/await allows other webhook requests to
        be processed while waiting for database operations to complete.

        **Complete Schema Design:**
        The media_items table now includes ALL fields from the MediaItem dataclass
        to ensure complete webhook field synchronization. This prevents data loss
        and ensures all webhook template variables are available.

        **Schema Categories:**
        - Core identification: item_id, name, item_type, year, overview
        - Server information: server_id, server_name, server_version, server_url
        - Video specifications: Complete video stream metadata (codec, resolution, etc.)
        - Audio specifications: Complete audio stream metadata (codec, channels, etc.)
        - Subtitle information: Complete subtitle/caption metadata
        - TV series hierarchy: Series, season, episode organization with padded numbers
        - Provider IDs: External database identifiers (IMDb, TMDb, TVDb, TVDb slug)
        - Runtime information: Duration in various formats
        - Metadata: Ratings, genres, studios, tags, descriptions
        - Music fields: Album, artist, music-specific metadata
        - Photo fields: Image dimensions and metadata
        - File system: Paths, sizes, library information
        - Timestamps: Creation, modification, and tracking timestamps
        - Internal tracking: Content hashes, change detection

        **Configuration Steps:**
        1. Enable WAL mode for concurrent access
        2. Set performance optimization PRAGMAs
        3. Create the complete media_items table with ALL MediaItem fields
        4. Create indexes for query performance
        5. Create sync tracking table
        6. Log initialization status

        Raises:
            Exception: If database initialization fails

        Note:
            This method should be called once during application startup.
            Multiple calls are safe but unnecessary.
        """
        try:
            self.logger.info("Initializing database manager with complete webhook field schema...")

            async with self._connect() as db:
                # Enable WAL mode for better concurrent access
                if self.wal_mode:
                    await db.execute("PRAGMA journal_mode=WAL")
                    self.logger.debug("WAL mode enabled for concurrent access")

                # Set performance optimization PRAGMAs
                await db.execute("PRAGMA synchronous=NORMAL")
                await db.execute("PRAGMA temp_store=memory")
                await db.execute("PRAGMA mmap_size=268435456")
                await db.execute("PRAGMA cache_size=-256000")  # Increased to 256MB for better performance
                await db.execute("PRAGMA busy_timeout=30000")
                await db.execute("PRAGMA page_size=8192")  # Larger pages for better performance
                await db.execute("PRAGMA journal_size_limit=67108864")  # 64MB journal limit
                await db.execute("PRAGMA wal_autocheckpoint=10000")  # Less frequent checkpoints

                # Create the slim media_items table with only DatabaseItem fields
                # This stores only fields needed for change detection, reducing database size by ~70%
                await db.execute("""
                    CREATE TABLE IF NOT EXISTS media_items (
                        -- =============================================================================
                        -- CORE IDENTIFICATION (Required Fields)
                        -- =============================================================================
                        item_id                   TEXT PRIMARY KEY,          -- Unique Jellyfin identifier
                        name                      TEXT NOT NULL,             -- Display name of the item
                        item_type                 TEXT NOT NULL,             -- Media type (Movie, Episode, Series, etc.)

                        -- =============================================================================
                        -- TV SERIES DATA
                        -- =============================================================================
                        series_name               TEXT,                      -- TV series name (for episodes)
                        series_id                 TEXT,                      -- Parent series ID
                        season_number             INTEGER,                   -- Season number for TV episodes
                        episode_number            INTEGER,                   -- Episode number for TV episodes
                        year                      INTEGER,                   -- Release/air year

                        -- =============================================================================
                        -- VIDEO SPECIFICATIONS (for change detection)
                        -- =============================================================================
                        video_height              INTEGER,                   -- Resolution height in pixels
                        video_width               INTEGER,                   -- Resolution width in pixels
                        video_codec               TEXT,                      -- Video codec (h264, hevc, av1, etc.)
                        video_profile             TEXT,                      -- Codec profile
                        video_range               TEXT,                      -- Video range (SDR, HDR10, Dolby Vision, etc.)
                        video_framerate           REAL,                      -- Frames per second
                        video_bitrate             INTEGER,                   -- Video bitrate
                        video_bitdepth            INTEGER,                   -- Color bit depth

                        -- =============================================================================
                        -- AUDIO SPECIFICATIONS (for change detection)
                        -- =============================================================================
                        audio_codec               TEXT,                      -- Audio codec
                        audio_channels            INTEGER,                   -- Number of audio channels
                        audio_language            TEXT,                      -- Primary audio language
                        audio_bitrate             INTEGER,                   -- Audio bitrate
                        audio_samplerate          INTEGER,                   -- Sample rate in Hz

                        -- =============================================================================
                        -- SUBTITLE INFORMATION (for change detection)
                        -- =============================================================================
                        subtitle_count            INTEGER,                   -- Total number of subtitle tracks
                        subtitle_languages        TEXT,                      -- JSON array of available languages
                        subtitle_formats          TEXT,                      -- JSON array of subtitle formats

                        -- =============================================================================
                        -- FILE INFORMATION
                        -- =============================================================================
                        file_path                 TEXT,                      -- File system path (for rename detection)
                        file_size                 INTEGER,                   -- File size in bytes
                        library_name              TEXT,                      -- Jellyfin library name

                        -- =============================================================================
                        -- WHOLE ITEM (every field Jellyfin returned, compressed JSON, and its Etag)
                        -- =============================================================================
                        jellyfin_item             BLOB,
                        jellyfin_etag             TEXT,

                        -- =============================================================================
                        -- INTERNAL TRACKING
                        -- =============================================================================
                        content_hash              TEXT NOT NULL,             -- Blake2b hash for change detection
                        timestamp_created         TEXT NOT NULL              -- When this record was created
                    );
                """)

                # =============================================================================
                # INDEXES FOR PERFORMANCE OPTIMIZATION
                # =============================================================================
                # Create indexes for optimal query performance on DatabaseItem fields only
                await db.execute("CREATE INDEX IF NOT EXISTS idx_item_type ON media_items(item_type)")
                await db.execute("CREATE INDEX IF NOT EXISTS idx_series_name ON media_items(series_name)")
                await db.execute("CREATE INDEX IF NOT EXISTS idx_content_hash ON media_items(content_hash)")
                await db.execute("CREATE INDEX IF NOT EXISTS idx_series_id ON media_items(series_id)")
                await db.execute("CREATE INDEX IF NOT EXISTS idx_video_height ON media_items(video_height)")
                await db.execute("CREATE INDEX IF NOT EXISTS idx_video_codec ON media_items(video_codec)")
                await db.execute("CREATE INDEX IF NOT EXISTS idx_audio_codec ON media_items(audio_codec)")
                await db.execute("CREATE INDEX IF NOT EXISTS idx_year ON media_items(year)")
                await db.execute("CREATE INDEX IF NOT EXISTS idx_timestamp_created ON media_items(timestamp_created)")
                await db.execute(
                    "CREATE INDEX IF NOT EXISTS idx_season_episode ON media_items(series_name, season_number, episode_number)")
                await db.execute(
                    "CREATE INDEX IF NOT EXISTS idx_video_specs ON media_items(video_height, video_codec, video_range)")
                await db.execute(
                    "CREATE INDEX IF NOT EXISTS idx_audio_specs ON media_items(audio_codec, audio_channels)")

                # An item Jellyfin no longer has keeps its row, marked with when it went, for
                # database.deleted_item_retention_days; a database made before the column gets it here
                columns = {row[1] for row in await (await db.execute("PRAGMA table_info(media_items)")).fetchall()}
                if "deleted_at" not in columns:
                    await db.execute("ALTER TABLE media_items ADD COLUMN deleted_at TEXT")
                await db.execute("CREATE INDEX IF NOT EXISTS idx_deleted_at ON media_items(deleted_at)")
                # Each item's whole copy as Jellyfin returned it, and its Etag; the next full sync fills them for
                # the items a database made before these columns holds
                for column, kind in (("jellyfin_item", "BLOB"), ("jellyfin_etag", "TEXT")):
                    if column not in columns:
                        await db.execute(f"ALTER TABLE media_items ADD COLUMN {column} {kind}")

                # Deletions waiting to be announced: the webhook each came in, and when the item went
                await db.execute("""
                    CREATE TABLE IF NOT EXISTS deletion_announcements (
                        item_id TEXT PRIMARY KEY,
                        payload TEXT NOT NULL,
                        deleted_at TEXT NOT NULL
                    )
                """)

                # Create sync status tracking table for monitoring library synchronization
                await db.execute("""
                                 CREATE TABLE IF NOT EXISTS sync_status
                                 (
                                     id
                                     INTEGER
                                     PRIMARY
                                     KEY,
                                     last_sync_time
                                     TEXT,    -- Last successful sync timestamp
                                     sync_type
                                     TEXT,    -- Type of sync (initial, background, manual)
                                     items_processed
                                     INTEGER, -- Number of items processed in sync
                                     timestamp
                                     TEXT
                                     DEFAULT
                                     CURRENT_TIMESTAMP
                                 )
                                 """)
                # Where the next changes pass reads from (when the last complete pass began) and when the last
                # complete full check began; a database made before these columns gets them here
                sync_columns = {row[1] for row in await (await db.execute("PRAGMA table_info(sync_status)")).fetchall()}
                for column in ("changes_since", "last_full_check"):
                    if column not in sync_columns:
                        await db.execute(f"ALTER TABLE sync_status ADD COLUMN {column} TEXT")

                # The library sync in progress: one row while a sync runs, read by the web interface's overview
                await db.execute("""
                    CREATE TABLE IF NOT EXISTS sync_progress (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        sync_type TEXT,
                        started_at TEXT,
                        items_total INTEGER DEFAULT 0,
                        items_stored INTEGER DEFAULT 0,
                        updated_at TEXT
                    )
                """)

                # Create Jellyfin server stats table for dashboard metrics
                await db.execute("""
                    CREATE TABLE IF NOT EXISTS jellyfin_stats (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        server_name TEXT,
                        server_version TEXT,
                        server_id TEXT,
                        server_status TEXT DEFAULT 'unknown',
                        total_users INTEGER DEFAULT 0,
                        active_users INTEGER DEFAULT 0,
                        total_items INTEGER DEFAULT 0,
                        movie_count INTEGER DEFAULT 0,
                        series_count INTEGER DEFAULT 0,
                        episode_count INTEGER DEFAULT 0,
                        music_count INTEGER DEFAULT 0,
                        music_album_count INTEGER DEFAULT 0,
                        photo_count INTEGER DEFAULT 0,
                        book_count INTEGER DEFAULT 0,
                        total_size_gb REAL DEFAULT 0,
                        total_play_count INTEGER DEFAULT 0,
                        total_watch_time_minutes INTEGER DEFAULT 0,
                        library_stats TEXT,  -- JSON with per-library stats
                        plugin_stats TEXT,   -- JSON with plugin information
                        last_error TEXT,
                        last_check TIMESTAMP
                    )
                """)
                # jellyfin_stats has no system_info column; a database that has one loses it here
                stats_columns = {row[1] for row in await (await db.execute("PRAGMA table_info(jellyfin_stats)")).fetchall()}
                if "system_info" in stats_columns:
                    await db.execute("ALTER TABLE jellyfin_stats DROP COLUMN system_info")

                # Create index for quick lookups
                await db.execute("""
                    CREATE INDEX IF NOT EXISTS idx_jellyfin_stats_timestamp 
                    ON jellyfin_stats(timestamp DESC)
                """)

                # Create service state table for tracking maintenance operations
                await db.execute("""
                                 CREATE TABLE IF NOT EXISTS service_state
                                 (
                                     id
                                     INTEGER
                                     PRIMARY
                                     KEY
                                     DEFAULT
                                     1,
                                     vacuum_timestamp
                                     REAL, -- Unix timestamp of last VACUUM
                                     maintenance_timestamp
                                     REAL, -- Unix timestamp of last maintenance
                                     startup_timestamp
                                     REAL, -- Unix timestamp of last service startup
                                     created_at
                                     TEXT
                                     DEFAULT
                                     CURRENT_TIMESTAMP,
                                     updated_at
                                     TEXT
                                     DEFAULT
                                     CURRENT_TIMESTAMP
                                 )
                                 """)

                # Initialize with default values if empty
                await db.execute("""
                                 INSERT
                                 OR IGNORE INTO service_state (id, vacuum_timestamp, startup_timestamp) 
                    VALUES (1, ?, ?)
                                 """, (0.0, time.time()))

                await db.commit()
            self.logger.info("Database initialization completed successfully with slim DatabaseItem schema")
            self.logger.debug("Schema includes only essential fields for change detection - ~70% size reduction")

        except Exception as e:
            self.logger.error(f"Database initialization failed: {e}")
            raise

    async def save_item(self, item: DatabaseItem, update_timestamp: bool = True) -> bool:
        """
        Save or update a media item in the database. While another connection holds the write lock, the save is
        tried again for up to LOCKED_WRITE_LIMIT_SECONDS.

        This method handles both new item insertion and existing item updates
        using SQLite's INSERT OR REPLACE functionality. It automatically
        serializes complex data types like lists to JSON format.

        **Understanding UPSERT Operations:**
        UPSERT (UPDATE or INSERT) is a database operation that:
        - Inserts a new record if the primary key doesn't exist
        - Updates the existing record if the primary key already exists
        - Provides atomic operation for concurrent safety

        Args:
            item (DatabaseItem): Database item to save or update
            update_timestamp (bool): Whether to update timestamp_created (True for webhooks, False for syncs)

        Returns:
            bool: True if save was successful, False otherwise

        Example:
            ```python
            # Save a new movie
            movie = DatabaseItem(
                item_id="movie123",
                name="The Matrix",
                item_type="Movie",
                year=1999,
                video_height=1080
            )

            success = await db_manager.save_item(movie)
            if success:
                logger.info(f"Successfully saved {movie.name}")
            ```

        Note:
            This method handles JSON serialization automatically for
            list fields like genres, studios, tags, and artists.
        """
        async def write() -> None:
            async with self._connect() as db:
                db.row_factory = aiosqlite.Row
                cursor = await db.execute(
                    "SELECT timestamp_created, jellyfin_item, jellyfin_etag FROM media_items WHERE item_id = ?",
                    (item.item_id,))
                stored = await cursor.fetchone()
                row = media_row(item, dict(stored) if stored else None, update_timestamp)
                await db.execute(upsert_sql(row), list(row.values()))
                await db.commit()

        try:
            await self._write_until_unlocked(f"saving {item.name} ({item.item_id})", write)
            self.logger.debug(f"Successfully saved item: {item.name} ({item.item_id})")
            return True

        except Exception as e:
            self.logger.error(f"Failed to save item {item.item_id}: {e}")
            return False

    async def get_item(self, item_id: str) -> Optional[DatabaseItem]:
        """
        Retrieve a media item from the database by ID.

        This method fetches a single media item and handles JSON deserialization
        for complex fields. It returns None if the item is not found.

        Args:
            item_id (str): Unique identifier of the media item

        Returns:
            Optional[DatabaseItem]: DatabaseItem object if found, None otherwise

        Example:
            ```python
            # Retrieve an item by ID
            item = await db_manager.get_item("movie123")
            if item:
                logger.info(f"Found: {item.name} ({item.year})")
            else:
                logger.warning("Item not found")
            ```

        Note:
            This method automatically deserializes JSON fields back to
            Python lists for genres, studios, tags, and artists.
        """
        try:
            async with self._connect() as db:
                db.row_factory = aiosqlite.Row  # Enable column access by name

                cursor = await db.execute(
                    "SELECT * FROM media_items WHERE item_id = ?",
                    (item_id,)
                )
                row = await cursor.fetchone()
                if row:
                    # Convert row to dictionary
                    item_dict = dict(row)

                    for field in JSON_LIST_FIELDS:
                        item_dict[field] = _decode_json_list(item_dict.get(field))

                    # Remove content_hash from dict as it's already computed in DatabaseItem
                    if 'content_hash' in item_dict:
                        del item_dict['content_hash']
                    
                    self.logger.debug(f"Retrieved item: {item_dict['name']}")
                    return DatabaseItem.from_dict(item_dict)
                else:
                    self.logger.debug(f"Item not found: {item_id}")
                    return None

        except Exception as e:
            self.logger.error(f"Failed to retrieve item {item_id}: {e}")
            return None

    async def stored_whole_etags(self, item_ids: List[str]) -> Dict[str, Optional[str]]:
        """For each of item_ids that is stored, the Etag of its stored whole copy, or None when it has none; an id
        that is not stored is left out."""
        etags: Dict[str, Optional[str]] = {}
        async with self._connect() as db:
            for start in range(0, len(item_ids), 500):
                chunk = item_ids[start:start + 500]
                cursor = await db.execute(
                    "SELECT item_id, jellyfin_etag, jellyfin_item IS NOT NULL FROM media_items "
                    f"WHERE item_id IN ({','.join('?' * len(chunk))})", chunk)
                for item_id, etag, whole in await cursor.fetchall():
                    etags[item_id] = etag if whole else None
        return etags

    async def save_items_batch(self, items: List[DatabaseItem], update_timestamp: bool = False) -> Dict[str, int]:
        """
        Saves many media items, writing only the rows that differ from the stored ones. The stored rows are read
        and the new rows prepared before the write lock is taken, so another writer waits only for the writes.

        Args:
            items (List[DatabaseItem]): List of database items to save
            update_timestamp (bool): Whether to update timestamp_created (default False for syncs)

        Returns:
            Dict[str, int]: Statistics about the batch operation
            - 'successful': Items saved or already stored as they are
            - 'failed': Items that could not be prepared or written
            - 'total': Total number of items processed
            - 'new': Items written that were not stored before
            - 'updated': Stored items written because they changed

        Example:
            ```python
            # Batch save multiple items
            items = [movie1, movie2, tv_episode1, music_track1]
            results = await db_manager.save_items_batch(items)

            logger.info(f"Batch save: {results['successful']}/{results['total']} succeeded")
            logger.info(f"New: {results['new']}, Updated: {results['updated']}")
            ```

        Note:
            This method is significantly faster than calling save_item()
            multiple times for large batches due to transaction overhead reduction.
        """
        if not items:
            return {'successful': 0, 'failed': 0, 'total': 0, 'new': 0, 'updated': 0}

        try:
            async with self._connect() as db:
                db.row_factory = aiosqlite.Row
                stored: Dict[str, Dict[str, Any]] = {}
                item_ids = [item.item_id for item in items]
                for start in range(0, len(item_ids), 500):
                    chunk = item_ids[start:start + 500]
                    cursor = await db.execute(
                        f"SELECT * FROM media_items WHERE item_id IN ({','.join('?' * len(chunk))})", chunk)
                    stored.update({row["item_id"]: dict(row) for row in await cursor.fetchall()})

                # Rows are prepared before the write lock is taken; a row equal to the stored one is not written
                changed, failed = [], 0
                for item in items:
                    current = stored.get(item.item_id)
                    try:
                        row = media_row(item, current, update_timestamp)
                    except (TypeError, ValueError) as error:
                        self.logger.warning(f"Failed to prepare item {item.item_id}: {error}")
                        failed += 1
                        continue
                    if current is None or any(current.get(column) != value for column, value in row.items()):
                        changed.append(row)

                written = await self._write_rows(db, changed)
                failed += len(changed) - len(written)
        except sqlite3.Error as error:
            self.logger.error(f"Batch save failed: {error}")
            return {'successful': 0, 'failed': len(items), 'total': len(items), 'new': 0, 'updated': 0}

        new_items = sum(1 for row in written if row["item_id"] not in stored)
        self.logger.debug(f"Batch save: {len(written)} written ({new_items} new), "
                          f"{len(items) - failed - len(written)} unchanged, {failed} failed")
        return {'successful': len(items) - failed, 'failed': failed, 'total': len(items),
                'new': new_items, 'updated': len(written) - new_items}

    async def _write_rows(self, db: aiosqlite.Connection, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Writes media_items rows in one write transaction, or one at a time when that fails, and returns the rows
        written."""
        if not rows:
            return []
        sql = upsert_sql(rows[0])
        try:
            await db.execute("BEGIN IMMEDIATE")
            await db.executemany(sql, [list(row.values()) for row in rows])
            await db.commit()
            return rows
        except sqlite3.Error as error:
            await db.rollback()
            self.logger.warning(f"Batch write failed, writing the rows one at a time: {error}")
        written = []
        for row in rows:
            try:
                await db.execute(sql, list(row.values()))
                await db.commit()
                written.append(row)
            except sqlite3.Error as error:
                await db.rollback()
                self.logger.warning(f"Failed to save item {row['item_id']}: {error}")
        return written

    async def get_items_by_type(self, item_type: str, limit: Optional[int] = None) -> List[DatabaseItem]:
        """
        Retrieve all media items of a specific type.

        This method fetches items filtered by type (Movie, Episode, Audio, etc.)
        and handles JSON deserialization. It supports optional result limiting
        for performance with large datasets.

        Args:
            item_type (str): Type of media items to retrieve (Movie, Episode, Audio, etc.)
            limit (Optional[int]): Maximum number of items to return (None for all)

        Returns:
            List[DatabaseItem]: List of matching database items, sorted by timestamp (newest first)

        Example:
            ```python
            # Get all movies
            movies = await db_manager.get_items_by_type("Movie")
            logger.info(f"Found {len(movies)} movies")

            # Get last 10 episodes
            recent_episodes = await db_manager.get_items_by_type("Episode", limit=10)
            ```

        Note:
            Results are ordered by timestamp in descending order (newest first)
            for consistent behavior across different query types.
        """
        try:
            async with self._connect() as db:
                db.row_factory = aiosqlite.Row

                # Build query with optional limit
                sql = "SELECT * FROM media_items WHERE item_type = ? ORDER BY timestamp_created DESC"
                params = (item_type,)

                if limit:
                    sql += " LIMIT ?"
                    params = (item_type, limit)

                cursor = await db.execute(sql, params)
                rows = await cursor.fetchall()

                items = []
                for row in rows:
                    item_dict = dict(row)

                    for field in JSON_LIST_FIELDS:
                        item_dict[field] = _decode_json_list(item_dict.get(field))

                    # Remove content_hash from dict as it's already computed in DatabaseItem
                    if 'content_hash' in item_dict:
                        del item_dict['content_hash']
                    
                    items.append(DatabaseItem.from_dict(item_dict))
                return items

        except Exception as e:
            self.logger.error(f"Failed to query items by type {item_type}: {e}")
            return []

    async def delete_item(self, item_id: str) -> bool:
        """
        Delete a media item from the database. While another connection holds the write lock, the deletion is tried
        again for up to LOCKED_WRITE_LIMIT_SECONDS.

        This method removes an item completely from the database. Use with caution
        as this operation cannot be undone.

        Args:
            item_id (str): Unique identifier of item to delete

        Returns:
            bool: True if deletion was successful, False otherwise

        Example:
            ```python
            # Remove an item that's no longer in Jellyfin
            success = await db_manager.delete_item("old_item_id")
            if success:
                logger.info("Item deleted successfully")
            ```
        """
        async def write() -> int:
            async with self._connect() as db:
                cursor = await db.execute("DELETE FROM media_items WHERE item_id = ?", (item_id,))
                await db.commit()
                return cursor.rowcount

        try:
            deleted_count = await self._write_until_unlocked(f"deleting {item_id}", write)
            if deleted_count > 0:
                self.logger.debug(f"Deleted item: {item_id}")
                return True
            else:
                self.logger.warning(f"Item not found for deletion: {item_id}")
                return False

        except Exception as e:
            self.logger.error(f"Failed to delete item {item_id}: {e}")
            return False

    async def get_stats(self) -> Dict[str, Any]:
        """
        Get database statistics for monitoring and diagnostics.

        This method provides insights into database health, performance, and content
        distribution. Useful for monitoring and troubleshooting.

        Returns:
            Dict[str, Any]: Database statistics including counts, sizes, and health metrics

        Example:
            ```python
            stats = await db_manager.get_stats()
            logger.info(f"Total items: {stats['total_items']}")
            logger.info(f"Database size: {stats['db_size_mb']:.1f} MB")
            logger.info(f"Movies: {stats['item_counts']['Movie']}")
            ```
        """
        try:
            async with self._connect() as db:
                db.row_factory = aiosqlite.Row

                stats = {}

                # The items Jellyfin has now; deleted items kept for their retention period are not counted
                cursor = await db.execute("SELECT COUNT(*) as count FROM media_items WHERE deleted_at IS NULL")
                row = await cursor.fetchone()
                stats['total_items'] = row['count'] if row else 0

                # Get item counts by type
                cursor = await db.execute("""
                                          SELECT item_type, COUNT(*) as count
                                          FROM media_items
                                          WHERE deleted_at IS NULL
                                          GROUP BY item_type
                                          ORDER BY count DESC
                                          """)
                rows = await cursor.fetchall()
                stats['item_counts'] = {row['item_type']: row['count'] for row in rows}

                # Get database file size
                if os.path.exists(self.db_path):
                    db_size_bytes = os.path.getsize(self.db_path)
                    stats['db_size_mb'] = db_size_bytes / (1024 * 1024)
                else:
                    stats['db_size_mb'] = 0

                # Get WAL mode status
                cursor = await db.execute("PRAGMA journal_mode")
                row = await cursor.fetchone()
                stats['wal_mode'] = row[0].upper() == 'WAL' if row else False

                # Get recent activity (items added in last 24 hours)
                cursor = await db.execute("""
                                          SELECT COUNT(*) as count
                                          FROM media_items
                                          WHERE deleted_at IS NULL
                                            AND datetime(timestamp_created) > datetime('now', '-1 day')
                                          """)
                row = await cursor.fetchone()
                stats['recent_additions'] = row['count'] if row else 0

                # Get sync status information
                cursor = await db.execute("""
                                          SELECT last_sync_time, sync_type, timestamp, last_full_check
                                          FROM sync_status
                                          WHERE id = 1
                                          """)
                row = await cursor.fetchone()
                if row:
                    stats['last_sync_time'] = row['last_sync_time']
                    stats['sync_type'] = row['sync_type']
                    stats['sync_timestamp'] = row['timestamp']
                    stats['last_full_check'] = row['last_full_check']
                else:
                    stats['last_sync_time'] = None
                    stats['sync_type'] = None
                    stats['sync_timestamp'] = None
                    stats['last_full_check'] = None

                cursor = await db.execute("""
                    SELECT sync_type, started_at, items_total, items_stored, updated_at
                    FROM sync_progress
                    WHERE id = 1
                """)
                row = await cursor.fetchone()
                stats['sync_progress'] = dict(row) if row else None
                return stats

        except Exception as e:
            self.logger.error(f"Failed to get database stats: {e}")
            return {}

    async def get_recent_changes(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get the most recently added or modified items from the database.

        This method retrieves items ordered by their creation timestamp, useful for
        showing recent activity in dashboards or monitoring interfaces.

        Args:
            limit: Maximum number of items to return (default: 10)

        Returns:
            List[Dict[str, Any]]: List of recent items with their details

        Example:
            ```python
            recent = await db_manager.get_recent_changes(limit=5)
            for item in recent:
                logger.info(f"Recent: {item['name']} ({item['item_type']})")
            ```
        """
        try:
            async with self._connect() as db:
                db.row_factory = aiosqlite.Row

                # Get recent items ordered by timestamp
                cursor = await db.execute("""
                    SELECT 
                        item_id as id,
                        name,
                        item_type as media_type,
                        timestamp_created as last_updated,
                        'added' as last_event
                    FROM media_items
                    ORDER BY timestamp_created DESC
                    LIMIT ?
                """, (limit,))
                
                rows = await cursor.fetchall()
                recent_items = [dict(row) for row in rows]
                return recent_items

        except Exception as e:
            self.logger.error(f"Failed to get recent changes: {e}")
            return []

    async def record_sync_pass(self, kind: str, started_at: datetime, complete: bool) -> None:
        """Records a library sync pass of kind 'full' or 'changes' that began at started_at: it ended now. A complete
        pass also moves the point the next changes pass reads from to started_at, and a complete full pass records
        started_at as the last full check. An incomplete pass moves neither, so the next pass reads its window
        again."""
        ended_at = datetime.now(timezone.utc).isoformat()
        async with self._connect() as db:
            await db.execute("""
                INSERT INTO sync_status (id, last_sync_time, sync_type, timestamp) VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET last_sync_time = excluded.last_sync_time,
                                              sync_type = excluded.sync_type, timestamp = excluded.timestamp
            """, (ended_at, kind, ended_at))
            if complete:
                await db.execute("UPDATE sync_status SET changes_since = ? WHERE id = 1", (started_at.isoformat(),))
                if kind == "full":
                    await db.execute("UPDATE sync_status SET last_full_check = ? WHERE id = 1",
                                     (started_at.isoformat(),))
            await db.commit()

    async def sync_marks(self) -> Tuple[Optional[datetime], Optional[datetime]]:
        """When the last complete pass began, which the next changes pass reads from, and when the last complete
        full check began; None for one that has not happened."""
        async with self._connect() as db:
            row = await (await db.execute(
                "SELECT changes_since, last_full_check FROM sync_status WHERE id = 1")).fetchone()
        return tuple(datetime.fromisoformat(value) if value else None for value in (row or (None, None)))

    async def record_sync_progress(self, sync_type: str, started_at: datetime, items_total: int,
                                   items_stored: int) -> None:
        """Records the library sync in progress: its type, when it started, the library's item count (0 until known)
        and the items stored so far, with the time of this update."""
        try:
            async with self._connect() as db:
                await db.execute("""
                    INSERT OR REPLACE INTO sync_progress
                        (id, sync_type, started_at, items_total, items_stored, updated_at)
                    VALUES (1, ?, ?, ?, ?, ?)
                """, (sync_type, started_at.isoformat(), items_total, items_stored,
                      datetime.now(timezone.utc).isoformat()))
                await db.commit()
        except Exception as e:
            self.logger.warning(f"Failed to record the library sync's progress: {e}")

    async def clear_sync_progress(self) -> None:
        """Removes the record of a library sync in progress."""
        try:
            async with self._connect() as db:
                await db.execute("DELETE FROM sync_progress")
                await db.commit()
        except Exception as e:
            self.logger.warning(f"Failed to clear the library sync's progress: {e}")

    async def mark_deleted(self, item_id: str, when: datetime) -> None:
        """Marks a stored item as gone from Jellyfin since when, unless it is marked already. While another
        connection holds the write lock, the write is tried again for up to LOCKED_WRITE_LIMIT_SECONDS."""
        async def write() -> None:
            async with self._connect() as db:
                await db.execute("UPDATE media_items SET deleted_at = ? WHERE item_id = ? AND deleted_at IS NULL",
                                 (when.isoformat(), item_id))
                await db.commit()

        await self._write_until_unlocked(f"marking {item_id} deleted", write)

    async def restore_item(self, item_id: str) -> bool:
        """Marks a stored item as present again and drops the announcement of its deletion if one is waiting; True
        when one was waiting. While another connection holds the write lock, the write is tried again for up to
        LOCKED_WRITE_LIMIT_SECONDS."""
        async def write() -> bool:
            async with self._connect() as db:
                await db.execute("UPDATE media_items SET deleted_at = NULL WHERE item_id = ?", (item_id,))
                cursor = await db.execute("DELETE FROM deletion_announcements WHERE item_id = ?", (item_id,))
                await db.commit()
                return cursor.rowcount > 0

        return await self._write_until_unlocked(f"restoring {item_id}", write)

    async def unseen_stored_ids(self, seen_ids: Iterable[str], before: datetime) -> List[str]:
        """The stored items, marked deleted or not, stored before `before` and not among seen_ids: the items a full
        sync that began at `before` and read seen_ids did not read."""
        async with self._connect() as db:
            await db.execute("CREATE TEMP TABLE IF NOT EXISTS seen_items (item_id TEXT PRIMARY KEY)")
            await db.execute("DELETE FROM seen_items")
            await db.executemany("INSERT OR IGNORE INTO seen_items (item_id) VALUES (?)",
                                 [(item_id,) for item_id in seen_ids])
            cursor = await db.execute("SELECT item_id FROM media_items "
                                      "WHERE item_id NOT IN (SELECT item_id FROM seen_items) "
                                      "AND (timestamp_created IS NULL OR timestamp_created < ?)", (before.isoformat(),))
            return [row[0] for row in await cursor.fetchall()]

    async def reconcile_sync(self, seen_ids: Iterable[str], when: datetime) -> int:
        """After a sync that started at when and read the whole library: marks every item it saw as present, drops
        the waiting announcements of their deletions, and marks every other stored item as deleted since when. An
        item stored after when, as a webhook stores one while the sync runs, is left as it is. Returns how many
        items it marked deleted."""
        async with self._connect() as db:
            await db.execute("CREATE TEMP TABLE IF NOT EXISTS seen_items (item_id TEXT PRIMARY KEY)")
            await db.execute("DELETE FROM seen_items")
            await db.executemany("INSERT OR IGNORE INTO seen_items (item_id) VALUES (?)",
                                 [(item_id,) for item_id in seen_ids])
            await db.execute("UPDATE media_items SET deleted_at = NULL "
                             "WHERE deleted_at IS NOT NULL AND item_id IN (SELECT item_id FROM seen_items)")
            await db.execute("DELETE FROM deletion_announcements WHERE item_id IN (SELECT item_id FROM seen_items)")
            cursor = await db.execute("UPDATE media_items SET deleted_at = ? "
                                      "WHERE deleted_at IS NULL AND item_id NOT IN (SELECT item_id FROM seen_items) "
                                      "AND (timestamp_created IS NULL OR timestamp_created < ?)",
                                      (when.isoformat(), when.isoformat()))
            marked = cursor.rowcount
            await db.commit()
            return marked

    async def purge_deleted(self, before: datetime) -> int:
        """Removes the stored items marked deleted before before; returns how many."""
        async with self._connect() as db:
            cursor = await db.execute("DELETE FROM media_items WHERE deleted_at IS NOT NULL AND deleted_at < ?",
                                      (before.isoformat(),))
            await db.commit()
            return cursor.rowcount

    async def schedule_deletion_announcement(self, item_id: str, payload: str, when: datetime) -> None:
        """Keeps a deletion's webhook, as JSON, to announce once the item has stayed gone long enough. While another
        connection holds the write lock, the write is tried again for up to LOCKED_WRITE_LIMIT_SECONDS."""
        async def write() -> None:
            async with self._connect() as db:
                await db.execute("INSERT OR REPLACE INTO deletion_announcements (item_id, payload, deleted_at) "
                                 "VALUES (?, ?, ?)", (item_id, payload, when.isoformat()))
                await db.commit()

        await self._write_until_unlocked(f"keeping the deletion of {item_id} to announce", write)

    async def due_deletion_announcements(self, before: datetime) -> List[Tuple[str, str]]:
        """(item_id, webhook JSON) of every deletion waiting since before or earlier, oldest first."""
        async with self._connect() as db:
            cursor = await db.execute("SELECT item_id, payload FROM deletion_announcements WHERE deleted_at <= ? "
                                      "ORDER BY deleted_at", (before.isoformat(),))
            return [(row[0], row[1]) for row in await cursor.fetchall()]

    async def remove_deletion_announcement(self, item_id: str) -> bool:
        """Drops a deletion's waiting announcement; True when one was waiting. While another connection holds the
        write lock, the write is tried again for up to LOCKED_WRITE_LIMIT_SECONDS."""
        async def write() -> bool:
            async with self._connect() as db:
                cursor = await db.execute("DELETE FROM deletion_announcements WHERE item_id = ?", (item_id,))
                await db.commit()
                return cursor.rowcount > 0

        return await self._write_until_unlocked(f"dropping the waiting announcement of {item_id}", write)

    async def find_deleted_match(self, item: DatabaseItem) -> Optional[str]:
        """The id of a stored item marked deleted that item is the same as: the same kind, name, series, season,
        episode and content hash, the most recently deleted first. None when there is none."""
        async with self._connect() as db:
            cursor = await db.execute(
                "SELECT item_id FROM media_items WHERE deleted_at IS NOT NULL AND content_hash = ? AND item_type = ? "
                "AND name = ? AND series_name IS ? AND season_number IS ? AND episode_number IS ? "
                "ORDER BY deleted_at DESC LIMIT 1",
                (item.content_hash, item.item_type, item.name, item.series_name, item.season_number,
                 item.episode_number))
            row = await cursor.fetchone()
            return row[0] if row else None

    async def find_slot_match(self, item_type: Optional[str], name: Optional[str], series_name: Optional[str],
                              season_number: Optional[int], episode_number: Optional[int], year: Optional[int],
                              exclude_id: str) -> Optional[str]:
        """The id of a stored item not marked deleted, other than exclude_id, that fills the same slot: the same
        kind, name, series, season and episode, and the same year when both years are known. The most recently
        stored first; None when there is none."""
        async with self._connect() as db:
            cursor = await db.execute(
                "SELECT item_id FROM media_items WHERE deleted_at IS NULL AND item_id != ? AND item_type = ? "
                "AND name = ? AND series_name IS ? AND season_number IS ? AND episode_number IS ? "
                "AND (year IS NULL OR ? IS NULL OR year = ?) ORDER BY timestamp_created DESC LIMIT 1",
                (exclude_id, item_type, name, series_name, season_number, episode_number, year, year))
            row = await cursor.fetchone()
            return row[0] if row else None

    async def find_waiting_deletion(self, item_type: Optional[str], name: Optional[str], series_name: Optional[str],
                                    season_number: Optional[int], episode_number: Optional[int],
                                    year: Optional[int]) -> Optional[Tuple[str, str]]:
        """(item_id, webhook JSON) of a stored item marked deleted whose deletion announcement is still waiting and
        that fills the same slot: the same kind, name, series, season and episode, and the same year when both years
        are known. The most recently deleted first; None when there is none."""
        async with self._connect() as db:
            cursor = await db.execute(
                "SELECT m.item_id, d.payload FROM media_items m JOIN deletion_announcements d ON d.item_id = m.item_id "
                "WHERE m.deleted_at IS NOT NULL AND m.item_type = ? AND m.name = ? AND m.series_name IS ? "
                "AND m.season_number IS ? AND m.episode_number IS ? AND (m.year IS NULL OR ? IS NULL OR m.year = ?) "
                "ORDER BY d.deleted_at DESC LIMIT 1",
                (item_type, name, series_name, season_number, episode_number, year, year))
            row = await cursor.fetchone()
            return (row[0], row[1]) if row else None

    async def vacuum_database(self) -> bool:
        """
        Perform database maintenance (VACUUM operation).

        The VACUUM command rebuilds the database, reclaiming space from deleted
        records and optimizing the internal structure. This should be run periodically,
        especially after large numbers of deletions or updates.

        **When to VACUUM:**
        - After bulk deletions
        - Periodically (weekly/monthly) for maintenance
        - When database file size seems larger than expected
        - As part of regular maintenance routines

        Returns:
            bool: True if VACUUM completed successfully, False otherwise

        Example:
            ```python
            # Perform maintenance during low-activity periods
            success = await db_manager.vacuum_database()
            if success:
                logger.info("Database maintenance completed")
            else:
                logger.warning("Database maintenance failed")
            ```

        Note:
            VACUUM can take significant time for large databases and requires
            temporary disk space equal to the database size. It's best run
            during maintenance windows.
        """
        try:
            self.logger.info("Starting database VACUUM operation...")

            async with self._connect() as db:
                # VACUUM rebuilds the database file
                await db.execute("VACUUM")

                # Update table statistics for query optimization
                await db.execute("ANALYZE")
                self.logger.info("Database VACUUM completed successfully")
                return True

        except Exception as e:
            self.logger.error(f"Database VACUUM failed: {e}")
            return False

    async def get_vacuum_timestamp(self) -> Optional[float]:
        """
        Get the last vacuum timestamp from the service state.

        Returns:
            Optional[float]: Unix timestamp of last vacuum, or None if not found
        """
        try:
            async with self._connect() as db:
                cursor = await db.execute("""
                                          SELECT vacuum_timestamp
                                          FROM service_state
                                          WHERE id = 1
                                          """)
                row = await cursor.fetchone()
                if row and row[0] is not None:
                    return float(row[0])
                return None

        except Exception as e:
            self.logger.debug(f"Could not retrieve vacuum timestamp: {e}")
            return None

    async def update_vacuum_timestamp(self) -> bool:
        """
        Update the last vacuum timestamp in the service state.

        Returns:
            bool: True if successful, False otherwise
        """
        try:
            current_time = time.time()
            async with self._connect() as db:
                await db.execute("""
                    INSERT OR REPLACE INTO service_state (id, vacuum_timestamp, updated_at)
                    VALUES (1, ?, CURRENT_TIMESTAMP)
                """, (current_time,))
                await db.commit()

                self.logger.debug(f"Updated vacuum timestamp: {current_time}")
                return True

        except Exception as e:
            self.logger.error(f"Failed to update vacuum timestamp: {e}")
            return False

    async def save_jellyfin_stats(self, stats: Dict[str, Any]) -> None:
        """
        Save Jellyfin server statistics to database.
        
        Args:
            stats: Dictionary containing server statistics
        """
        async with self._connect() as db:
            await db.execute("""
                INSERT INTO jellyfin_stats (
                    server_name, server_version, server_id, server_status,
                    total_users, active_users, total_items,
                    movie_count, series_count, episode_count,
                    music_count, music_album_count, photo_count, book_count,
                    total_size_gb, total_play_count, total_watch_time_minutes,
                    library_stats, plugin_stats,
                    last_error, last_check
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                stats.get('server_name'),
                stats.get('server_version'),
                stats.get('server_id'),
                stats.get('server_status', 'online'),
                stats.get('total_users', 0),
                stats.get('active_users', 0),
                stats.get('total_items', 0),
                stats.get('movie_count', 0),
                stats.get('series_count', 0),
                stats.get('episode_count', 0),
                stats.get('music_count', 0),
                stats.get('music_album_count', 0),
                stats.get('photo_count', 0),
                stats.get('book_count', 0),
                stats.get('total_size_gb', 0),
                stats.get('total_play_count', 0),
                stats.get('total_watch_time_minutes', 0),
                json.dumps(stats.get('library_stats', {})),
                json.dumps(stats.get('plugin_stats', {})),
                stats.get('last_error'),
                datetime.now(timezone.utc).isoformat()
            ))
            # Only the newest snapshot is read, so it is the only one kept
            await db.execute("DELETE FROM jellyfin_stats WHERE id < (SELECT MAX(id) FROM jellyfin_stats)")
            await db.commit()
    
    async def get_latest_jellyfin_stats(self) -> Optional[Dict[str, Any]]:
        """
        Get the most recent Jellyfin server statistics.
        
        Returns:
            Dictionary with server stats or None if not available
        """
        async with self._connect() as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("""
                SELECT * FROM jellyfin_stats
                ORDER BY timestamp DESC 
                LIMIT 1
            """)
            row = await cursor.fetchone()
            
            if row:
                stats = dict(row)
                # Parse JSON fields
                if stats.get('library_stats'):
                    stats['library_stats'] = json.loads(stats['library_stats'])
                if stats.get('plugin_stats'):
                    stats['plugin_stats'] = json.loads(stats['plugin_stats'])
                return stats
            return None
    
    async def close(self) -> None:
        """
        Clean shutdown of database manager.

        This method performs any necessary cleanup operations when the
        application is shutting down.

        Example:
            ```python
            # During application shutdown
            await db_manager.close()
            ```
        """
        self.logger.info("Database manager shutdown")

        # WAL mode connections will be automatically closed by SQLite
        # No explicit cleanup needed for aiosqlite connections