"""
Web Database Manager - Shared module for database operations

This module provides database access for both web_api and webhook_api,
allowing webhook authentication to be checked without circular imports.
"""

import base64
import hashlib
import hmac
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Any, Iterator, List, Optional, Tuple, Union
import logging

import bcrypt

logger = logging.getLogger(__name__)


def web_database_path(data_dir: Union[str, Path]) -> Path:
    """The web database in a data directory: server.data_dir, which DATA_DIR overrides."""
    return Path(data_dir) / "web_interface.db"

# What the sessions table stores in place of a refresh token: its SHA-256 hex digest
TOKEN_DIGEST = re.compile(r"[0-9a-f]{64}")

# Prefix of a password hash in the current scheme. A stored hash without it is bcrypt over the password followed by
# the account's salt, of which bcrypt read only the first 72 bytes; signing in replaces it.
PASSWORD_SCHEME = "hmac-sha256-bcrypt$"


def keyed_password_digest(password: str, salt: str) -> bytes:
    """What bcrypt hashes for a password: the base64 HMAC-SHA256 of the password keyed by the account's salt. It is
    44 bytes, within the 72 bcrypt reads, so every character of a password of any length counts."""
    return base64.b64encode(hmac.new(salt.encode("utf-8"), password.encode("utf-8"), hashlib.sha256).digest())

# notification_stats holds one row per UTC hour, keyed by the hour formatted this way
HOUR_BUCKET = "%Y-%m-%d %H:00"

# The counter columns of a notification_stats row
STAT_COUNTERS = (
    "webhooks_received", "webhooks_processed", "webhooks_failed",
    "notifications_sent", "notifications_failed", "notifications_queued",
    "new_items", "upgraded_items", "deleted_items", "metadata_only_updates",
    "renames_filtered", "deletes_filtered", "mass_renames_caught", "library_items_filtered",
    "movies", "series", "seasons", "episodes", "music",
    "sent_to_default", "sent_to_movies", "sent_to_tv", "sent_to_music",
    "library_scans",
)

# The counter each event recorded by record_webhook_event adds one to
EVENT_COUNTERS = {
    "webhook_received": "webhooks_received",
    "webhook_processed": "webhooks_processed",
    "webhook_failed": "webhooks_failed",
    "notification_sent": "notifications_sent",
    "notification_failed": "notifications_failed",
    "notification_queued": "notifications_queued",
    "new": "new_items",
    "upgraded": "upgraded_items",
    "deleted": "deleted_items",
    "metadata_only": "metadata_only_updates",
    "rename_filtered": "renames_filtered",
    "delete_filtered": "deletes_filtered",
    "mass_rename_filtered": "mass_renames_caught",
    "library_filtered": "library_items_filtered",
    "library_scan": "library_scans",
}

# Webhooks with a routing counter of their own; a notification sent through any other webhook counts as default
ROUTED_WEBHOOKS = {"movies": "sent_to_movies", "tv": "sent_to_tv", "music": "sent_to_music"}

# Adds an event's counts to the row of its hour, creating the row for the hour's first event
COUNT_EVENT_SQL = (
    f"INSERT INTO notification_stats (hour_bucket, day_bucket, {', '.join(STAT_COUNTERS)}) "
    f"VALUES (?, ?{', ?' * len(STAT_COUNTERS)}) ON CONFLICT(hour_bucket) DO UPDATE SET "
    + ", ".join(f"{column} = {column} + excluded.{column}" for column in STAT_COUNTERS)
)


def content_counter(item_type: Optional[str]) -> Optional[str]:
    """The content counter a Jellyfin item type is counted under, or None for a type without one."""
    kind = (item_type or "").lower()
    if "movie" in kind:
        return "movies"
    if "episode" in kind:
        return "episodes"
    if "series" in kind or "show" in kind:
        return "series"
    if "season" in kind:
        return "seasons"
    if "book" in kind:
        return None
    if "music" in kind or "audio" in kind:
        return "music"
    return None


class WebDatabaseManager:
    """Manages the web interface database at db_path, web_database_path(server.data_dir) in the services"""

    def __init__(self, db_path: Union[str, Path]):
        self.db_path = Path(db_path)
        self.initialized = False

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """A connection to the web database that commits when the block succeeds, rolls back when it
        raises, and is closed either way."""
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    async def initialize(self):
        """Initialize database and create tables if needed"""
        if self.initialized:
            return
            
        # Ensure data directory exists
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Create tables if they don't exist
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS security_settings (
                    id INTEGER PRIMARY KEY DEFAULT 1,
                    auth_enabled BOOLEAN DEFAULT 0,
                    require_webhook_auth BOOLEAN DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    CHECK (id = 1)
                )
            """)
            
            # Insert default settings if not exists
            conn.execute("""
                INSERT OR IGNORE INTO security_settings (id, auth_enabled, require_webhook_auth) 
                VALUES (1, 0, 0)
            """)
            
            # Users table for authentication
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    email TEXT,
                    password_hash TEXT NOT NULL,
                    salt TEXT NOT NULL,
                    is_active BOOLEAN DEFAULT 1,
                    is_admin BOOLEAN DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_login TIMESTAMP
                )
            """)
            
            # Sessions table for refresh tokens, each stored as its digest
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    refresh_token TEXT UNIQUE NOT NULL,
                    expires_at TIMESTAMP NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users (id)
                )
            """)
            for session_id, stored in conn.execute("SELECT id, refresh_token FROM sessions").fetchall():
                if not TOKEN_DIGEST.fullmatch(stored):
                    conn.execute("UPDATE sessions SET refresh_token = ? WHERE id = ?",
                                 (self._token_digest(stored), session_id))
            
            # Audit log table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    action TEXT NOT NULL,
                    details TEXT,
                    ip_address TEXT,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users (id)
                )
            """)
            
            # Create indexes for user tables
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_token ON sessions(refresh_token)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON audit_log(timestamp)")
            
            # Create notification statistics table for historical data
            # Create webhook API keys table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS webhook_api_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    key_hash TEXT NOT NULL UNIQUE,
                    description TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_used TIMESTAMP,
                    active BOOLEAN DEFAULT 1,
                    created_by INTEGER,
                    revoked_at TIMESTAMP,
                    revoked_by INTEGER,
                    usage_count INTEGER DEFAULT 0,
                    last_ip TEXT
                )
            """)
            
            # Create index for key lookups
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_webhook_api_keys_hash 
                ON webhook_api_keys(key_hash) WHERE active = 1
            """)
            
            conn.execute("""
                CREATE TABLE IF NOT EXISTS notification_stats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    hour_bucket TEXT,      -- The UTC hour the row counts (YYYY-MM-DD HH:00)
                    day_bucket TEXT,       -- The UTC day of that hour (YYYY-MM-DD)
                    
                    -- Webhook received stats
                    webhooks_received INTEGER DEFAULT 0,
                    webhooks_processed INTEGER DEFAULT 0,
                    webhooks_failed INTEGER DEFAULT 0,
                    
                    -- Discord notification stats
                    notifications_sent INTEGER DEFAULT 0,
                    notifications_failed INTEGER DEFAULT 0,
                    notifications_queued INTEGER DEFAULT 0,
                    
                    -- Event type stats
                    new_items INTEGER DEFAULT 0,
                    upgraded_items INTEGER DEFAULT 0,
                    deleted_items INTEGER DEFAULT 0,
                    metadata_only_updates INTEGER DEFAULT 0,
                    
                    -- Filtering stats
                    renames_filtered INTEGER DEFAULT 0,
                    deletes_filtered INTEGER DEFAULT 0,
                    mass_renames_caught INTEGER DEFAULT 0,
                    library_items_filtered INTEGER DEFAULT 0,

                    -- Content type stats
                    movies INTEGER DEFAULT 0,
                    tv_shows INTEGER DEFAULT 0,  -- Deprecated, use 'series' instead
                    episodes INTEGER DEFAULT 0,
                    music INTEGER DEFAULT 0,
                    
                    -- Discord channel routing stats
                    sent_to_default INTEGER DEFAULT 0,
                    sent_to_movies INTEGER DEFAULT 0,
                    sent_to_tv INTEGER DEFAULT 0,
                    sent_to_music INTEGER DEFAULT 0,
                    
                    -- Performance stats
                    library_scans INTEGER DEFAULT 0,
                    avg_processing_time_ms REAL,
                    queue_size_max INTEGER DEFAULT 0
                )
            """)
            
            # Create indexes for efficient querying
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_notification_stats_day
                ON notification_stats(day_bucket)
            """)

            # One row per hour. Where an hour has several rows the first holds its full counts, so the rest are
            # removed.
            conn.execute("DELETE FROM notification_stats WHERE id NOT IN "
                         "(SELECT MIN(id) FROM notification_stats GROUP BY hour_bucket)")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_notification_stats_hour_unique "
                         "ON notification_stats(hour_bucket)")
            conn.execute("DROP INDEX IF EXISTS idx_notification_stats_hour")
            
            # Notification history table for tracking individual notifications
            conn.execute("""
                CREATE TABLE IF NOT EXISTS notification_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_id TEXT NOT NULL,
                    item_name TEXT NOT NULL,
                    item_type TEXT,
                    event_type TEXT NOT NULL,  -- 'new', 'upgraded', 'deleted'
                    status TEXT NOT NULL,       -- 'pending', 'sent', 'failed'
                    discord_webhook TEXT,       -- Which webhook was used
                    error_message TEXT,         -- If failed, why
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    processing_time_ms INTEGER,
                    metadata TEXT              -- JSON for additional data
                )
            """)
            
            # Indexes for efficient queries
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_notification_history_timestamp 
                ON notification_history(timestamp DESC)
            """)
            
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_notification_history_status 
                ON notification_history(status)
            """)
            
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_notification_history_item
                ON notification_history(item_id)
            """)

            # History names the webhook a notification went to; a row holding the webhook's URL loses it
            conn.execute("UPDATE notification_history SET discord_webhook = NULL WHERE discord_webhook LIKE 'http%'")

            # History timestamps are UTC with an offset; a row in the server's local time without one is converted
            for row_id, stamp in conn.execute("SELECT id, timestamp FROM notification_history").fetchall():
                try:
                    recorded = datetime.fromisoformat(stamp)
                except (TypeError, ValueError):
                    continue
                if recorded.tzinfo is None:
                    conn.execute("UPDATE notification_history SET timestamp = ? WHERE id = ?",
                                 (recorded.astimezone(timezone.utc).isoformat(), row_id))
            
            # Add new columns to existing table if they don't exist (migration)
            cursor = conn.execute("PRAGMA table_info(notification_stats)")
            existing_columns = {row[1] for row in cursor.fetchall()}
            
            new_columns = [
                ("webhooks_received", "INTEGER DEFAULT 0"),
                ("webhooks_processed", "INTEGER DEFAULT 0"),
                ("webhooks_failed", "INTEGER DEFAULT 0"),
                ("notifications_queued", "INTEGER DEFAULT 0"),
                ("metadata_only_updates", "INTEGER DEFAULT 0"),
                ("renames_filtered", "INTEGER DEFAULT 0"),
                ("deletes_filtered", "INTEGER DEFAULT 0"),
                ("library_items_filtered", "INTEGER DEFAULT 0"),
                ("sent_to_default", "INTEGER DEFAULT 0"),
                ("sent_to_movies", "INTEGER DEFAULT 0"),
                ("sent_to_tv", "INTEGER DEFAULT 0"),
                ("sent_to_music", "INTEGER DEFAULT 0"),
                ("seasons", "INTEGER DEFAULT 0"),  # Track season notifications separately
                ("series", "INTEGER DEFAULT 0")    # Track series notifications separately (not episodes)
            ]
            
            for column_name, column_def in new_columns:
                if column_name not in existing_columns:
                    try:
                        conn.execute(f"ALTER TABLE notification_stats ADD COLUMN {column_name} {column_def}")
                        logger.debug(f"Added column {column_name} to notification_stats table")
                    except sqlite3.OperationalError:
                        pass  # Column already exists
            
            # Create jellyfin_stats table for storing server statistics
            conn.execute("""
                CREATE TABLE IF NOT EXISTS jellyfin_stats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    server_name TEXT,
                    server_version TEXT,
                    server_id TEXT,
                    server_status TEXT,
                    total_users INTEGER DEFAULT 0,
                    active_users INTEGER DEFAULT 0,
                    movie_count INTEGER DEFAULT 0,
                    series_count INTEGER DEFAULT 0,
                    season_count INTEGER DEFAULT 0,
                    episode_count INTEGER DEFAULT 0,
                    music_count INTEGER DEFAULT 0,
                    music_album_count INTEGER DEFAULT 0,
                    photo_count INTEGER DEFAULT 0,
                    book_count INTEGER DEFAULT 0,
                    total_items INTEGER DEFAULT 0,
                    library_stats TEXT,  -- JSON string
                    plugin_stats TEXT,   -- JSON string
                    last_check TIMESTAMP
                )
            """)
            # jellyfin_stats has no system_info column; a database that has one loses it here
            if "system_info" in {row[1] for row in conn.execute("PRAGMA table_info(jellyfin_stats)")}:
                conn.execute("ALTER TABLE jellyfin_stats DROP COLUMN system_info")

            # Create index for faster lookups
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_jellyfin_stats_timestamp
                ON jellyfin_stats(timestamp DESC)
            """)

            # One Jellyfin statistics snapshot is kept; older ones are removed
            pruned_snapshots = conn.execute(
                "DELETE FROM jellyfin_stats WHERE id < (SELECT MAX(id) FROM jellyfin_stats)").rowcount
            
            conn.commit()
        
        if pruned_snapshots:
            # VACUUM gives the removed rows' space back to the disk; it cannot run inside a transaction
            vacuum = sqlite3.connect(self.db_path, isolation_level=None)
            try:
                vacuum.execute("VACUUM")
            finally:
                vacuum.close()
            logger.info(f"Removed {pruned_snapshots} old Jellyfin statistics snapshots and compacted the web database")

        self.initialized = True
        logger.info(f"Web database initialized at {self.db_path}")
    
    async def get_security_settings(self) -> Dict[str, Any]:
        """Get current security settings"""
        if not self.initialized:
            await self.initialize()
            
        with self._connect() as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("SELECT * FROM security_settings WHERE id = 1")
            settings = cursor.fetchone()
            
        if settings:
            return {
                "auth_enabled": bool(settings["auth_enabled"]),
                "require_webhook_auth": bool(settings["require_webhook_auth"])
            }
        
        return {"auth_enabled": False, "require_webhook_auth": False}
    
    async def update_security_settings(self, auth_enabled: bool, require_webhook_auth: bool):
        """Update security settings"""
        if not self.initialized:
            await self.initialize()
            
        with self._connect() as conn:
            conn.execute("""
                UPDATE security_settings 
                SET auth_enabled = ?, require_webhook_auth = ?, updated_at = CURRENT_TIMESTAMP 
                WHERE id = 1
            """, (auth_enabled, require_webhook_auth))
            conn.commit()
        
        logger.info(f"Security settings updated: auth_enabled={auth_enabled}, require_webhook_auth={require_webhook_auth}")
    
    async def get_notification_stats(self, hours: int = 24) -> Dict[str, Any]:
        """Statistics for the last `hours` UTC hours, the current one included: one entry per hour, newest first,
        each starting at its hour as an ISO 8601 time with offset, and totals over the same hours."""
        if not self.initialized:
            await self.initialize()

        current_hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        hour_starts = [current_hour - timedelta(hours=back) for back in range(hours)]
        window = (hour_starts[-1].strftime(HOUR_BUCKET), current_hour.strftime(HOUR_BUCKET))

        with self._connect() as conn:
            conn.row_factory = sqlite3.Row
            
            # Get hourly aggregated data with all new fields
            cursor = conn.execute("""
                SELECT 
                    hour_bucket,
                    SUM(webhooks_received) as webhooks_received,
                    SUM(webhooks_processed) as webhooks_processed,
                    SUM(webhooks_failed) as webhooks_failed,
                    SUM(notifications_sent) as sent,
                    SUM(notifications_failed) as failed,
                    SUM(notifications_queued) as queued,
                    SUM(new_items) as new,
                    SUM(upgraded_items) as upgraded,
                    SUM(deleted_items) as deleted,
                    SUM(metadata_only_updates) as metadata_only,
                    SUM(renames_filtered) as renames_filtered,
                    SUM(deletes_filtered) as deletes_filtered,
                    SUM(mass_renames_caught) as mass_renames,
                    SUM(library_items_filtered) as library_items_filtered,
                    SUM(movies) as movies,
                    SUM(series) as series,
                    SUM(seasons) as seasons,
                    SUM(episodes) as episodes,
                    SUM(music) as music,
                    SUM(sent_to_default) as sent_default,
                    SUM(sent_to_movies) as sent_movies,
                    SUM(sent_to_tv) as sent_tv,
                    SUM(sent_to_music) as sent_music,
                    SUM(library_scans) as library_scans
                FROM notification_stats
                WHERE hour_bucket BETWEEN ? AND ?
                GROUP BY hour_bucket
            """, window)
            
            # Create a dictionary of existing data
            existing_data = {}
            for row in cursor.fetchall():
                existing_data[row["hour_bucket"]] = {
                    "webhooks_received": row["webhooks_received"] or 0,
                    "webhooks_processed": row["webhooks_processed"] or 0,
                    "webhooks_failed": row["webhooks_failed"] or 0,
                    "sent": row["sent"] or 0,
                    "failed": row["failed"] or 0,
                    "queued": row["queued"] or 0,
                    "new": row["new"] or 0,
                    "upgraded": row["upgraded"] or 0,
                    "deleted": row["deleted"] or 0,
                    "metadata_only": row["metadata_only"] or 0,
                    "renames_filtered": row["renames_filtered"] or 0,
                    "deletes_filtered": row["deletes_filtered"] or 0,
                    "mass_renames": row["mass_renames"] or 0,
                    "library_items_filtered": row["library_items_filtered"] or 0,
                    "movies": row["movies"] or 0,
                    "series": row["series"] or 0,
                    "seasons": row["seasons"] or 0,
                    "episodes": row["episodes"] or 0,
                    "music": row["music"] or 0,
                    "sent_default": row["sent_default"] or 0,
                    "sent_movies": row["sent_movies"] or 0,
                    "sent_tv": row["sent_tv"] or 0,
                    "sent_music": row["sent_music"] or 0,
                    "library_scans": row["library_scans"] or 0
                }
            
            # One entry per hour of the window; an hour without a row has all zero counts
            hourly_data = []
            for hour_start in hour_starts:
                hour_bucket = hour_start.strftime(HOUR_BUCKET)

                if hour_bucket in existing_data:
                    hourly_data.append({"hour": hour_start.isoformat(), **existing_data[hour_bucket]})
                else:
                    hourly_data.append({
                        "hour": hour_start.isoformat(),
                        "webhooks_received": 0,
                        "webhooks_processed": 0,
                        "webhooks_failed": 0,
                        "sent": 0,
                        "failed": 0,
                        "queued": 0,
                        "new": 0,
                        "upgraded": 0,
                        "deleted": 0,
                        "metadata_only": 0,
                        "renames_filtered": 0,
                        "deletes_filtered": 0,
                        "mass_renames": 0,
                        "library_items_filtered": 0,
                        "movies": 0,
                        "series": 0,
                        "seasons": 0,
                        "episodes": 0,
                        "music": 0,
                        "sent_default": 0,
                        "sent_movies": 0,
                        "sent_tv": 0,
                        "sent_music": 0,
                        "library_scans": 0
                    })
            
            # Get totals for the period
            cursor = conn.execute("""
                SELECT 
                    SUM(webhooks_received) as total_webhooks_received,
                    SUM(webhooks_processed) as total_webhooks_processed,
                    SUM(webhooks_failed) as total_webhooks_failed,
                    SUM(notifications_sent) as total_sent,
                    SUM(notifications_failed) as total_failed,
                    SUM(notifications_queued) as total_queued,
                    SUM(new_items) as total_new,
                    SUM(upgraded_items) as total_upgraded,
                    SUM(deleted_items) as total_deleted,
                    SUM(metadata_only_updates) as total_metadata_only,
                    SUM(renames_filtered) as total_renames_filtered,
                    SUM(deletes_filtered) as total_deletes_filtered,
                    SUM(mass_renames_caught) as total_mass_renames,
                    SUM(library_items_filtered) as total_library_items_filtered,
                    SUM(movies) as total_movies,
                    0 as total_tv_shows,  -- Deprecated, kept for backward compatibility
                    SUM(series) as total_series,
                    SUM(seasons) as total_seasons,
                    SUM(episodes) as total_episodes,
                    SUM(music) as total_music,
                    SUM(sent_to_default) as total_sent_default,
                    SUM(sent_to_movies) as total_sent_movies,
                    SUM(sent_to_tv) as total_sent_tv,
                    SUM(sent_to_music) as total_sent_music,
                    SUM(library_scans) as total_library_scans
                FROM notification_stats
                WHERE hour_bucket BETWEEN ? AND ?
            """, window)
            
            totals_row = cursor.fetchone()
            totals = {
                "total_webhooks_received": totals_row["total_webhooks_received"] or 0 if totals_row else 0,
                "total_webhooks_processed": totals_row["total_webhooks_processed"] or 0 if totals_row else 0,
                "total_webhooks_failed": totals_row["total_webhooks_failed"] or 0 if totals_row else 0,
                "total_sent": totals_row["total_sent"] or 0 if totals_row else 0,
                "total_failed": totals_row["total_failed"] or 0 if totals_row else 0,
                "total_queued": totals_row["total_queued"] or 0 if totals_row else 0,
                "total_new": totals_row["total_new"] or 0 if totals_row else 0,
                "total_upgraded": totals_row["total_upgraded"] or 0 if totals_row else 0,
                "total_deleted": totals_row["total_deleted"] or 0 if totals_row else 0,
                "total_metadata_only": totals_row["total_metadata_only"] or 0 if totals_row else 0,
                "total_renames_filtered": totals_row["total_renames_filtered"] or 0 if totals_row else 0,
                "total_deletes_filtered": totals_row["total_deletes_filtered"] or 0 if totals_row else 0,
                "total_mass_renames": totals_row["total_mass_renames"] or 0 if totals_row else 0,
                "total_library_items_filtered": totals_row["total_library_items_filtered"] or 0 if totals_row else 0,
                "total_movies": totals_row["total_movies"] or 0 if totals_row else 0,
                "total_tv_shows": 0,  # Deprecated, kept for backward compatibility
                "total_series": totals_row["total_series"] or 0 if totals_row else 0,
                "total_seasons": totals_row["total_seasons"] or 0 if totals_row else 0,
                "total_episodes": totals_row["total_episodes"] or 0 if totals_row else 0,
                "total_music": totals_row["total_music"] or 0 if totals_row else 0,
                "total_sent_default": totals_row["total_sent_default"] or 0 if totals_row else 0,
                "total_sent_movies": totals_row["total_sent_movies"] or 0 if totals_row else 0,
                "total_sent_tv": totals_row["total_sent_tv"] or 0 if totals_row else 0,
                "total_sent_music": totals_row["total_sent_music"] or 0 if totals_row else 0,
                "total_library_scans": totals_row["total_library_scans"] or 0 if totals_row else 0
            }
        
        return {
            "hourly": hourly_data,
            "totals": totals,
            "period_hours": hours
        }
    
    async def record_webhook_event(self, event_type: str, item_type: Optional[str] = None,
                                   channel: Optional[str] = None):
        """
        Counts an event in the notification_stats row of the current UTC hour. A write that fails is logged and
        not raised, so a statistics error never fails the work being counted.

        Args:
            event_type: A key of EVENT_COUNTERS; any other event is logged and not counted
            item_type: Jellyfin item type. A webhook_received event also counts it under its content type, so
                each item Jellyfin sends is counted once however many events it goes through.
            channel: For notification_sent, the name of the webhook the notification went through
        """
        if event_type not in EVENT_COUNTERS:
            logger.warning(f"Statistics have no counter for event {event_type!r}")
            return
        if not self.initialized:
            await self.initialize()

        counts = dict.fromkeys(STAT_COUNTERS, 0)
        counts[EVENT_COUNTERS[event_type]] = 1
        if event_type == "notification_sent":
            counts[ROUTED_WEBHOOKS.get(channel, "sent_to_default")] = 1
        content = content_counter(item_type) if event_type == "webhook_received" else None
        if content:
            counts[content] = 1
        
        now = datetime.now(timezone.utc)
        try:
            with self._connect() as conn:
                conn.execute(COUNT_EVENT_SQL, (now.strftime(HOUR_BUCKET), now.strftime("%Y-%m-%d"),
                                               *(counts[column] for column in STAT_COUNTERS)))
        except sqlite3.Error as error:
            logger.warning(f"Could not count {event_type} in the statistics: {error}")
    
    async def record_notification_event(self, event_type: str, item_type: Optional[str] = None,
                                        success: bool = True, webhook_name: Optional[str] = None):
        """Counts a notification attempt, as sent under the webhook it went through or as failed, and for a new,
        upgraded or deleted item counts that event too."""
        if success:
            await self.record_webhook_event("notification_sent", item_type, channel=webhook_name)
        else:
            await self.record_webhook_event("notification_failed", item_type)
        if event_type in ("new", "upgraded", "deleted"):
            await self.record_webhook_event(event_type, item_type)
    
    # ==================== API Key Management ====================
    
    async def create_webhook_api_key(self, name: str, description: str = None, created_by: int = None) -> Dict[str, str]:
        """
        Create a new API key for webhook authentication.
        
        Returns dict with 'id', 'key' (actual key), and 'name'
        """
        import secrets
        import hashlib
        
        if not self.initialized:
            await self.initialize()
        
        # Generate secure API key
        api_key = f"wh_{secrets.token_urlsafe(32)}"
        key_hash = hashlib.sha256(api_key.encode()).hexdigest()
        
        with self._connect() as conn:
            cursor = conn.execute("""
                INSERT INTO webhook_api_keys (name, key_hash, description, created_by)
                VALUES (?, ?, ?, ?)
            """, (name, key_hash, description, created_by))
            
            conn.commit()
            key_id = cursor.lastrowid
        
        logger.info(f"Created new webhook API key: {name} (ID: {key_id})")
        
        return {
            "id": key_id,
            "key": api_key,  # Return actual key only on creation
            "name": name
        }
    
    async def validate_webhook_api_key(self, api_key: str, client_ip: str = None) -> Optional[Dict[str, Any]]:
        """
        Validate an API key and update usage statistics.
        
        Returns key info if valid, None otherwise
        """
        import hashlib
        
        if not self.initialized:
            await self.initialize()
        
        # Hash the provided key
        key_hash = hashlib.sha256(api_key.encode()).hexdigest()
        
        with self._connect() as conn:
            conn.row_factory = sqlite3.Row
            
            # Find matching active key
            cursor = conn.execute("""
                SELECT id, name, description, created_at, usage_count
                FROM webhook_api_keys
                WHERE key_hash = ? AND active = 1
            """, (key_hash,))
            
            key_info = cursor.fetchone()
            
            if key_info:
                # Update usage statistics
                conn.execute("""
                    UPDATE webhook_api_keys
                    SET last_used = CURRENT_TIMESTAMP,
                        usage_count = usage_count + 1,
                        last_ip = ?
                    WHERE id = ?
                """, (client_ip, key_info['id']))
                
                conn.commit()
                
                logger.debug(f"API key validated: {key_info['name']} (usage #{key_info['usage_count'] + 1})")
                
                return {
                    "id": key_info['id'],
                    "name": key_info['name'],
                    "description": key_info['description'],
                    "created_at": key_info['created_at'],
                    "usage_count": key_info['usage_count'] + 1
                }
        
        logger.warning(f"Invalid API key attempted from IP: {client_ip}")
        return None
    
    async def get_webhook_api_keys(self) -> list:
        """Get all API keys (without actual key values)"""
        if not self.initialized:
            await self.initialize()
        
        with self._connect() as conn:
            conn.row_factory = sqlite3.Row
            
            cursor = conn.execute("""
                SELECT id, name, description, created_at, last_used, 
                       active, usage_count, last_ip
                FROM webhook_api_keys
                WHERE active = 1
                ORDER BY created_at DESC
            """)
            
            keys = []
            for row in cursor:
                keys.append({
                    "id": row['id'],
                    "name": row['name'],
                    "description": row['description'],
                    "created_at": row['created_at'],
                    "last_used": row['last_used'],
                    "usage_count": row['usage_count'],
                    "last_ip": row['last_ip']
                })
        
        return keys
    
    async def revoke_webhook_api_key(self, key_id: int, revoked_by: int = None) -> bool:
        """Revoke an API key"""
        if not self.initialized:
            await self.initialize()
        
        with self._connect() as conn:
            cursor = conn.execute("""
                UPDATE webhook_api_keys
                SET active = 0,
                    revoked_at = CURRENT_TIMESTAMP,
                    revoked_by = ?
                WHERE id = ? AND active = 1
            """, (revoked_by, key_id))
            
            conn.commit()
            
            if cursor.rowcount > 0:
                logger.info(f"Revoked webhook API key ID: {key_id}")
                return True
        
        return False
    
    async def log_audit(self, user_id: Optional[int], action: str, details: Optional[str], ip: Optional[str]):
        """Log an audit event"""
        if not self.initialized:
            await self.initialize()
        
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO audit_log (user_id, action, details, ip_address) VALUES (?, ?, ?, ?)",
                (user_id, action, details, ip)
            )
            conn.commit()
        
        logger.info(f"Audit: User {user_id} from {ip} performed {action}: {details}")
    
    # ==================== Notification History ====================
    
    async def count_recent_notifications(self, hours: int = 4) -> int:
        """How many notifications the history holds from the last hours"""
        if not self.initialized:
            await self.initialize()

        cutoff_time = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM notification_history WHERE timestamp >= ?",
                                (cutoff_time,)).fetchone()[0]

    async def get_recent_notifications(self, limit: int = 20, hours: int = 4, offset: int = 0) -> list:
        """
        The notifications of the last hours with their delivery status, newest first: limit of them, after skipping
        offset.
        """
        import json
        from datetime import datetime, timedelta
        
        if not self.initialized:
            await self.initialize()
        
        # Calculate cutoff time (default 4 hours), as UTC text in the layout history timestamps are stored in
        cutoff_time = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        
        with self._connect() as conn:
            conn.row_factory = sqlite3.Row
            
            cursor = conn.execute("""
                SELECT 
                    item_id as id,
                    item_name as name,
                    item_type as type,
                    event_type as event,
                    status,
                    discord_webhook,
                    error_message,
                    timestamp,
                    processing_time_ms,
                    metadata
                FROM notification_history
                WHERE timestamp >= ?
                ORDER BY timestamp DESC, id DESC
                LIMIT ? OFFSET ?
            """, (cutoff_time, limit, offset))
            
            notifications = []
            for row in cursor:
                notification = {
                    "id": row['id'],
                    "name": row['name'],
                    "type": row['type'],
                    "event": row['event'],
                    "status": row['status'],
                    "discord_webhook": row['discord_webhook'],
                    "error_message": row['error_message'],
                    "timestamp": row['timestamp'],
                    "processing_time_ms": row['processing_time_ms']
                }
                
                # Metadata that is not valid JSON is left out
                if row['metadata']:
                    try:
                        notification['metadata'] = json.loads(row['metadata'])
                    except ValueError:
                        pass
                
                notifications.append(notification)
        
        return notifications
    
    async def add_notification_to_history(self, 
                                         item_id: str,
                                         item_name: str,
                                         item_type: str,
                                         event_type: str,
                                         discord_webhook: str = None,
                                         status: str = 'pending',
                                         error_message: str = None,
                                         processing_time_ms: int = None,
                                         metadata: dict = None):
        """
        Add a notification to the history table for tracking and display.
        
        Args:
            item_id: Jellyfin item ID
            item_name: Name of the item
            item_type: Type of media (Movie, Episode, etc.)
            event_type: Type of event (new, upgraded, deleted)
            discord_webhook: Name of the webhook the notification was routed to, never its URL (optional)
            status: Status of notification (pending, sent, failed)
            error_message: Error message if failed
            processing_time_ms: Processing time in milliseconds
            metadata: Additional metadata as dict
        """
        import json
        from datetime import datetime
        
        if not self.initialized:
            await self.initialize()
        
        metadata_json = json.dumps(metadata) if metadata else None
        
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO notification_history 
                (item_id, item_name, item_type, event_type, discord_webhook, 
                 status, error_message, processing_time_ms, metadata, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (item_id, item_name, item_type, event_type, discord_webhook,
                  status, error_message, processing_time_ms, metadata_json, datetime.now(timezone.utc).isoformat()))
            
            conn.commit()
        
        logger.debug(f"Added notification to history: {item_name} ({event_type}) - Status: {status}")
    
    async def cleanup_old_notifications(self, days: int = 7):
        """Remove notification history older than specified days"""
        from datetime import datetime, timedelta
        
        if not self.initialized:
            await self.initialize()
        
        cutoff_time = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        
        with self._connect() as conn:
            cursor = conn.execute("""
                DELETE FROM notification_history
                WHERE timestamp < ?
            """, (cutoff_time,))
            
            conn.commit()
            
            if cursor.rowcount > 0:
                logger.info(f"Cleaned up {cursor.rowcount} old notification records")
    
    # ==================== User Management Methods ====================
    # These methods are used by web_api.py for authentication
    
    @staticmethod
    def _generate_salt() -> str:
        """Generate a random salt for password hashing"""
        import secrets
        return secrets.token_hex(32)
    
    @staticmethod
    def _hash_password_with_salt(password: str, salt: str) -> str:
        """A password hash in the current scheme: PASSWORD_SCHEME, then bcrypt over keyed_password_digest."""
        return PASSWORD_SCHEME + bcrypt.hashpw(keyed_password_digest(password, salt), bcrypt.gensalt()).decode("ascii")

    @staticmethod
    def _verify_password_with_salt(password: str, salt: str, password_hash: str) -> bool:
        """Checks a password against a hash of either scheme. An earlier-scheme hash is checked against the first 72
        bytes of the password followed by the salt, which is all bcrypt read when it made the hash."""
        if password_hash.startswith(PASSWORD_SCHEME):
            return bcrypt.checkpw(keyed_password_digest(password, salt),
                                  password_hash[len(PASSWORD_SCHEME):].encode("ascii"))
        return bcrypt.checkpw(f"{password}{salt}".encode("utf-8")[:72], password_hash.encode("utf-8"))
    
    async def create_user(self, username: str, password: str, email: Optional[str] = None, is_admin: bool = False) -> int:
        """Create a new user with salt and hash"""
        salt = self._generate_salt()
        hashed_password = self._hash_password_with_salt(password, salt)
        
        import aiosqlite
        async with aiosqlite.connect(self.db_path) as db:
            try:
                cursor = await db.execute(
                    "INSERT INTO users (username, email, password_hash, salt, is_admin) VALUES (?, ?, ?, ?, ?)",
                    (username, email, hashed_password, salt, is_admin)
                )
                await db.commit()
                return cursor.lastrowid
            except aiosqlite.IntegrityError:
                raise ValueError(f"Username {username} already exists")
    
    async def verify_user(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        """Verify user credentials with salt"""
        import aiosqlite
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM users WHERE username = ? AND is_active = 1",
                (username,)
            )
            user = await cursor.fetchone()
            
            if user and self._verify_password_with_salt(password, user["salt"], user["password_hash"]):
                if user["password_hash"].startswith(PASSWORD_SCHEME):
                    await db.execute("UPDATE users SET last_login = CURRENT_TIMESTAMP WHERE id = ?", (user["id"],))
                else:
                    # The password is known here, so an earlier-scheme hash is replaced by a current one
                    salt = self._generate_salt()
                    await db.execute(
                        "UPDATE users SET last_login = CURRENT_TIMESTAMP, password_hash = ?, salt = ? WHERE id = ?",
                        (self._hash_password_with_salt(password, salt), salt, user["id"])
                    )
                await db.commit()
                return dict(user)
            
            return None
    
    async def update_user_password(self, user_id: int, new_password: str):
        """Update user password with new salt"""
        salt = self._generate_salt()
        hashed_password = self._hash_password_with_salt(new_password, salt)
        
        import aiosqlite
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE users SET password_hash = ?, salt = ? WHERE id = ?",
                (hashed_password, salt, user_id)
            )
            await db.commit()
    
    async def accounts(self) -> List[Tuple[int, str]]:
        """The id and username of every account, oldest first."""
        if not self.initialized:
            await self.initialize()
        with self._connect() as conn:
            return [(row[0], row[1]) for row in conn.execute("SELECT id, username FROM users ORDER BY id")]

    async def reset_password(self, user_id: int, new_password: str) -> None:
        """Gives the account a new password and ends every session it has, so no browser stays signed in with the
        old one."""
        await self.update_user_password(user_id, new_password)
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))

    async def create_first_user(self, username: str, password: str, email: Optional[str] = None) -> Optional[int]:
        """Creates the first account, as an admin, in a write transaction that inserts nothing once any
        account exists. Returns the new account's id, or None when an account already exists."""
        salt = self._generate_salt()
        hashed_password = self._hash_password_with_salt(password, salt)
        if not self.initialized:
            await self.initialize()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                "INSERT INTO users (username, email, password_hash, salt, is_admin) "
                "SELECT ?, ?, ?, ?, 1 WHERE NOT EXISTS (SELECT 1 FROM users)",
                (username, email, hashed_password, salt)
            )
            return cursor.lastrowid if cursor.rowcount == 1 else None

    async def count_users(self) -> int:
        """Number of accounts."""
        if not self.initialized:
            await self.initialize()
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    async def account_list(self) -> List[Tuple[int, str, bool]]:
        """The id, username and admin flag of every active account, oldest first."""
        if not self.initialized:
            await self.initialize()
        with self._connect() as conn:
            return [(row[0], row[1], bool(row[2])) for row in
                    conn.execute("SELECT id, username, is_admin FROM users WHERE is_active = 1 ORDER BY id")]

    async def remove_account(self, user_id: int) -> Optional[str]:
        """Removes an active account and ends its sessions, in a write transaction that keeps the last admin.
        Returns None once removed, else why not: "missing" or "last admin"."""
        if not self.initialized:
            await self.initialize()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT is_admin FROM users WHERE id = ? AND is_active = 1", (user_id,)).fetchone()
            if row is None:
                return "missing"
            admins = conn.execute("SELECT COUNT(*) FROM users WHERE is_admin = 1 AND is_active = 1").fetchone()[0]
            if row[0] and admins <= 1:
                return "last admin"
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        return None

    async def is_admin_account(self, user_id: int) -> bool:
        """Whether an active account with that id may change things; any other account may only read."""
        if not self.initialized:
            await self.initialize()
        with self._connect() as conn:
            row = conn.execute("SELECT is_admin FROM users WHERE id = ? AND is_active = 1", (user_id,)).fetchone()
        return bool(row and row[0])

    async def get_active_username(self, user_id: int) -> Optional[str]:
        """The username of an active account, or None when no active account has that id."""
        if not self.initialized:
            await self.initialize()
        with self._connect() as conn:
            row = conn.execute("SELECT username FROM users WHERE id = ? AND is_active = 1", (user_id,)).fetchone()
        return row[0] if row else None

    @staticmethod
    def _token_digest(token: str) -> str:
        """The SHA-256 hex digest a refresh token is stored and found by."""
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    async def save_refresh_token(self, user_id: int, token: str, expires_at: datetime) -> None:
        """Stores a refresh token by its digest, and drops every expired one."""
        if not self.initialized:
            await self.initialize()
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (datetime.now(timezone.utc).isoformat(),))
            conn.execute(
                "INSERT INTO sessions (user_id, refresh_token, expires_at) VALUES (?, ?, ?)",
                (user_id, self._token_digest(token), expires_at.isoformat())
            )

    async def consume_refresh_token(self, token: str) -> Optional[int]:
        """Removes a refresh token and returns its account's id, or None when the token is unknown or has
        expired. Each refresh token works once."""
        if not self.initialized:
            await self.initialize()
        with self._connect() as conn:
            rows = conn.execute(
                "DELETE FROM sessions WHERE refresh_token = ? RETURNING user_id, expires_at",
                (self._token_digest(token),)
            ).fetchall()
        if not rows or datetime.fromisoformat(rows[0][1]) <= datetime.now(timezone.utc):
            return None
        return rows[0][0]

    async def revoke_refresh_token(self, token: str) -> None:
        """Removes a refresh token, so it can no longer renew its session."""
        if not self.initialized:
            await self.initialize()
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE refresh_token = ?", (self._token_digest(token),))

    async def revoke_user_sessions(self, user_id: int) -> int:
        """Removes every refresh token of an account and returns how many there were."""
        if not self.initialized:
            await self.initialize()
        with self._connect() as conn:
            return conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,)).rowcount
    
    async def save_jellyfin_stats(self, stats: Dict[str, Any]) -> None:
        """
        Save Jellyfin server statistics to the database.
        
        Args:
            stats: Dictionary containing server statistics
        """
        import json
        from datetime import datetime, timezone
        import aiosqlite
        
        async with aiosqlite.connect(self.db_path) as db:
            # Prepare JSON fields
            library_stats = json.dumps(stats.get('library_stats', {}))
            plugin_stats = json.dumps(stats.get('plugin_stats', {}))

            await db.execute("""
                INSERT INTO jellyfin_stats (
                    server_name, server_version, server_id, server_status,
                    total_users, active_users,
                    movie_count, series_count, season_count, episode_count,
                    music_count, music_album_count, photo_count, book_count,
                    total_items, library_stats, plugin_stats,
                    last_check
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                stats.get('server_name'),
                stats.get('server_version'),
                stats.get('server_id'),
                stats.get('server_status', 'online'),
                stats.get('total_users', 0),
                stats.get('active_users', 0),
                stats.get('movie_count', 0),
                stats.get('series_count', 0),
                stats.get('season_count', 0),
                stats.get('episode_count', 0),
                stats.get('music_count', 0),
                stats.get('music_album_count', 0),
                stats.get('photo_count', 0),
                stats.get('book_count', 0),
                stats.get('total_items', 0),
                library_stats,
                plugin_stats,
                datetime.now(timezone.utc).isoformat()
            ))
            # Only the newest snapshot is read, so it is the only one kept
            await db.execute("DELETE FROM jellyfin_stats WHERE id < (SELECT MAX(id) FROM jellyfin_stats)")
            await db.commit()
            logger.debug(f"Saved Jellyfin stats: {stats.get('total_items', 0)} total items, {stats.get('season_count', 0)} seasons")
    
    async def get_latest_jellyfin_stats(self) -> Optional[Dict[str, Any]]:
        """
        Get the most recent Jellyfin server statistics.
        
        Returns:
            Dictionary with server stats or None if not available
        """
        import json
        import aiosqlite
        
        async with aiosqlite.connect(self.db_path) as db:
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
                    try:
                        stats['library_stats'] = json.loads(stats['library_stats'])
                    except:
                        stats['library_stats'] = {}
                if stats.get('plugin_stats'):
                    try:
                        stats['plugin_stats'] = json.loads(stats['plugin_stats'])
                    except:
                        stats['plugin_stats'] = {}
                logger.debug(f"Retrieved Jellyfin stats from database: {stats.get('total_items', 0)} items, {stats.get('season_count', 0)} seasons")
                return stats
            return None