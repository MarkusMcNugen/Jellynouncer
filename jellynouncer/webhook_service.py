#!/usr/bin/env python3
"""
Jellynouncer Webhook Service Module

This module contains the main WebhookService class that serves as the central orchestrator
for all Jellynouncer functionality. It coordinates between Jellyfin webhooks, change
detection, database management, and Discord notifications to provide a complete media
notification service.

The WebhookService acts as the "conductor" of the application, managing the flow of data
between all other components and ensuring they work together harmoniously.

Classes:
    WebhookService: Main service orchestrator that coordinates all other components

Author: Mark Newton
Project: Jellynouncer
License: MIT
"""

import asyncio
import hashlib
import time
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from urllib.parse import urlparse

import aiohttp

from . import __version__
from .config_models import AppConfig, ConfigurationValidator
from .webhook_models import WebhookPayload
from .database_models import DatabaseItem, unpack_item
from .media_models import MediaItem
from .database_manager import DatabaseManager
from .jellyfin_api import JellyfinAPI, connection_failure_reason
from .discord_services import DiscordNotifier
from .metadata_services import MetadataService
from .change_detector import ChangeDetector
from .utils import get_logger
from .sync_progress import SyncProgressDisplay, sync_progress_line
from .sync_schedule import CHANGES, FULL, next_sync_pass
from .library_routing import library_among, library_of
from .live_events import UNSENT_KINDS, LiveEvents
from .template_files import refresh_unmodified_templates
from .web_database import WebDatabaseManager, web_database_path

# How long the list of Jellyfin's libraries is kept before it is read again, and how old it must be to be read again
# for an item whose folder none of its libraries holds, such as one in a library added since
LIBRARY_CACHE_SECONDS = 30 * 60
LIBRARY_MISS_SECONDS = 60

# The Jellyfin Webhook plugin's notification types that change a library; None is a payload from a template
# that sends no NotificationType, handled as an addition
LIBRARY_NOTIFICATION_TYPES = (None, "ItemAdded", "ItemDeleted")

# The wait between rounds of the background tasks, the Jellyfin connection check among them
BACKGROUND_ROUND_SECONDS = 300


class WebhookService:
    """
    Main webhook service orchestrator that coordinates all application components.

    Think of this class as the "conductor" of an orchestra - it doesn't play any
    instruments itself, but it coordinates all the other "musicians" (components)
    to create a harmonious performance. The WebhookService manages the entire
    flow of data from Jellyfin webhooks through to Discord notifications.

    The service handles several key responsibilities:
    - Service initialization and configuration management
    - Background maintenance tasks (database cleanup, health monitoring)
    - Webhook processing from Jellyfin (the main event loop)
    - Library synchronization with Jellyfin
    - Health monitoring and diagnostics
    - Graceful shutdown procedures

    The service follows an async-first design pattern, meaning most operations
    are asynchronous (non-blocking) to handle multiple webhook requests
    simultaneously without slowing down.

    **Understanding Async/Await:**
        The `async` and `await` keywords are Python's way of handling concurrent
        operations. When a method is marked `async`, it means it can be paused
        and resumed, allowing other operations to run while waiting for slow
        operations (like network requests or database queries) to complete.

    **The Orchestrator Pattern:**
        This class implements the "orchestrator" or "service coordinator" pattern.
        Instead of having components directly communicate with each other, they
        all report to this central coordinator which manages their interactions.
        This makes the system easier to maintain and debug.

    Attributes:
        logger (logging.Logger): Main application logger for tracking operations
        config (AppConfig): Validated application configuration from files/environment
        db (DatabaseManager): Database manager for storing media item information
        jellyfin (JellyfinAPI): Jellyfin API client for communicating with media server
        change_detector (ChangeDetector): Logic for detecting meaningful media changes
        discord (DiscordNotifier): Discord notification manager for sending messages
        metadata_service (MetadataService): Service for fetching external metadata information

    Service State Tracking:
        last_vacuum (float): Timestamp of last database maintenance operation
        server_was_offline (bool): Whether Jellyfin server was previously offline
        sync_in_progress (bool): Whether library sync is currently running
        is_background_sync (bool): Whether current sync is running in background
        initial_sync_complete (bool): Whether initial startup sync finished
        shutdown_event (asyncio.Event): Coordination signal for graceful shutdown

    Example:
        Basic service lifecycle:
        ```python
        # Create and initialize the service
        service = WebhookService()
        await service.initialize()

        # Process a webhook from Jellyfin
        webhook_payload = WebhookPayload(ItemId="123", Name="Movie", ...)
        result = await service.process_webhook(webhook_payload)
        logger.info(f"Processed {result['action']} for {result['item_name']}")

        # Check service health
        health = await service.health_check()
        logger.info(f"Service status: {health['status']}")

        # Clean up when shutting down
        await service.cleanup()
        ```

    Note:
        This class is designed to be a singleton - only one instance should
        exist per application to avoid conflicts with shared resources like
        the database and background tasks.
    """

    def __init__(self):
        """
        Initialize webhook service with logging and configuration loading.

        This constructor handles the early initialization steps that must happen
        synchronously (without async/await). The heavy lifting of async operations
        happens later in the initialize() method.

        **Why Two-Phase Initialization?**
            Python constructors (__init__) cannot be async, but we need to perform
            async operations like database connections and API calls. So we split
            initialization into two phases:
            1. __init__: Sync operations (logging, config loading, object creation)
            2. initialize(): Async operations (database setup, API connections)

        **Understanding Component Initialization:**
            We initialize all component references to None and populate them during
            the async initialize() method. This ensures clean error handling and
            allows for proper resource management.

        Raises:
            SystemExit: If configuration loading or validation fails critically
        """
        # Set up component-specific logger
        self.logger = get_logger("jellynouncer.webhook")

        # Initialize component references to None
        # We'll populate these with actual objects later
        self.config = None
        self.db = None
        self.jellyfin = None
        self.change_detector = None
        self.discord = None
        self.metadata_service = None
        self.web_db = None  # Web database for stats tracking

        # The configuration file the web interface saves, and digests of the contents last applied and last refused
        self.config_file = Path("/app/config/config.json")
        self._applied_config_digest: Optional[str] = None
        self._refused_config_digest: Optional[str] = None

        # Initialize service state tracking attributes
        # These keep track of what the service is currently doing
        self.last_vacuum: float = 0.0  # When we last cleaned up the database
        self.server_was_offline = False  # Was Jellyfin offline last time we checked?
        self.offline_since: Optional[float] = None  # When the server was first seen offline, as time.time()
        self.sync_in_progress = False  # Are we currently syncing the library?
        self.is_background_sync = False  # Is the sync running in the background?
        self.initial_sync_complete = False  # Have we done our first sync?
        self.manual_sync_task: Optional[asyncio.Task] = None  # A sync started through /sync
        self.shutdown_event = asyncio.Event()  # Graceful shutdown coordination

        # Record service startup time for uptime tracking
        self._start_time: float = time.time()
        # When the last library sync pass ended; None until one has run since the service started, so the first
        # background loop runs a changes pass that catches up on what changed while the service was down
        self._last_pass_ended: Optional[datetime] = None
        # Jellyfin's libraries and when they were read, kept for LIBRARY_CACHE_SECONDS
        self._library_cache: Optional[Tuple[float, list]] = None
        
        # Deletion tracking for filtering upgrades/renames
        self.pending_deletions = {}  # Track recent deletions to filter upgrades
        self.pending_additions = {}  # Added items held for a deletion that would make them a replacement
        self.deletion_timeout = 30  # Wait 30 seconds before processing deletions
        self.deletion_cleanup_task = None  # Background task for cleaning old deletions
        # The task listening to Jellyfin's library events, run while background_tasks runs and jellyfin.live_events
        # is on
        self.live_events_task: Optional[asyncio.Task] = None
        self._runs_background_tasks = False
        # Ids of the items being announced from library events or the sync, so the two never announce one item twice
        self._announcing: set = set()

        self.logger.info("WebhookService created - ready for initialization")

    async def initialize(self) -> None:
        """
        Initialize all service components and establish connections.

        This async method handles the complex initialization process that requires
        network connections, database setup, and component coordination. It's
        designed to fail gracefully if any component cannot be initialized.

        **Initialization Steps:**
            1. Load and validate configuration from files and environment
            2. Initialize database manager and create/migrate tables
            3. Connect to Jellyfin API and verify authentication
            4. Set up Discord notification manager with webhooks
            5. Initialize external metadata services (OMDb, TMDb, TVDb)
            6. Create change detector for upgrade notifications
            7. Perform initial library sync if needed
            8. Start background maintenance tasks

        **Error Handling Strategy:**
            Each initialization step is wrapped in try/catch blocks to provide
            detailed error information. Critical failures will stop the service,
            while non-critical failures (like metadata services) will log warnings
            but allow the service to continue.

        Raises:
            SystemExit: If critical components (database, Jellyfin) cannot be initialized
            Various exceptions: If configuration is invalid or connections fail

        Example:
            ```python
            webhook_service = WebhookService()
            try:
                await webhook_service.initialize()
                logger.info("Service ready to process webhooks")
            except Exception as e:
                logger.error(f"Service initialization failed: {e}")
                sys.exit(1)
            ```
        """
        try:
            self.logger.info("Starting WebhookService initialization...")

            # Step 1: Load and validate configuration
            self.logger.debug("Loading application configuration...")
            try:
                self._applied_config_digest = self._config_digest()
                config_validator = ConfigurationValidator()
                self.config = config_validator.load_and_validate_config(str(self.config_file))
                self.logger.info("Configuration loaded and validated successfully")
                self.logger.debug(f"Jellyfin server: {self.config.jellyfin.server_url}")
                self.logger.debug(f"Database path: {self.config.database.path}")
            except Exception as e:
                self.logger.error(f"Configuration loading failed: {e}")
                raise SystemExit(f"Cannot start without valid configuration: {e}")

            # Step 2: Initialize database manager
            self.logger.debug("Initializing database manager...")
            try:
                self.db = DatabaseManager(self.config.database)
                await self.db.initialize()
                self.logger.info("Database manager initialized successfully")

                # Load service state after database initialization
                await self._load_service_state()

            except Exception as e:
                self.logger.error(f"Database initialization failed: {e}")
                raise SystemExit(f"Cannot start without database: {e}")

            # Step 3: Initialize Jellyfin API client
            self.logger.debug("Connecting to Jellyfin API...")
            try:
                self.jellyfin = JellyfinAPI(self.config.jellyfin)
                if await self.jellyfin.connect():
                    self.logger.info("Connected to Jellyfin API successfully")
                    
                    # Fetch and save initial Jellyfin stats for web UI
                    try:
                        self.logger.debug("Fetching initial Jellyfin server stats...")
                        stats = await self.jellyfin.get_server_stats()
                        if stats and self.db:
                            await self.db.save_jellyfin_stats(stats)
                            self.logger.info(f"Saved Jellyfin stats: {stats.get('server_name', 'Unknown')} v{stats.get('server_version', 'Unknown')}")
                    except Exception as stats_e:
                        self.logger.warning(f"Could not save initial Jellyfin stats: {stats_e}")
                else:
                    self.logger.error("Failed to connect to Jellyfin API")
                    raise SystemExit("Cannot start without Jellyfin connection")
            except Exception as e:
                self.logger.error(f"Jellyfin API initialization failed: {e}")
                raise SystemExit(f"Cannot connect to Jellyfin: {e}")

            # Step 4: Initialize Discord notification manager
            self.logger.debug("Setting up Discord notification manager...")
            try:
                # Create optimized aiohttp session with connection pooling
                connector = aiohttp.TCPConnector(
                    limit=200,  # Total connection pool limit
                    limit_per_host=50,  # Per-host connection limit
                    ttl_dns_cache=300,  # DNS cache timeout in seconds
                    enable_cleanup_closed=True,  # Clean up closed connections
                    force_close=False,  # Keep connections alive for reuse
                    keepalive_timeout=30  # Keep connections alive for 30 seconds
                )
                timeout = aiohttp.ClientTimeout(
                    total=30,  # Total timeout
                    connect=5,  # Connection timeout
                    sock_read=10  # Socket read timeout
                )
                session = aiohttp.ClientSession(
                    connector=connector,
                    timeout=timeout
                )
                try:
                    refreshed = refresh_unmodified_templates(self.config.templates.directory)
                    if refreshed:
                        self.logger.info(f"Updated unedited templates to this release's versions: {', '.join(refreshed)}")
                except OSError as e:
                    self.logger.warning(f"Could not update unedited templates: {e}")
                self.discord = DiscordNotifier(self.config.discord)
                await self.discord.initialize(session, self.config.jellyfin, self.config.templates, self.config.notifications,
                                              data_dir=self.config.server.data_dir)
                self.logger.info("Discord notification manager initialized")
            except Exception as e:
                self.logger.error(f"Discord manager initialization failed: {e}")
                raise SystemExit(f"Cannot start without Discord manager: {e}")

            # Step 5: Initialize metadata service (non-critical)
            self.logger.debug("Initializing external metadata services...")
            try:
                self.metadata_service = MetadataService(self.config.metadata_services)
                await self.metadata_service.initialize(session, self.db)
                if self.metadata_service.enabled:
                    self.logger.info("Metadata services initialized and enabled")
                else:
                    self.logger.info("Metadata services initialized but disabled")
            except Exception as e:
                self.logger.warning(f"Metadata service initialization failed: {e}")
                self.logger.info("Service will continue without metadata enhancements")

            # Step 6: Initialize change detector
            self.logger.debug("Setting up change detector...")
            try:
                self.change_detector = ChangeDetector(self.config.notifications)
                self.logger.info("Change detector initialized successfully")
            except Exception as e:
                self.logger.error(f"Change detector initialization failed: {e}")
                raise SystemExit(f"Cannot start without change detection: {e}")

            # Step 7: Initialize web database for stats tracking (non-critical)
            self.logger.debug("Initializing web database for statistics...")
            try:
                await self.open_web_database()
                self.logger.info("Web database initialized for statistics tracking")
            except Exception as e:
                self.logger.warning(f"Web database initialization failed: {e}")
                self.logger.info("Service will continue without statistics tracking")
                self.web_db = None

            # Step 8: the initial library sync, when one is needed, runs first in background_tasks, so webhooks are
            # served while it runs

            # Step 9: Log successful initialization
            self.logger.info("=" * 60)
            self.logger.info("🚀 WebhookService initialization completed successfully!")
            self.logger.info("Service is ready to process Jellyfin webhooks")
            self.logger.info("=" * 60)

        except SystemExit:
            # Re-raise SystemExit exceptions to stop the application
            raise
        except Exception as e:
            self.logger.error(f"Unexpected error during initialization: {e}", exc_info=True)
            raise SystemExit(f"Service initialization failed: {e}")

    async def open_web_database(self) -> None:
        """Opens the web database in server.data_dir, the one the web interface keeps, for the notification history
        and the statistics."""
        self.web_db = WebDatabaseManager(web_database_path(self.config.server.data_dir))
        await self.web_db.initialize()

    def _config_digest(self) -> Optional[str]:
        """The SHA-256 of the configuration file's contents, or None when there is no such file."""
        try:
            return hashlib.sha256(self.config_file.read_bytes()).hexdigest()
        except FileNotFoundError:
            return None

    async def apply_saved_settings(self) -> bool:
        """
        Applies the configuration file when its contents changed since they were last read, as a save in the web
        interface changes them. The Discord webhooks, grouping, templates and colours, the watched properties, the
        filters, the metadata services and the Jellyfin connection take effect at once; the notification queue,
        the grouped notifications waiting for their delay and the stored library carry over. The server, web
        interface and HTTPS settings and the database location take effect at the next start, and the log names
        the ones that changed.

        Returns whether new settings were applied. A file that does not validate, or settings a new Jellyfin or
        metadata client cannot be built from, are logged once and the running settings stay.
        """
        digest = self._config_digest()
        if digest in (self._applied_config_digest, self._refused_config_digest):
            return False
        try:
            new = ConfigurationValidator().load_and_validate_config(str(self.config_file))
        except SystemExit:
            self._refused_config_digest = digest
            self.logger.warning("The saved configuration does not validate, as logged above; the running settings stay")
            return False

        old = self.config
        jellyfin, metadata = self.jellyfin, self.metadata_service
        reconnect = new.jellyfin.connection_settings() != old.jellyfin.connection_settings()
        try:
            if reconnect:
                jellyfin = JellyfinAPI(new.jellyfin)
                try:
                    connected = await jellyfin.connect()
                except ConnectionError:
                    connected = False
                if not connected:
                    self.logger.warning(f"Jellyfin at {new.jellyfin.server_url} did not respond; the new connection "
                                        f"settings are in use and are checked again with every request")
            if new.metadata_services != old.metadata_services:
                metadata = MetadataService(new.metadata_services)
                await metadata.initialize(self.discord.session, self.db)
        except Exception as error:
            self._refused_config_digest = digest
            self.logger.error(f"The saved settings could not be applied ({error}); the running settings stay")
            return False

        self._applied_config_digest = digest
        self.config = new
        self.change_detector = ChangeDetector(new.notifications)
        self.discord.apply_settings(new.discord, new.jellyfin, new.templates, new.notifications)
        self.jellyfin = jellyfin
        if reconnect and self._runs_background_tasks:
            self._start_live_events()
        if metadata is not self.metadata_service:
            previous, self.metadata_service = self.metadata_service, metadata
            if previous:
                await previous.cleanup()

        at_restart = [name for name in ("server", "web_interface", "ssl") if getattr(old, name) != getattr(new, name)]
        if (old.database.path, old.database.wal_mode) != (new.database.path, new.database.wal_mode):
            at_restart.append("database")
        self.logger.info("Applied the saved settings" + (
            f"; the changes to {', '.join(at_restart)} take effect at the next start" if at_restart else ""))
        return True

    def _vacuum_due(self) -> bool:
        """Whether database.vacuum_interval_hours have passed since the database was last vacuumed."""
        return time.time() - self.last_vacuum > self.config.database.vacuum_interval_hours * 3600

    async def _load_service_state(self) -> None:
        """
        Load service state from database.

        This method loads persistent service state like last vacuum time
        and last sync time from the database to prevent NoneType errors
        in background tasks.
        """
        try:
            if not self.db:
                self.logger.warning("Database not initialized, using default state values")
                return

            # Load last vacuum time from database
            vacuum_time = await self.db.get_vacuum_timestamp()
            if vacuum_time is not None:
                self.last_vacuum = vacuum_time
                self.logger.debug(f"Loaded last vacuum time: {vacuum_time}")
            else:
                # Set to current time to prevent immediate vacuum on startup
                self.last_vacuum = time.time()
                self.logger.debug("No vacuum history found, using current time")

        except Exception as e:
            self.logger.warning(f"Failed to load service state: {e}")
            # Ensure we have safe defaults even if loading fails
            self.last_vacuum = time.time()

    async def _record_notification_stats(self, event_type: str, item_type: Optional[str],
                                         result: Dict[str, Any]) -> None:
        """
        Counts a notification in the web statistics; an item whose library is set not to announce counts only as
        filtered by its library, neither sent nor failed. A failure to count is logged and does not fail the webhook.

        Args:
            event_type: Type of event (new, upgraded, deleted)
            item_type: Type of media item (Movie, Episode, etc.)
            result: What DiscordNotifier.send_notification returned for the notification
        """
        if self.web_db is None:
            return

        try:
            if result.get("skipped"):
                await self.web_db.record_webhook_event("library_filtered", item_type)
                return
            await self.web_db.record_notification_event(event_type, item_type, bool(result.get("success")),
                                                        result.get("webhook_name"))
        except Exception as e:
            self.logger.warning(f"Failed to record notification stats: {e}")

    async def process_webhook(self, payload: WebhookPayload) -> Dict[str, Any]:
        """
        Process incoming webhook from Jellyfin media server.

        This is the main entry point for webhook processing. It handles the entire
        workflow from receiving a webhook payload to sending Discord notifications,
        including change detection, database updates, and error recovery.

        **Webhook Processing Pipeline:**
            1. Validate and extract media information from webhook payload
            2. Fetch additional metadata from Jellyfin API if needed
            3. Check database for existing item to detect changes vs new items
            4. Apply intelligent change detection for upgrade scenarios
            5. Update database with new/changed information
            6. Send appropriate Discord notifications based on content type
            7. Handle errors gracefully without breaking the service

        **Understanding the Workflow:**
            Not every webhook should result in a notification. The service needs
            to distinguish between:
            - New items that should always generate notifications
            - Updated items where only meaningful changes warrant notifications
            - Metadata-only updates that don't affect the user experience
            - Playback, user and other webhooks that are not library changes, which are ignored

        Args:
            payload (WebhookPayload): Validated webhook data from Jellyfin

        Returns:
            Dict[str, Any]: Processing result with details about the action taken

        Raises:
            HTTPException: If processing fails critically (rare - most errors are handled gracefully)

        Example:
            ```python
            # Webhook payload from Jellyfin
            payload = WebhookPayload(
                ItemId="abc123",
                Name="The Matrix",
                ItemType="Movie",
                NotificationType="ItemAdded"
            )

            # Process the webhook
            result = await webhook_service.process_webhook(payload)

            logger.info(f"Action: {result['action']}")  # "new_item", "upgraded_item" or "metadata_updated"
            logger.info(f"Item: {result['item_name']}")  # "The Matrix"
            ```

        Note:
            This method is designed to be resilient and should never crash the
            entire service. All errors are logged and handled gracefully.
        """
        if payload.NotificationType not in LIBRARY_NOTIFICATION_TYPES:
            self.logger.debug(f"Ignoring a {payload.NotificationType} webhook for {payload.Name}")
            return {
                "status": "ignored",
                "action": "not_a_library_change",
                "item_id": payload.ItemId,
                "item_name": payload.Name,
                "message": f"{payload.NotificationType} webhooks are not announced",
            }

        await self.apply_saved_settings()
        start_time = time.time()

        try:
            # Record that we received a webhook
            if self.web_db:
                await self.web_db.record_webhook_event("webhook_received", payload.ItemType)
            
            self.logger.debug(f"Processing webhook for {payload.Name} ({payload.ItemType}) - Event: {payload.NotificationType}")
            
            # Handle ItemDeleted notifications
            if payload.NotificationType == "ItemDeleted":
                return await self._handle_item_deleted(payload)
            
            # An ItemAdded webhook, or one from a template that sends no NotificationType; a deletion pending for
            # the same title makes it a possible upgrade or rename
            deletion_info = await self._check_pending_deletion(payload)
            if deletion_info:
                return await self._handle_potential_upgrade(payload, deletion_info)
            held = await self._hold_possible_replacement(payload)
            if held:
                return held
            return await self._process_item_added(payload)

        except Exception as e:
            processing_time = time.time() - start_time
            self.logger.error(f"Error processing webhook for {payload.Name}: {e}", exc_info=True)
            
            # Record webhook failure
            if self.web_db:
                await self.web_db.record_webhook_event("webhook_failed", payload.ItemType)
            
            return {
                "status": "error",
                "action": "processing_failed",
                "item_id": payload.ItemId,
                "item_name": payload.Name,
                "message": str(e),
                "processing_time": round(processing_time, 3)
            }

    async def trigger_manual_sync(self) -> Dict[str, Any]:
        """
        Starts a library sync in the background and returns at once; a full sync takes minutes on a large library.
        Returns status "success" when the sync starts, or "warning" when one is already running.
        """
        if self.sync_in_progress or (self.manual_sync_task and not self.manual_sync_task.done()):
            self.logger.warning("Manual sync requested but sync already in progress")
            return {
                "status": "warning",
                "message": "Library sync already in progress",
                "sync_in_progress": True
            }

        self.logger.info("Manual library sync triggered by administrator")
        self.manual_sync_task = asyncio.create_task(self._run_manual_sync())
        return {"status": "success", "message": "Library sync started", "sync_in_progress": True}

    async def _run_manual_sync(self) -> None:
        result = await self.sync_jellyfin_library(background=False)
        self.logger.info(f"Manual sync completed with status: {result.get('status', 'unknown')}")

    async def health_check(self) -> Dict[str, Any]:
        """
        Perform comprehensive health check of all service components.

        This method tests the health and connectivity of all major service
        components to provide insight into service status. It's designed for
        monitoring and troubleshooting purposes.

        **Health Check Components:**
            - Jellyfin API connectivity and authentication
            - Database accessibility and performance
            - Discord webhook configuration and connectivity
            - Metadata service availability (if enabled)
            - Service operational status (sync status, etc.)

        **Health Status Levels:**
            - healthy: All components functioning normally
            - degraded: Some non-critical components have issues
            - unhealthy: Critical components are failing

        This gives us better visibility into what's working and what isn't.

        Returns:
            Dict[str, Any]: Comprehensive health status including:
                - status: Overall health (healthy, degraded, error)
                - timestamp: When the check was performed
                - components: Individual component health details
                - Service operational status (sync status, etc.)

        Example:
            ```python
            health = await service.health_check()
            logger.info(f"Service is {health['status']}")

            # Check individual components
            if health['components']['database']['status'] != 'healthy':
                logger.warning("Database issues detected!")
            ```
        """
        try:
            health_data = {
                "status": "healthy",  # Assume healthy until proven otherwise
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "components": {}
            }

            # Check Jellyfin connectivity
            try:
                jellyfin_connected = await self.jellyfin.is_connected()
                if jellyfin_connected:
                    # Get additional Jellyfin info if connected
                    jellyfin_info = await self.jellyfin.get_system_info()
                    health_data["components"]["jellyfin"] = {
                        "status": "healthy",
                        "connected": True,
                        "server_name": jellyfin_info.get("ServerName", "Unknown"),
                        "version": jellyfin_info.get("Version", "Unknown")
                    }
                else:
                    health_data["components"]["jellyfin"] = {
                        "status": "unhealthy",
                        "connected": False,
                        "error": "Cannot connect to Jellyfin server"
                    }
                    health_data["status"] = "unhealthy"
            except Exception as e:
                health_data["components"]["jellyfin"] = {
                    "status": "error",
                    "connected": False,
                    "error": str(e)
                }
                health_data["status"] = "unhealthy"

            # Check database health
            try:
                db_stats = await self.db.get_stats()
                health_data["components"]["database"] = {
                    "status": "healthy",
                    "total_items": db_stats.get("total_items", 0),
                    "db_size_mb": db_stats.get("db_size_mb", 0),
                    "wal_mode": db_stats.get("wal_mode", False)
                }
            except Exception as e:
                health_data["components"]["database"] = {
                    "status": "error",
                    "error": str(e)
                }
                if health_data["status"] == "healthy":
                    health_data["status"] = "degraded"

            # Check Discord webhook status
            try:
                enabled_webhooks = self.discord.get_webhook_status()["configured_webhooks"]
                health_data["components"]["discord"] = {
                    "status": "healthy" if enabled_webhooks else "warning",
                    "enabled_webhooks": enabled_webhooks
                }
            except Exception as e:
                health_data["components"]["discord"] = {
                    "status": "error",
                    "error": str(e)
                }
                if health_data["status"] == "healthy":
                    health_data["status"] = "degraded"

            # Check metadata service status (non-critical)
            try:
                if self.metadata_service and self.metadata_service.enabled:
                    health_data["components"]["metadata_services"] = {
                        "status": "healthy",
                        "enabled": True,
                        "cache_duration_hours": self.metadata_service.cache_duration_hours
                    }
                else:
                    health_data["components"]["metadata_services"] = {
                        "status": "disabled",
                        "enabled": False
                    }
            except Exception as e:
                health_data["components"]["metadata_services"] = {
                    "status": "error",
                    "error": str(e)
                }
                # Metadata service errors don't affect overall health

            # Add service operational status
            health_data["service_status"] = {
                "sync_in_progress": self.sync_in_progress,
                "initial_sync_complete": self.initial_sync_complete,
                "server_was_offline": self.server_was_offline,
                "uptime_seconds": round(time.time() - self._start_time, 2)
            }

            return health_data

        except Exception as e:
            self.logger.error(f"Health check failed: {e}")
            return {
                "status": "error",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "error": str(e),
                "message": "Health check system failure"
            }

    async def get_service_stats(self) -> Dict[str, Any]:
        """
        Get detailed service statistics for monitoring and diagnostics.

        This method collects detailed statistics from all components to provide
        a complete picture of service operation. It's useful for monitoring,
        debugging, and capacity planning.

        **Statistics Collection Strategy:**
            We collect stats from each component separately and handle errors
            gracefully. If one component fails to provide stats, we still
            return statistics from the others with an error indicator.

        Returns:
            Dict[str, Any]: Detailed service statistics including:
                - service: Version, uptime, and operational status
                - database: Item counts, performance metrics
                - webhooks: Configuration and status information
                - jellyfin: Connection status and server information

        Example:
            ```python
            stats = await service.get_service_stats()

            logger.info(f"Service uptime: {stats['service']['uptime_seconds']} seconds")
            logger.info(f"Database items: {stats['database']['total_items']}")
            logger.info(f"Jellyfin connected: {stats['jellyfin']['connected']}")
            ```
        """
        try:
            # Calculate uptime since service started
            uptime_seconds = time.time() - getattr(self, '_start_time', time.time())

            stats = {
                "service": {
                    "version": __version__,
                    "uptime_seconds": round(uptime_seconds, 2),
                    "sync_in_progress": self.sync_in_progress,
                    "initial_sync_complete": self.initial_sync_complete
                }
            }

            # Get database statistics
            try:
                db_stats = await self.db.get_stats()
                stats["database"] = db_stats
            except Exception as e:
                self.logger.warning(f"Could not get database stats: {e}")
                stats["database"] = {"error": str(e)}

            # Get webhook configuration and status
            try:
                webhook_status = self.discord.get_webhook_status()
                stats["webhooks"] = webhook_status
            except Exception as e:
                self.logger.warning(f"Could not get webhook status: {e}")
                stats["webhooks"] = {"error": str(e)}
            
            # Get Discord notification queue statistics
            try:
                queue_stats = self.discord.get_queue_stats()
                stats["notification_queue"] = queue_stats
            except Exception as e:
                self.logger.warning(f"Could not get queue stats: {e}")
                stats["notification_queue"] = {"error": str(e)}

            # Get Jellyfin connection status
            try:
                jellyfin_connected = await self.jellyfin.is_connected()
                stats["jellyfin"] = {
                    "connected": jellyfin_connected,
                    "server_url": self.config.jellyfin.server_url,
                    "server_was_offline": self.server_was_offline
                }
            except Exception as e:
                self.logger.warning(f"Could not get Jellyfin status: {e}")
                stats["jellyfin"] = {"error": str(e)}

            return stats

        except Exception as e:
            self.logger.error(f"Error getting service stats: {e}")
            return {"error": str(e)}

    async def send_server_status_notification(self, is_online: bool, error: Optional[Exception] = None,
                                              offline_since: Optional[float] = None) -> None:
        """
        Send server status notification to Discord.

        Args:
            is_online: Whether the server is currently online
            error: Optional error that caused offline status
            offline_since: For a server back online, when it was first seen offline, as time.time()
        """
        try:
            # Gather health data
            health_data = None
            server_info = None
            queue_status = None

            if is_online:
                # Current health status; the notification goes out without it when it cannot be read
                try:
                    health_data = await self.health_check()
                except Exception as e:
                    self.logger.warning(f"Could not get health status: {e}")

                # Get server information
                try:
                    server_info = await self.jellyfin.get_system_info()
                except Exception as e:
                    self.logger.warning(f"Could not get server info: {e}")

                # Notifications waiting out a Discord rate limit
                queue_status = {"total": self.discord.notification_queue.qsize()}

            # How long the server was down, for a notification that it is back
            downtime_duration = None
            if is_online and offline_since is not None:
                duration_seconds = time.time() - offline_since
                hours = int(duration_seconds // 3600)
                minutes = int((duration_seconds % 3600) // 60)
                downtime_duration = f"{hours}h {minutes}m" if hours > 0 else f"{minutes} minutes"

            # Prepare template data with all the enhanced fields
            template_data = {
                # Basic fields (existing)
                "is_online": is_online,
                "jellyfin_url": self.config.jellyfin.public_base_url,
                "timestamp": datetime.now(timezone.utc).isoformat(),

                # Enhanced fields (new)
                "health_data": health_data,
                "server_info": server_info,
                "downtime_duration": downtime_duration,
                "error_details": None if is_online else self._outage_reason(error),
                "error_type": type(error).__name__ if error else None,
                "next_check": None if is_online else int(time.time()) + BACKGROUND_ROUND_SECONDS,
                "server_name": (server_info or {}).get("ServerName") or self.jellyfin.server_name,
                "queue_status": queue_status
            }

            # Send notification using the template
            await self.discord.send_server_status(template_data)

        except Exception as e:
            self.logger.error(f"Failed to send server status notification: {e}")

    def _outage_reason(self, error: Optional[BaseException]) -> str:
        """Why Jellyfin cannot be reached, in plain words, with the address Jellynouncer tried, such as "Connection
        refused at jellyfin:8096"; "No answer" when the reason is unknown."""
        reason = connection_failure_reason(error) if error is not None else "No answer"
        return f"{reason} at {urlparse(self.config.jellyfin.server_url).netloc}"

    async def _check_server_status(self) -> None:
        """Sends a server status notification when Jellyfin goes offline, and when it comes back, with how long it
        was down. A connection check that raises counts as offline; the offline notification gives the error the
        check raised, or else the one the Jellyfin client kept from its check."""
        failure: Optional[BaseException] = None
        try:
            is_connected = await self.jellyfin.is_connected()
        except Exception as error:
            self.logger.debug(f"Connection check failed: {error}")
            is_connected, failure = False, error

        if not is_connected and not self.server_was_offline:
            self.logger.warning("Jellyfin server appears to be offline")
            self.server_was_offline = True
            self.offline_since = time.time()
            await self.send_server_status_notification(is_online=False,
                                                       error=failure or self.jellyfin.last_connection_error)
        elif is_connected and self.server_was_offline:
            self.logger.info("Jellyfin server is back online")
            self.server_was_offline = False
            offline_since, self.offline_since = self.offline_since, None
            await self.send_server_status_notification(is_online=True, offline_since=offline_since)

    async def background_tasks(self) -> None:
        """
        Run background maintenance tasks.

        This method runs indefinitely and performs periodic maintenance
        tasks to keep the service healthy and performant. It's designed
        to run as a background task alongside webhook processing.

        **Background Tasks:**
            - Periodic library synchronization with Jellyfin
            - Database maintenance (VACUUM, cleanup)
            - Connection health monitoring
            - Performance optimization tasks

        **Task Scheduling:**
            Tasks are scheduled based on time intervals and system load.
            Critical tasks run more frequently, while maintenance tasks
            run during low-activity periods.

        Note:
            This method runs indefinitely until the service is shut down.
            All errors are caught and logged to prevent the background
            tasks from crashing the main service.
        """
        self.logger.info("Starting background maintenance tasks")
        self._runs_background_tasks = True
        self._start_live_events()
        # A sync this service was running when it stopped left its progress record behind
        await self.db.clear_sync_progress()
        await self._check_initial_sync()

        while not self.shutdown_event.is_set():
            try:
                await self.apply_saved_settings()

                # Task 1: the library sync - the items Jellyfin saved since the last complete pass every
                # database.sync_interval_minutes, and a full check once a day from database.full_sync_hour; a
                # first sync that did not run through is tried again at the same interval until it does
                if not self.sync_in_progress and not self.initial_sync_complete:
                    if self._initial_sync_due(datetime.now().astimezone()):
                        await self._perform_initial_sync()
                elif not self.sync_in_progress:
                    try:
                        changes_since, last_full_check = await self.db.sync_marks()
                        kind = next_sync_pass(datetime.now().astimezone(), changes_since, last_full_check,
                                              self._last_pass_ended, self.config.database.sync_interval_minutes,
                                              self.config.database.full_sync_hour)
                        if kind:
                            self.logger.info(f"Starting a {kind} library sync pass")
                            result = await self.sync_jellyfin_library(
                                background=True, changed_since=changes_since if kind == CHANGES else None)
                            self.logger.info(f"Library sync pass ended: {result.get('status', 'unknown')}")
                            self._last_pass_ended = datetime.now().astimezone()
                    except Exception as e:
                        self.logger.error(f"Background sync failed: {e}")
                
                # Task 2: Update Jellyfin stats periodically (every 30 minutes)
                stats_interval = 30 * 60  # 30 minutes in seconds
                last_stats_update = getattr(self, '_last_stats_update', 0.0)
                if not isinstance(last_stats_update, (int, float)):
                    last_stats_update = 0.0
                    self._last_stats_update = 0.0
                
                time_since_last_stats = time.time() - last_stats_update
                
                if time_since_last_stats > stats_interval:
                    try:
                        self.logger.debug("Updating Jellyfin server stats...")
                        stats = await self.jellyfin.get_server_stats()
                        if stats and self.db:
                            await self.db.save_jellyfin_stats(stats)
                            self.logger.debug(f"Updated Jellyfin stats: {stats.get('total_items', 0)} items")
                            self._last_stats_update = time.time()
                    except Exception as e:
                        self.logger.warning(f"Failed to update Jellyfin stats: {e}")

                # Task 3: Database maintenance every database.vacuum_interval_hours
                if not isinstance(self.last_vacuum, (int, float)) or self.last_vacuum is None:
                    self.logger.warning("last_vacuum was None or invalid, resetting to current time")
                    self.last_vacuum = time.time()

                if self._vacuum_due():
                    self.logger.info("Starting scheduled database maintenance")
                    try:
                        if await self.db.vacuum_database():
                            await self.db.update_vacuum_timestamp()  # Update in database too
                            self.last_vacuum = time.time()
                            self.logger.info("Database maintenance completed successfully")
                        else:
                            self.logger.warning("Database maintenance completed with warnings")
                    except Exception as e:
                        self.logger.error(f"Database maintenance failed: {e}")

                # Task 4: Jellyfin connectivity monitoring
                await self._check_server_status()

                # Task 5: announce the deletions that have lasted, and remove the deleted items kept past their
                # retention period
                await self.announce_lasting_deletions()
                await self.purge_retained_deletions()

                await asyncio.sleep(BACKGROUND_ROUND_SECONDS)

            except Exception as e:
                self.logger.error(f"Background task error: {e}", exc_info=True)
                await asyncio.sleep(60)  # Wait 1 minute before retrying

        self.logger.info("Background tasks stopped - service is shutting down")
    
    async def _whole_where_stale(self, items: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], set]:
        """A full pass's batch with the items whose stored whole copy is missing or has another Etag read whole again
        from Jellyfin, and the ids of the items read whole."""
        stored = await self.db.stored_whole_etags([item['Id'] for item in items if item.get('Id')])
        stale = [item['Id'] for item in items
                 if item.get('Id') and (item.get('Etag') is None or stored.get(item['Id']) != item['Etag'])]
        if not stale:
            return items, set()
        whole = {item['Id']: item for item in await self.jellyfin.get_items_whole(stale)}
        return [whole.get(item.get('Id'), item) for item in items], set(whole)

    async def _store_items_the_pass_missed(self, seen_ids: set, started_at: datetime) -> None:
        """Looks for every stored item a complete full pass did not read, marked deleted or not, in Jellyfin's library
        listing read again with ids only: paging by offset through a library that changes during the pass reads some
        items twice and others not at all. Each one the listing still includes is read whole, stored and added to
        seen_ids, so reconciling marks deleted only the items the library no longer lists, among them a record
        Jellyfin keeps but leaves out of the listing, such as a second record of a season."""
        unseen = await self.db.unseen_stored_ids(seen_ids, started_at)
        if not unseen:
            return
        missed = await self.jellyfin.get_listed_ids(unseen)
        found = await self.jellyfin.get_items_whole(sorted(missed)) if missed else []
        stored = []
        for item_data in found:
            seen_ids.add(item_data["Id"])
            db_item = await self._convert_item_safe(item_data)
            if db_item is not None:
                db_item.hold_whole_item(item_data)
                stored.append(db_item)
        if stored:
            await self.db.save_items_batch(stored)
        if found:
            self.logger.info(f"{len(found):,} of the {len(unseen):,} stored items the pass did not read are still in "
                             "Jellyfin's library and are stored again")

    async def _convert_item_safe(self, item_data: Dict[str, Any]):
        """
        Safely convert Jellyfin API item to DatabaseItem for efficient sync storage.
        
        This wrapper method ensures that conversion errors don't crash the batch
        processing and provides detailed error information for debugging.
        Uses DatabaseItem for efficient storage during syncs.
        
        Args:
            item_data: Raw item data from Jellyfin API
            
        Returns:
            DatabaseItem if conversion successful, None if failed
        """
        try:
            # Use the optimized DatabaseItem conversion for syncs
            return await self.jellyfin.convert_to_database_item(item_data)
        except Exception as e:
            # Log the error with item details for debugging
            item_id = item_data.get('Id', 'unknown')
            item_name = item_data.get('Name', 'unknown')
            item_type = item_data.get('Type', 'unknown')
            
            self.logger.debug(
                f"Failed to convert item {item_name} (ID: {item_id}, Type: {item_type}): {e}"
            )
            return None

    async def _libraries(self, max_age: float = LIBRARY_CACHE_SECONDS) -> list:
        """Jellyfin's libraries, read again when the list read last is over max_age seconds old; when they cannot be
        read, the last list read, or none."""
        if self._library_cache is None or time.time() - self._library_cache[0] > max_age:
            try:
                self._library_cache = (time.time(), await self.jellyfin.get_libraries())
            except Exception as e:
                self.logger.warning(f"Could not read Jellyfin's libraries: {e}")
                return self._library_cache[1] if self._library_cache else []
        return self._library_cache[1]

    async def _ancestor_ids(self, item_id: str) -> list:
        """The ids of the item's ancestors in Jellyfin; none when they cannot be read."""
        try:
            return await self.jellyfin.get_ancestor_ids(item_id)
        except Exception as e:
            self.logger.warning(f"Could not read the ancestors of item {item_id} from Jellyfin: {e}")
            return []

    async def _place_in_library(self, item) -> None:
        """Sets the item's library_id and library_name from the library whose folder holds its file, or else from
        the library among its ancestors in Jellyfin, which places an item without a file of its own such as a season
        without a folder. When neither places it, the libraries are read again if the list is over
        LIBRARY_MISS_SECONDS old and both are tried once more; an item still in no library is left as it is."""
        path = getattr(item, "file_path", None)
        libraries = await self._libraries()
        library = library_of(path, libraries)
        if library is None:
            ancestors = await self._ancestor_ids(item.item_id)
            library = library_among(ancestors, libraries)
            if library is None:
                libraries = await self._libraries(max_age=LIBRARY_MISS_SECONDS)
                library = library_of(path, libraries) or library_among(ancestors, libraries)
        if library:
            item.library_id, item.library_name = library["id"], library["name"]

    def _start_live_events(self) -> None:
        """Listens to Jellyfin's library events with the current Jellyfin settings while jellyfin.live_events is on;
        ends the listener already running."""
        if self.live_events_task and not self.live_events_task.done():
            self.live_events_task.cancel()
        self.live_events_task = None
        if self.config.jellyfin.live_events:
            listener = LiveEvents(self.config.jellyfin, self.config.server.data_dir, self._library_items_added,
                                  self.logger)
            self.live_events_task = asyncio.create_task(listener.run(self.shutdown_event))

    async def _library_items_added(self, item_ids: List[str]) -> None:
        """Announces each item a library event reports added whose kind the Webhook plugin never sends."""
        for item in await self.jellyfin.get_items_of_kinds(item_ids, UNSENT_KINDS):
            await self._announce_found(item["Id"], item.get("Name"), item.get("Type"))

    async def _announce_found(self, item_id: str, name: Optional[str], kind: str) -> None:
        """Processes an item of a kind the Webhook plugin never sends as a webhook's ItemAdded, which stores it and
        announces it when it is new; an item already being announced from the other source is left to that one."""
        if item_id in self._announcing:
            return
        self._announcing.add(item_id)
        try:
            await self.process_webhook(WebhookPayload(ItemId=item_id, Name=name or item_id, ItemType=kind,
                                                      NotificationType="ItemAdded"))
        finally:
            self._announcing.discard(item_id)

    async def _unstored_unsent(self, items: list) -> list:
        """The items of the kinds the Webhook plugin never sends that the database does not hold."""
        return [item for item in items
                if item.item_type in UNSENT_KINDS and await self.db.get_item(item.item_id) is None]

    async def sync_jellyfin_library(self, background: bool = False,
                                    changed_since: Optional[datetime] = None) -> Dict[str, Any]:
        """
        Synchronize the Jellyfin library to the local database using streaming batch processing: every item (a full
        pass), or with changed_since only the items Jellyfin saved since then (a changes pass). A full pass that read
        and stored the whole library without an error marks the stored items it did not see as deleted; a changes
        pass marks none. Either kind, when complete, moves the point the next changes pass reads from to when it
        began; an incomplete one leaves it, so the next pass reads the window again.

        This method performs a complete sync of the Jellyfin library using a producer-consumer
        pattern that streams batches from the API while concurrently processing them to the
        database. This provides optimal memory usage and performance for large libraries.

        **Streaming Architecture:**
            - Producer task: Fetches batches from Jellyfin API and queues them
            - Consumer task: Processes queued batches and saves to database
            - Concurrent execution with configurable queue size for backpressure
            - Memory-efficient: Only a few batches in memory at once

        **Enhanced Performance:**
            - Overlapping network I/O (API fetch) with database I/O (batch save)
            - True streaming: No accumulation of all items in memory
            - Real-time progress logging shows fetch and save operations
            - Partial progress saved even if sync fails midway

        **Background vs Foreground Sync:**
            - Background: Doesn't block webhook processing (for periodic syncs)
            - Foreground: Blocks webhook processing (for initial setup)

        Args:
            background (bool): Whether to run sync in background mode.
                Background syncs don't block webhook processing.

        Returns:
            Dict[str, Any]: Sync results including status, items processed, and timing

        Example:
            ```python
            # Perform initial sync (blocks webhooks)
            result = await service.sync_jellyfin_library(background=False)

            # Periodic sync (non-blocking)
            result = await service.sync_jellyfin_library(background=True)

            logger.info(f"Sync status: {result['status']}")
            logger.info(f"Items processed: {result['items_processed']}")
            ```

        Note:
            This streaming implementation is suitable for libraries with millions of items,
            providing consistent memory usage regardless of library size.
        """
        # Initialize timing variable
        sync_start_time = time.time()

        # Prevent multiple syncs from running simultaneously
        if self.sync_in_progress:
            self.logger.warning("Library sync already in progress - skipping")
            return {
                "status": "skipped",
                "message": "Sync already in progress",
                "items_processed": 0,
                "total_items": 0,
                "errors": 0,
                "processing_time": 0
            }

        try:
            # Set sync state flags
            self.sync_in_progress = True
            self.is_background_sync = background

            if changed_since is not None:
                sync_type = "changes"
            else:
                sync_type = "background" if background else ("manual" if self.initial_sync_complete else "initial")
            sync_started_at = datetime.fromtimestamp(sync_start_time, timezone.utc)
            self.logger.info(f"Starting {sync_type} library sync...")
            # A pass after the first complete one announces the new items of the kinds the Webhook plugin never sends
            announce_found = (await self.db.sync_marks())[0] is not None

            # Check Jellyfin connectivity before starting
            if not await self.jellyfin.is_connected():
                self.logger.error("Cannot sync: Jellyfin server is not accessible")
                return {
                    "status": "error",
                    "message": "Jellyfin server not accessible",
                    "items_processed": 0,
                    "total_items": 0,
                    "errors": 0,
                    "processing_time": round(time.time() - sync_start_time, 2)
                }

            await self.db.record_sync_progress(sync_type, sync_started_at, 0, 0)

            # Use adaptive batch sizing (will be determined based on library size)
            # API will automatically select optimal batch size
            self.logger.info("Starting streaming sync with adaptive batch sizing")

            # Create async queue for producer-consumer pattern
            # Queue size of 20 provides plenty of headroom for API requests without overloading memory
            batch_queue = asyncio.Queue(maxsize=20)
            
            # Shared state for tracking progress (thread-safe via asyncio)
            sync_state = {
                'total_items': 0,
                'items_fetched': 0,
                'items_processed': 0,
                'batch_errors': 0,
                'total_individual_errors': 0,
                'new_items': 0,
                'updated_items': 0,
                'producer_done': False,
                'consumer_done': False,
                'fatal_error': '',  # Empty string instead of None for type consistency
                'should_stop': False,  # Early exit flag for high error rates
                'batch_size': 200  # Default, will be updated
            }
            
            # Initialize progress display (will be set once we know total items)
            progress_display = None

            # The id of every item the sync reads from Jellyfin
            seen_ids: set = set()
            
            # Error threshold for early exit (stop if more than 10% of items fail)
            error_threshold_percent = 10
            consecutive_batch_error_limit = 3
            
            async def producer():
                """Fetch batches from Jellyfin API and queue them for processing."""
                nonlocal progress_display  # Declare nonlocal at the start of the function
                batch_num = 0
                try:
                    async for batch_items, total_count in self.jellyfin.get_items_stream(changed_since=changed_since):
                        batch_num += 1
                        sync_state['total_items'] = total_count
                        sync_state['items_fetched'] += len(batch_items)
                        sync_state['batch_size'] = len(batch_items)  # Update batch size
                        seen_ids.update(item['Id'] for item in batch_items if item.get('Id'))
                        
                        # Initialize progress display on first batch
                        if batch_num == 1 and progress_display is None:
                            progress_display = SyncProgressDisplay(
                                total_items=total_count,
                                batch_size=len(batch_items),
                                sync_type=sync_type,
                                logger=self.logger,
                                console_only=True  # Progress bars only in console, not log files
                            )
                            progress_display.log_sync_start()
                        
                        # Update progress display instead of basic logging
                        if progress_display:
                            progress_display.log_batch_progress(
                                batch_num=batch_num,
                                items_in_batch=len(batch_items),
                                total_fetched=sync_state['items_fetched'],
                                items_processed=sync_state['items_processed'],
                                errors=sync_state['total_individual_errors'],
                                new_items=sync_state.get('new_items', 0),
                                updated_items=sync_state.get('updated_items', 0)
                            )
                        else:
                            # Fallback to basic logging
                            self.logger.info(
                                f"Fetched batch {batch_num} from API: {len(batch_items)} items "
                                f"(total fetched: {sync_state['items_fetched']}/{total_count})"
                            )
                        
                        # Check if we should stop due to high error rate
                        if sync_state['should_stop']:
                            self.logger.warning("Producer stopping early due to high error rate")
                            break
                        
                        # Queue the batch for processing
                        await batch_queue.put((batch_num, batch_items))
                        
                    # Signal completion
                    await batch_queue.put(None)
                    sync_state['producer_done'] = True
                    self.logger.info(f"API fetch completed: {sync_state['items_fetched']} total items fetched")
                    
                except Exception as e:
                    self.logger.error(f"Producer task failed: {connection_failure_reason(e)}")
                    sync_state['fatal_error'] = connection_failure_reason(e)
                    # Signal error to consumer
                    await batch_queue.put(None)
                    sync_state['producer_done'] = True
            
            async def consumer():
                """Process batches from queue and save to database."""
                nonlocal progress_display  # Declare nonlocal at the start of the function
                consecutive_batch_errors = 0
                try:
                    while True:
                        # Get batch from queue
                        batch_data = await batch_queue.get()
                        
                        # Check for completion signal
                        if batch_data is None:
                            break
                            
                        batch_num, batch_items = batch_data
                        batch_start_time = time.time()
                        
                        # Don't log processing here, it's handled by progress display
                        self.logger.debug(
                            f"Processing batch {batch_num}: {len(batch_items)} items "
                            f"(queue size: {batch_queue.qsize()})"
                        )
                        
                        try:
                            # A changes pass read every item whole; a full pass reads whole again the items whose
                            # stored whole copy is missing or out of date
                            if changed_since is None:
                                batch_items, whole_ids = await self._whole_where_stale(batch_items)
                            else:
                                whole_ids = {item.get('Id') for item in batch_items}

                            # Convert API data to DatabaseItem objects in parallel for speed
                            db_items = []
                            conversion_errors = 0
                            failed_items = []
                            
                            # Time the conversion process
                            conversion_start_time = time.time()
                            
                            # Create conversion tasks for parallel processing
                            conversion_tasks = []
                            for item_data in batch_items:
                                # Create task with item data for error tracking
                                task = asyncio.create_task(self._convert_item_safe(item_data))
                                conversion_tasks.append((task, item_data))
                            
                            # Wait for all conversions to complete
                            results = await asyncio.gather(*[task for task, _ in conversion_tasks], return_exceptions=True)
                            
                            conversion_time = time.time() - conversion_start_time
                            
                            # Process results
                            for (task, item_data), result in zip(conversion_tasks, results):
                                if isinstance(result, Exception):
                                    item_id = item_data.get('Id', 'unknown')
                                    item_name = item_data.get('Name', 'unknown')
                                    failed_items.append((item_id, item_name, str(result)))
                                    conversion_errors += 1
                                    sync_state['total_individual_errors'] += 1
                                elif result is not None:
                                    if item_data.get('Id') in whole_ids:
                                        result.hold_whole_item(item_data)
                                    db_items.append(result)
                            
                            # Log conversion errors if any
                            if failed_items:
                                self.logger.warning(
                                    f"Batch {batch_num}: {conversion_errors} items failed conversion"
                                )
                                # Log first few failed items for debugging
                                for item_id, item_name, error in failed_items[:3]:
                                    self.logger.debug(
                                        f"  - Failed item: {item_name} (ID: {item_id}): {error}"
                                    )
                                if len(failed_items) > 3:
                                    self.logger.debug(f"  ... and {len(failed_items) - 3} more")
                            
                            # Log conversion performance
                            if db_items:
                                conv_time_ms = conversion_time * 1000
                                conv_per_item_ms = conv_time_ms / len(db_items) if db_items else 0
                                self.logger.debug(
                                    f"DatabaseItem conversion for {len(db_items)} items: "
                                    f"Total: {conv_time_ms:.1f}ms, "
                                    f"Avg: {conv_per_item_ms:.2f}ms/item"
                                )
                            
                            # Pre-generate content hashes to measure performance
                            # This triggers the lazy hash calculation before database save
                            # Note: We don't parallelize this because:
                            # 1. Our hash data is <2KB (below GIL release threshold of 2047 bytes)
                            # 2. Blake2b is already very fast for small data
                            # 3. Database I/O is the actual bottleneck
                            if db_items:
                                hash_start_time = time.time()
                                hash_generation_times = []
                                
                                for item in db_items:
                                    try:
                                        item_hash_start = time.time()
                                        # Access the property to trigger hash generation
                                        _ = item.content_hash
                                        item_hash_time = time.time() - item_hash_start
                                        hash_generation_times.append(item_hash_time)
                                    except Exception as e:
                                        self.logger.debug(f"Hash generation failed for {item.name}: {e}")
                                
                                total_hash_time = time.time() - hash_start_time
                                
                                # Log hash generation performance statistics
                                if hash_generation_times:
                                    avg_hash_time_ms = (sum(hash_generation_times) / len(hash_generation_times)) * 1000
                                    max_hash_time_ms = max(hash_generation_times) * 1000
                                    total_hash_time_ms = total_hash_time * 1000
                                    hashes_per_second = len(hash_generation_times) / total_hash_time if total_hash_time > 0 else 0
                                    
                                    self.logger.debug(
                                        f"Hash generation stats for {len(db_items)} items: "
                                        f"Total: {total_hash_time_ms:.1f}ms, "
                                        f"Avg: {avg_hash_time_ms:.2f}ms/item, "
                                        f"Max: {max_hash_time_ms:.2f}ms, "
                                        f"Rate: {hashes_per_second:.0f} hashes/sec"
                                    )
                            
                            # New items of the kinds the Webhook plugin never sends are left out of the save and
                            # announced after it, which stores them
                            found = await self._unstored_unsent(db_items) if announce_found else []
                            to_save = [item for item in db_items if item not in found]

                            # Save batch to database with timing
                            if to_save:
                                db_save_start = time.time()
                                batch_results = await self.db.save_items_batch(to_save)
                                db_save_time = time.time() - db_save_start

                                # Check if entire batch failed
                                if batch_results['failed'] == len(to_save) and batch_results['successful'] == 0:
                                    sync_state['batch_errors'] += 1
                                    sync_state['total_individual_errors'] += batch_results['failed']
                                    consecutive_batch_errors += 1
                                    
                                    self.logger.error(
                                        f"Batch {batch_num}: ENTIRE BATCH FAILED - "
                                        f"likely schema mismatch or database issue. "
                                        f"{batch_results['failed']} items could not be saved."
                                    )
                                    
                                    # Check for consecutive batch failures
                                    if consecutive_batch_errors >= consecutive_batch_error_limit:
                                        self.logger.error(
                                            f"Stopping sync: {consecutive_batch_errors} consecutive batches failed completely"
                                        )
                                        sync_state['should_stop'] = True
                                        sync_state['fatal_error'] = f"Too many consecutive batch failures: {consecutive_batch_errors}"
                                        break
                                else:
                                    # Reset consecutive error counter on successful batch
                                    if batch_results['successful'] > 0:
                                        consecutive_batch_errors = 0
                                    
                                    # Update progress
                                    sync_state['items_processed'] += batch_results['successful']
                                    sync_state['total_individual_errors'] += batch_results['failed']
                                    
                                    # Track new vs updated items
                                    if 'new' in batch_results:
                                        sync_state['new_items'] += batch_results['new']
                                    if 'updated' in batch_results:
                                        sync_state['updated_items'] += batch_results['updated']
                                    
                                    batch_time = time.time() - batch_start_time
                                    
                                    # Log batch save completion with breakdown
                                    self.logger.debug(
                                        f"Batch {batch_num} saved to database: "
                                        f"{batch_results['successful']}/{len(to_save)} items "
                                        f"(Total: {batch_time:.2f}s, DB: {db_save_time:.2f}s)"
                                    )
                                    
                                    # Log performance breakdown if timing data is available
                                    if 'total_hash_time' in locals() and 'conversion_time' in locals():
                                        hash_percent = (total_hash_time / batch_time) * 100 if batch_time > 0 else 0
                                        db_percent = (db_save_time / batch_time) * 100 if batch_time > 0 else 0
                                        conversion_percent = (conversion_time / batch_time) * 100 if batch_time > 0 else 0
                                        other_percent = 100 - hash_percent - db_percent - conversion_percent
                                        
                                        self.logger.debug(
                                            f"Batch {batch_num} performance breakdown: "
                                            f"Conversion: {conversion_percent:.1f}%, "
                                            f"Hashing: {hash_percent:.1f}%, "
                                            f"DB Save: {db_percent:.1f}%, "
                                            f"Other: {other_percent:.1f}%"
                                        )
                                    
                                    # Log failures if any
                                    if batch_results['failed'] > 0:
                                        self.logger.warning(
                                            f"Batch {batch_num}: {batch_results['failed']} items failed to save"
                                        )
                            elif not db_items:
                                # All items in batch failed conversion
                                self.logger.warning(f"Batch {batch_num}: All {len(batch_items)} items failed conversion")
                                sync_state['batch_errors'] += 1
                                consecutive_batch_errors += 1
                                
                                # Check for consecutive failures
                                if consecutive_batch_errors >= consecutive_batch_error_limit:
                                    self.logger.error(
                                        f"Stopping sync: {consecutive_batch_errors} consecutive batches failed completely"
                                    )
                                    sync_state['should_stop'] = True
                                    sync_state['fatal_error'] = f"Too many consecutive batch failures: {consecutive_batch_errors}"
                                    break

                            for item in found:
                                await self._announce_found(item.item_id, item.name, item.item_type)

                            # Progress is now handled by the progress display in producer
                            # Just update the progress display reference if needed
                            if progress_display and batch_num % 5 == 0:
                                # Update cumulative stats in progress display
                                progress_display.items_processed = sync_state['items_processed']
                                progress_display.errors = sync_state['total_individual_errors']
                                progress_display.new_items = sync_state.get('new_items', 0)
                                progress_display.updated_items = sync_state.get('updated_items', 0)
                                
                                # Check error rate and stop if too high
                                if sync_state['items_processed'] > 100:  # Only check after processing some items
                                    error_rate = (sync_state['total_individual_errors'] / sync_state['items_processed']) * 100
                                    if error_rate > error_threshold_percent:
                                        self.logger.error(
                                            f"Stopping sync: Error rate {error_rate:.1f}% exceeds threshold {error_threshold_percent}%"
                                        )
                                        sync_state['should_stop'] = True
                                        sync_state['fatal_error'] = f"Error rate too high: {error_rate:.1f}%"
                                        break
                            
                        except Exception as e:
                            self.logger.error(f"Error processing batch {batch_num}: {e}")
                            sync_state['batch_errors'] += 1
                            sync_state['total_individual_errors'] += len(batch_items)

                        await self.db.record_sync_progress(sync_type, sync_started_at, sync_state['total_items'],
                                                           sync_state['items_processed'])
                        self.logger.info(sync_progress_line(sync_state['items_processed'], sync_state['total_items'],
                                                            time.time() - sync_start_time))

                        # Small delay to prevent overwhelming the database
                        if not sync_state['producer_done']:
                            await asyncio.sleep(0.1)  # Hardcoded optimal delay
                    
                    sync_state['consumer_done'] = True
                    self.logger.info(f"Database processing completed: {sync_state['items_processed']} items saved")
                    
                except Exception as e:
                    self.logger.error(f"Consumer task failed: {e}")
                    sync_state['fatal_error'] = str(e)
                    sync_state['consumer_done'] = True
            
            # The consumer ends at the producer's end marker or when it stops the sync early. A producer still running
            # then, fetching or waiting on the full queue, is canceled: nothing will read its batches.
            producer_task = asyncio.create_task(producer())
            consumer_task = asyncio.create_task(consumer())
            try:
                await consumer_task
            finally:
                producer_task.cancel()
                await asyncio.gather(producer_task, return_exceptions=True)
            
            # A pass is complete when it fetched every item the stream reported and stored them without an error. A
            # changes pass may find nothing changed; a full pass that finds no items is not complete. Only a complete
            # full pass marks the stored items it did not see as deleted.
            complete = (sync_state['producer_done'] and not sync_state['fatal_error'] and not sync_state['should_stop']
                        and sync_state['total_individual_errors'] == 0 and sync_state['batch_errors'] == 0
                        and sync_state['items_fetched'] >= sync_state['total_items']
                        and (sync_state['total_items'] > 0 or changed_since is not None))
            if complete and changed_since is None:
                try:
                    await self._store_items_the_pass_missed(seen_ids, sync_started_at)
                    marked = await self.db.reconcile_sync(seen_ids, sync_started_at)
                    if marked:
                        self.logger.info(f"{marked:,} stored items Jellyfin's library no longer lists are marked "
                                         "deleted")
                except Exception as e:
                    self.logger.warning(f"Could not mark the items Jellyfin no longer has: {e}")

            try:
                await self.db.record_sync_pass(CHANGES if changed_since is not None else FULL, sync_started_at,
                                               complete)
            except Exception as e:
                self.logger.warning(f"Could not record the sync pass: {e}")
            
            processing_time = time.time() - sync_start_time
            
            # Determine final status
            total_items = sync_state['total_items']
            items_processed = sync_state['items_processed']
            total_individual_errors = sync_state['total_individual_errors']
            batch_errors = sync_state['batch_errors']
            
            if total_items == 0 and changed_since is not None and complete:
                return {
                    "status": "success",
                    "message": "Nothing changed since the last pass",
                    "items_processed": 0,
                    "total_items": 0,
                    "errors": 0,
                    "processing_time": round(processing_time, 2)
                }
            if total_items == 0:
                return {
                    "status": "error" if sync_state['fatal_error'] else "warning",
                    "message": sync_state['fatal_error'] or "No items found in library",
                    "items_processed": 0,
                    "total_items": 0,
                    "errors": 0,
                    "processing_time": round(processing_time, 2)
                }
            
            success_rate = (items_processed / total_items) * 100 if total_items > 0 else 0

            if total_individual_errors == 0:
                status = "success"
            elif success_rate >= 50:  # More than half succeeded
                status = "partial"
            else:
                status = "error"

            # Use progress display for completion summary if available
            if progress_display:
                progress_display.items_processed = items_processed
                progress_display.errors = total_individual_errors
                progress_display.new_items = sync_state.get('new_items', 0)
                progress_display.updated_items = sync_state.get('updated_items', 0)
                progress_display.log_sync_complete(success=(status == "success"))
            else:
                # Fallback to basic logging
                self.logger.info("=" * 80)
                self.logger.info(f"Library sync completed with status: {status.upper()}")
                self.logger.info(f"  Items processed: {items_processed:,}/{total_items:,}")
                self.logger.info(f"  Success rate: {success_rate:.1f}%")
                self.logger.info(f"  Individual errors: {total_individual_errors:,}")
                self.logger.info(f"  Batch errors: {batch_errors:,}")
                self.logger.info(f"  Processing time: {processing_time:.2f}s")
                self.logger.info(f"  Throughput: {items_processed / processing_time:.1f} items/sec")
                self.logger.info(f"  Batch size used: {sync_state.get('batch_size', 200):,}")
                self.logger.info("=" * 80)

            return {
                "status": status,
                "items_processed": items_processed,
                "total_items": total_items,
                "new_items": sync_state.get('new_items', 0),
                "updated_items": sync_state.get('updated_items', 0),
                "errors": total_individual_errors,
                "batch_errors": batch_errors,
                "success_rate": round(success_rate, 1),
                "processing_time": round(processing_time, 2),
                "throughput": round(items_processed / processing_time, 1) if processing_time > 0 else 0,
                "batch_size_used": sync_state.get('batch_size', 200)
            }

        except Exception as e:
            processing_time = time.time() - sync_start_time
            self.logger.error(f"Library sync failed after {processing_time:.2f}s: {e}")
            return {
                "status": "error",
                "message": str(e),
                "items_processed": 0,
                "total_items": 0,
                "errors": 0,
                "processing_time": round(processing_time, 2)
            }

        finally:
            # Always reset sync flags, even if an error occurred
            self.sync_in_progress = False
            self.is_background_sync = False
            await self.db.clear_sync_progress()

    def _initial_sync_marker(self) -> Path:
        """The file whose presence records that the initial library sync has run, in the configured data
        directory."""
        return Path(self.config.server.data_dir) / "init_complete"

    async def _check_initial_sync(self) -> None:
        """
        Runs the initial library sync unless its marker says it has run. Until it has, the database does not hold
        the library, so an update webhook for an item it lacks stores the item without announcing it as new.
        """
        try:
            # Check for completion marker
            init_complete_path = self._initial_sync_marker()

            if not init_complete_path.exists():
                self.logger.info("No initial sync marker found - performing initial library sync")
                await self._perform_initial_sync()
            else:
                self.logger.info("Initial sync marker found - skipping initial sync")
                self.initial_sync_complete = True

        except Exception as e:
            self.logger.error(f"Error checking initial sync status: {e}")

    def _initial_sync_due(self, now: datetime) -> bool:
        """Whether a first sync that has not run through is due again: database.sync_interval_minutes after the last
        attempt ended."""
        return (self._last_pass_ended is None
                or (now - self._last_pass_ended).total_seconds() >= self.config.database.sync_interval_minutes * 60)

    async def _perform_initial_sync(self) -> None:
        """Runs the initial library sync and writes its marker once the sync has run through. One that does not, over
        an empty library or while Jellyfin is out of reach, is tried again by background_tasks; its end is recorded
        either way, as the time the next attempt waits from."""
        try:
            self.logger.info("Starting initial Jellyfin library sync...")
            result = await self.sync_jellyfin_library()

            # The library is in the database once the sync has run through, even with some items that failed; a sync
            # that saved fewer than half the items runs again
            if result.get("status") in ("success", "partial"):
                init_complete_path = self._initial_sync_marker()
                try:
                    init_complete_path.touch(exist_ok=True)
                    self.logger.info("Initial sync completed successfully - created completion marker")
                    self.initial_sync_complete = True

                except Exception as e:
                    self.logger.warning(f"Could not create completion marker: {e}")
            else:
                reason = result.get("message") or result.get("status", "unknown")
                self.logger.warning(f"The first library sync did not run through, so it runs again after the sync "
                                    f"interval: {reason}")

        except Exception as e:
            self.logger.error(f"Initial sync failed: {e}")
        finally:
            self._last_pass_ended = datetime.now().astimezone()

    async def cleanup(self) -> None:
        """
        Clean up service resources during shutdown.

        This method performs graceful cleanup of all service components
        and resources. It's called during application shutdown to ensure
        proper resource cleanup and prevent data loss.

        **Cleanup Tasks:**
            - Signal background tasks to stop
            - Close database connections
            - Close HTTP sessions
            - Flush any pending operations
            - Log shutdown completion

        Example:
            ```python
            # During application shutdown
            await webhook_service.cleanup()
            logger.info("Service cleanup completed")
            ```

        Note:
            This method should be called during application shutdown
            to ensure proper resource cleanup. It's designed to be
            safe to call multiple times.
        """
        try:
            self.logger.info("Starting service cleanup...")

            # Signal background tasks to stop, and stop the ones that would otherwise run on through a sleep
            self.shutdown_event.set()
            tasks = [task for task in (self.deletion_cleanup_task, self.manual_sync_task, self.live_events_task)
                     if task and not task.done()]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self._settle_held_events()

            # Close metadata service (which handles TVDB cleanup internally)
            if self.metadata_service:
                try:
                    await self.metadata_service.cleanup()
                    self.logger.debug("Metadata service cleaned up")
                except Exception as e:
                    self.logger.error(f"Error cleaning up metadata service: {e}")

            # Close database connections
            if self.db:
                await self.db.close()
                self.logger.debug("Database connections closed")

            # Close Discord notifier and its sessions
            if hasattr(self, 'discord') and self.discord:
                await self.discord.cleanup()
                self.logger.debug("Discord notifier cleaned up")

            self.logger.info("Service cleanup completed successfully")

        except Exception as e:
            self.logger.error(f"Error during service cleanup: {e}")
    
    async def _handle_item_deleted(self, payload: WebhookPayload) -> Dict[str, Any]:
        """
        Handle ItemDeleted notifications with filtering for upgrades.
        
        When an item is deleted, we don't immediately send a notification.
        Instead, we queue it and wait to see if an ItemAdded comes shortly after
        (indicating an upgrade or rename).
        
        Args:
            payload: The deletion webhook payload
            
        Returns:
            Processing result dictionary
        """
        start_time = time.time()
        
        # Enhanced debug logging for delete events
        self.logger.debug("=" * 60)
        self.logger.debug("🗑️ ITEM DELETION WEBHOOK RECEIVED")
        self.logger.debug("=" * 60)
        self.logger.debug(f"  Item Name: {payload.Name}")
        self.logger.debug(f"  Item ID: {payload.ItemId}")
        self.logger.debug(f"  Item Type: {payload.ItemType}")
        self.logger.debug(f"  Library: {getattr(payload, 'LibraryName', 'Unknown')}")
        self.logger.debug(f"  Path: {getattr(payload, 'Path', 'Not provided')}")
        self.logger.debug(f"  Server: {payload.ServerName}")
        self.logger.debug(f"  Delete filtering enabled: {self.config.notifications.filter_deletes}")
        self.logger.debug(f"  Rename filtering enabled: {self.config.notifications.filter_renames}")
        self.logger.debug("=" * 60)
        
        # Check if deletion filtering is enabled
        if self.config.notifications.filter_deletes:
            deletion_key = self._deletion_key(payload)
            held = self.pending_additions.get(deletion_key)
            if held and self._same_year(held['payload'], payload):
                # The item that replaces this one was added first and is waiting for this deletion
                self.pending_additions.pop(deletion_key)
                self.logger.info(f"Deletion of {payload.Name} pairs with the addition held before it - processing "
                                 f"as a replacement")
                if self.web_db:
                    await self.web_db.record_webhook_event("webhook_processed", payload.ItemType)
                return await self._handle_potential_upgrade(held['payload'], {
                    'payload': payload,
                    'timestamp': time.time(),
                    'item_id': payload.ItemId,
                    'file_path': getattr(payload, 'Path', None)
                })

            self.pending_deletions[deletion_key] = {
                'payload': payload,
                'timestamp': time.time(),
                'item_id': payload.ItemId,
                'file_path': getattr(payload, 'Path', None)
            }
            
            self.logger.info(f"Queued deletion for {payload.Name} - waiting for potential upgrade")
            self.logger.debug(f"  Deletion key: {deletion_key}")
            self.logger.debug(f"  Pending deletions queue size: {len(self.pending_deletions)}")
            
            self._ensure_deletion_cleanup_task()
            if self.web_db:
                await self.web_db.record_webhook_event("webhook_processed", payload.ItemType)

            return {
                "status": "queued",
                "action": "deletion_queued",
                "item_id": payload.ItemId,
                "item_name": payload.Name,
                "message": "Deletion queued for upgrade detection",
                "processing_time": round(time.time() - start_time, 3)
            }
        else:
            # Send deletion notification immediately if filtering is disabled
            if self.web_db:
                await self.web_db.record_webhook_event("webhook_processed", payload.ItemType)
            return await self._send_deletion_notification(payload)

    async def _settle_held_events(self) -> None:
        """At shutdown: each deletion still in its window is recorded as lasting, so its announcement waits in the
        database across the restart, and each held addition is processed as an added item."""
        deletions, self.pending_deletions = list(self.pending_deletions.values()), {}
        for info in deletions:
            try:
                await self.record_lasting_deletion(info['payload'])
            except Exception as e:
                self.logger.error(f"Could not keep the deletion of {info['payload'].Name} for after the restart: {e}")
        additions, self.pending_additions = list(self.pending_additions.values()), {}
        for info in additions:
            try:
                await self._process_item_added(info['payload'])
            except Exception as e:
                self.logger.error(f"Could not process the held addition of {info['payload'].Name}: {e}")

    def _ensure_deletion_cleanup_task(self) -> None:
        """Starts the task that settles held deletions and additions once their window has passed, unless it runs."""
        if not self.deletion_cleanup_task or self.deletion_cleanup_task.done():
            self.deletion_cleanup_task = asyncio.create_task(self._cleanup_old_deletions())

    @staticmethod
    def _same_year(first: WebhookPayload, second: WebhookPayload) -> bool:
        """False only when both webhooks name a year and the years differ, as for two films with one title."""
        return first.Year is None or second.Year is None or first.Year == second.Year

    async def _hold_possible_replacement(self, payload: WebhookPayload) -> Optional[Dict[str, Any]]:
        """Holds an added item that is not stored yet but fills the slot of a stored item under another id, for the
        deletion window, so that item's deletion arriving after the add pairs with it as a replacement. None, and
        nothing held, when deletions are not filtered, the item is stored, or no stored item fills its slot."""
        if not self.config.notifications.filter_deletes or await self.db.get_item(payload.ItemId):
            return None
        replaced_id = await self.db.find_slot_match(payload.ItemType, payload.Name, payload.SeriesName,
                                                    payload.SeasonNumber, payload.EpisodeNumber, payload.Year,
                                                    exclude_id=payload.ItemId)
        if replaced_id is None:
            return None
        self.pending_additions[self._deletion_key(payload)] = {
            'payload': payload,
            'timestamp': time.time(),
            'replaces': replaced_id
        }
        self._ensure_deletion_cleanup_task()
        self.logger.info(f"Holding {payload.Name} for up to {self.deletion_timeout} s: the stored item {replaced_id} "
                         f"has the same title and place, so its deletion would make this a replacement")
        return {
            "status": "queued",
            "action": "addition_held",
            "item_id": payload.ItemId,
            "item_name": payload.Name,
            "message": "Addition held for a deletion that would make it a replacement",
        }

    @staticmethod
    def _same_folder(first: Optional[str], second: Optional[str]) -> bool:
        """Whether two files lie in the same folder, as a replaced file and the file that replaces it do; False when
        either path is unknown. Forward and back slashes count alike."""
        if not first or not second:
            return False
        return first.replace("\\", "/").rsplit("/", 1)[0] == second.replace("\\", "/").rsplit("/", 1)[0]

    async def _stored_replacement(self, deletion_info: Dict[str, Any]) -> Optional[WebhookPayload]:
        """The item that replaced a held deletion's item when a library sync stored it before the deletion came: a
        stored item under another id in the same slot and folder, as an ItemAdded webhook for it would name it. None
        when there is none."""
        old_item = await self.db.get_item(deletion_info['item_id'])
        if old_item is None:
            return None
        new_id = await self.db.find_slot_match(old_item.item_type, old_item.name, old_item.series_name,
                                               old_item.season_number, old_item.episode_number, old_item.year,
                                               exclude_id=old_item.item_id)
        new_item = await self.db.get_item(new_id) if new_id else None
        if new_item is None or not self._same_folder(old_item.file_path, new_item.file_path):
            return None
        return deletion_info['payload'].model_copy(update={"ItemId": new_item.item_id,
                                                           "NotificationType": "ItemAdded"})

    async def _replacing_a_waiting_deletion(self, payload: WebhookPayload,
                                            media_item: MediaItem) -> Optional[Dict[str, Any]]:
        """The outcome of an added item handled as the replacement of a deletion still waiting to be announced, in
        the same slot and folder, whether or not a library sync stored the item first; None when there is no such
        deletion, or when deletions are announced at once."""
        if not self.config.notifications.filter_deletes:
            return None
        replaced = await self._waiting_deletion_replaced_by(media_item)
        if replaced is None:
            return None
        self.logger.info(f"{payload.Name} replaces the deleted item {replaced['item_id']} in its folder, whose "
                         f"deletion was still waiting - processing as a replacement")
        return await self._handle_potential_upgrade(payload, replaced)

    async def _waiting_deletion_replaced_by(self, media_item: MediaItem) -> Optional[Dict[str, Any]]:
        """The deletion an added item replaces when the addition came after the deletion window: a stored item
        marked deleted in the same slot and folder whose announcement is still waiting. That announcement is dropped,
        and the deletion is returned in the form a held one takes. None when there is none."""
        waiting = await self.db.find_waiting_deletion(media_item.item_type, media_item.name, media_item.series_name,
                                                      media_item.season_number, media_item.episode_number,
                                                      media_item.year)
        if waiting is None:
            return None
        old_id, payload_json = waiting
        old_item = await self.db.get_item(old_id)
        if old_item is None or not self._same_folder(old_item.file_path, media_item.file_path):
            return None
        await self.db.remove_deletion_announcement(old_id)
        return {'payload': WebhookPayload.model_validate_json(payload_json), 'timestamp': time.time(),
                'item_id': old_id, 'file_path': old_item.file_path}

    @staticmethod
    def _deletion_key(payload: WebhookPayload) -> str:
        """Pairs a deletion with the add that replaces it: the same kind of item with the same name, in the same
        series, season and episode slot. A replaced file gets a new item id, so the id cannot pair them."""
        return "|".join(str(part) for part in (payload.ItemType, payload.SeriesName, payload.SeasonNumber,
                                               payload.EpisodeNumber, payload.Name))

    async def _check_pending_deletion(self, payload: WebhookPayload) -> Optional[Dict]:
        """The pending deletion an added item replaces, or None."""
        info = self.pending_deletions.get(self._deletion_key(payload))
        return info if info and self._same_year(info['payload'], payload) else None
    
    async def _handle_potential_upgrade(self, add_payload: WebhookPayload, deletion_info: Dict) -> Dict[str, Any]:
        """
        Handle a potential upgrade or rename scenario.
        
        Args:
            add_payload: The ItemAdded webhook payload
            deletion_info: Information about the previous deletion
            
        Returns:
            Processing result dictionary
        """
        start_time = time.time()
        self.pending_deletions.pop(self._deletion_key(add_payload), None)

        # The replaced item's stored row, under the id Jellyfin gave the deleted file
        old_item = await self.db.get_item(deletion_info['item_id'])
        item_data = await self.jellyfin.get_item(add_payload.ItemId)
        if not item_data:
            # The new item cannot be read, so nothing pairs with the deletion and it stands on its own
            await self.record_lasting_deletion(deletion_info['payload'])
            return await self._process_item_added(add_payload)
        if self.web_db:
            await self.web_db.record_webhook_event("delete_filtered", add_payload.ItemType)
        new_item = await self.jellyfin.convert_to_media_item(item_data)

        # The same content hash means the same file, moved or renamed
        if self.config.notifications.filter_renames and old_item and old_item.content_hash == new_item.content_hash:
            self.logger.info(f"Detected rename/move for {add_payload.Name} (matching content hash) - filtering notification")
            self.logger.debug(f"  Old ItemId: {deletion_info['item_id']}, new ItemId: {add_payload.ItemId}")
            await self.db.save_item(DatabaseItem.from_media_item(new_item))
            if self.web_db:
                await self.web_db.record_webhook_event("rename_filtered", add_payload.ItemType)
                await self.web_db.record_webhook_event("webhook_processed", add_payload.ItemType)
            result = {
                "status": "filtered",
                "action": "rename_filtered",
                "item_id": add_payload.ItemId,
                "item_name": add_payload.Name,
                "message": "Rename detected and filtered",
                "processing_time": round(time.time() - start_time, 3)
            }
        else:
            # A replaced file: compared with the item it replaces, so a better file is announced as an upgrade
            self.logger.info(f"Detected upgrade for {add_payload.Name} - processing as upgrade")
            result = await self._process_item_added(add_payload, previous=old_item)

        # The replaced item no longer exists in Jellyfin
        if old_item and deletion_info['item_id'] != add_payload.ItemId:
            await self.db.delete_item(deletion_info['item_id'])
        return result
    
    async def _process_item_added(self, payload: WebhookPayload,
                                  previous: Optional[DatabaseItem] = None) -> Dict[str, Any]:
        """
        Processes an ItemAdded webhook: a stored item with notable changes is announced as upgraded, one without
        is stored quietly, and an item not stored yet is announced as new. previous, when given, is the stored item
        the added one replaces under a new id.

        
        Args:
            payload: The webhook payload
            
        Returns:
            Processing result dictionary
        """
        start_time = time.time()
        
        # Get detailed item information from Jellyfin
        item_data = await self.jellyfin.get_item(payload.ItemId)
        if not item_data:
            if self.web_db:
                await self.web_db.record_webhook_event("webhook_failed", payload.ItemType)
            return {
                "status": "error",
                "action": "fetch_failed",
                "item_id": payload.ItemId,
                "item_name": payload.Name,
                "message": "Could not fetch item data from Jellyfin"
            }
        
        media_item = await self.jellyfin.convert_to_media_item(item_data)
        for key, value in self._server_details(payload).items():
            if value is not None:
                setattr(media_item, key, value)
        
        # Use provider IDs from webhook as they are the real-time notification data
        # The webhook is the source of truth for what was just added
        if hasattr(payload, 'Provider_imdb') and payload.Provider_imdb:
            media_item.imdb_id = payload.Provider_imdb
            self.logger.debug(f"Using IMDB ID from webhook: {payload.Provider_imdb}")
        if hasattr(payload, 'Provider_tmdb') and payload.Provider_tmdb:
            media_item.tmdb_id = payload.Provider_tmdb  
            self.logger.debug(f"Using TMDB ID from webhook: {payload.Provider_tmdb}")
        if hasattr(payload, 'Provider_tvdb') and payload.Provider_tvdb:
            media_item.tvdb_id = payload.Provider_tvdb
            self.logger.debug(f"Using TVDB ID from webhook: {payload.Provider_tvdb}")
        if hasattr(payload, 'Provider_tvdbslug') and payload.Provider_tvdbslug:
            media_item.tvdb_slug = payload.Provider_tvdbslug
            self.logger.debug(f"Using TVDB slug from webhook: {payload.Provider_tvdbslug}")

        existing_item = previous or await self.db.get_item(media_item.item_id)
        if existing_item and previous is None:
            # A stored item, present or kept since it was deleted, is present again; an announcement of its
            # deletion still waiting is dropped
            restored = await self.db.restore_item(media_item.item_id)
            if restored and self.web_db:
                await self.web_db.record_webhook_event("delete_filtered", media_item.item_type)
            # A present item a library sync stored before its addition came may replace another item whose
            # deletion is still waiting
            replacement = None if restored else await self._replacing_a_waiting_deletion(payload, media_item)
            if replacement:
                return replacement
        elif existing_item is None:
            if self.config.notifications.filter_renames:
                returned = await self._returned_under_new_id(media_item, payload, start_time)
                if returned:
                    return returned
            replacement = await self._replacing_a_waiting_deletion(payload, media_item)
            if replacement:
                return replacement

        if existing_item:
            changes = self.change_detector.detect_changes(existing_item, media_item)
            if changes:
                # Convert MediaItem to DatabaseItem before saving
                db_item = DatabaseItem.from_media_item(media_item)
                await self.db.save_item(db_item)
                # Get metadata for upgraded item
                metadata = {}
                if self.metadata_service and self.metadata_service.enabled:
                    try:
                        metadata = await self.metadata_service.enrich_media_item(media_item)
                    except Exception as e:
                        self.logger.error(f"Error enriching upgraded item with metadata: {e}")

                await self._place_in_library(media_item)
                notification_result = await self.discord.send_notification(media_item, "upgraded_item", changes, metadata=metadata)

                # Record notification in history; an item its library keeps from being announced has none
                if self.web_db and not notification_result.get("skipped"):
                    await self.web_db.add_notification_to_history(
                        item_id=media_item.item_id,
                        item_name=media_item.name,
                        item_type=media_item.item_type,
                        event_type="upgraded",
                        status="sent" if notification_result.get("success") else "failed",
                        discord_webhook=notification_result.get("webhook_name"),
                        error_message=notification_result.get("error") if not notification_result.get("success") else None,
                        processing_time_ms=int((time.time() - start_time) * 1000),
                        metadata={**self._history_details(media_item), "changes": changes}
                    )
                
                # Record stats
                await self._record_notification_stats("upgraded", media_item.item_type, notification_result)
                if self.web_db:
                    await self.web_db.record_webhook_event("webhook_processed", media_item.item_type)

                return {
                    "status": "success",
                    "action": "upgraded_item",
                    "item_id": media_item.item_id,
                    "item_name": media_item.name,
                    "changes": len(changes),
                    "processing_time": round(time.time() - start_time, 3)
                }
            else:
                # Convert MediaItem to DatabaseItem before saving
                db_item = DatabaseItem.from_media_item(media_item)
                await self.db.save_item(db_item)
                if self.web_db:
                    await self.web_db.record_webhook_event("metadata_only", media_item.item_type)
                    await self.web_db.record_webhook_event("webhook_processed", media_item.item_type)
                return {
                    "status": "success",
                    "action": "metadata_updated",
                    "item_id": media_item.item_id,
                    "item_name": media_item.name,
                    "processing_time": round(time.time() - start_time, 3)
                }
        else:
            # Convert MediaItem to DatabaseItem before saving
            db_item = DatabaseItem.from_media_item(media_item)
            await self.db.save_item(db_item)
            metadata = {}
            if self.metadata_service and self.metadata_service.enabled:
                try:
                    metadata = await self.metadata_service.enrich_media_item(media_item)
                except Exception as e:
                    self.logger.error(f"Error enriching item with metadata: {e}")
            
            await self._place_in_library(media_item)
            notification_result = await self.discord.send_notification(media_item, "new_item", metadata=metadata)

            # Record notification in history; an item its library keeps from being announced has none
            if self.web_db and not notification_result.get("skipped"):
                await self.web_db.add_notification_to_history(
                    item_id=media_item.item_id,
                    item_name=media_item.name,
                    item_type=media_item.item_type,
                    event_type="new",
                    status="sent" if notification_result.get("success") else "failed",
                    discord_webhook=notification_result.get("webhook_name"),
                    error_message=notification_result.get("error") if not notification_result.get("success") else None,
                    processing_time_ms=int((time.time() - start_time) * 1000),
                    metadata=self._history_details(media_item) or None
                )
            
            # Record stats
            await self._record_notification_stats("new", media_item.item_type, notification_result)
            if self.web_db:
                await self.web_db.record_webhook_event("webhook_processed", media_item.item_type)

            return {
                "status": "success",
                "action": "new_item",
                "item_id": media_item.item_id,
                "item_name": media_item.name,
                "processing_time": round(time.time() - start_time, 3)
            }
    
    @staticmethod
    def _history_details(item: MediaItem) -> Dict[str, Any]:
        """The series, season, episode and year of an item that has them, for its notification history entry."""
        details = {key: getattr(item, key, None) for key in ("series_name", "season_number", "episode_number", "year")}
        return {key: value for key, value in details.items() if value is not None}

    def _server_details(self, payload: WebhookPayload) -> Dict[str, Any]:
        """The server id, name, version and address a webhook names; without a name, the one Jellyfin last gave, so
        every post can name its server."""
        return dict(server_id=payload.ServerId, server_name=payload.ServerName or self.jellyfin.server_name,
                    server_version=payload.ServerVersion, server_url=payload.ServerUrl)

    async def _deleted_item_for(self, payload: WebhookPayload) -> MediaItem:
        """The item a deletion announcement describes: made from the stored whole copy, with every field Jellyfin had
        for it, when one is stored, with the webhook's server details where it has them; else the stored item, which
        keeps the series, season, episode, year and file details; else the deletion webhook's own fields when the item
        was never stored."""
        server = self._server_details(payload)
        stored = await self.db.get_item(payload.ItemId)
        if stored and stored.jellyfin_item:
            item = await self.jellyfin.convert_to_media_item(unpack_item(stored.jellyfin_item))
            for key, value in server.items():
                if value is not None:
                    setattr(item, key, value)
            return item
        if stored:
            return stored.to_media_item(**server)
        return MediaItem(item_id=payload.ItemId, name=payload.Name, item_type=payload.ItemType,
                         series_name=payload.SeriesName, series_id=payload.SeriesId,
                         season_number=payload.SeasonNumber, episode_number=payload.EpisodeNumber,
                         year=payload.Year, overview=payload.Overview, file_path=payload.Path, **server)

    async def _send_deletion_notification(self, payload: WebhookPayload) -> Dict[str, Any]:
        """
        Send a deletion notification to Discord.
        
        Args:
            payload: The deletion webhook payload
            
        Returns:
            Processing result dictionary
        """
        start_time = time.time()
        
        self.logger.debug("=" * 60)
        self.logger.debug("🗑️ SENDING DELETION NOTIFICATION")
        self.logger.debug("=" * 60)
        self.logger.debug(f"  Item: {payload.Name}")
        self.logger.debug(f"  Type: {payload.ItemType}")
        self.logger.debug(f"  ID: {payload.ItemId}")
        self.logger.debug("=" * 60)
        
        try:
            deleted_item = await self._deleted_item_for(payload)
            await self._place_in_library(deleted_item)
            notification_result = await self.discord.send_notification(deleted_item, "deleted_item")

            # Record notification in history; an item its library keeps from being announced has none
            if self.web_db and not notification_result.get("skipped"):
                await self.web_db.add_notification_to_history(
                    item_id=payload.ItemId,
                    item_name=payload.Name,
                    item_type=payload.ItemType,
                    event_type="deleted",
                    status="sent" if notification_result.get("success") else "failed",
                    discord_webhook=notification_result.get("webhook_name"),
                    error_message=notification_result.get("error") if not notification_result.get("success") else None,
                    processing_time_ms=int((time.time() - start_time) * 1000),
                    metadata=self._history_details(deleted_item) or None
                )
            
            # Record stats
            await self._record_notification_stats("deleted", payload.ItemType, notification_result)

            self.logger.info(f"Sent deletion notification for {payload.Name}")
            
            return {
                "status": "success",
                "action": "item_deleted",
                "item_id": payload.ItemId,
                "item_name": payload.Name,
                "processing_time": round(time.time() - start_time, 3)
            }
        except Exception as e:
            self.logger.error(f"Failed to send deletion notification: {e}")
            return {
                "status": "error",
                "action": "deletion_failed",
                "item_id": payload.ItemId,
                "item_name": payload.Name,
                "error": str(e),
                "processing_time": round(time.time() - start_time, 3)
            }
    
    async def _cleanup_old_deletions(self):
        """
        Background task to clean up old pending deletions.
        
        This runs periodically to process deletions that weren't followed
        by an add (true deletions, not upgrades).
        """
        self.logger.debug("Starting deletion cleanup task")
        
        while not self.shutdown_event.is_set():
            try:
                await asyncio.sleep(10)  # Check every 10 seconds
                await self._settle_expired_holds(time.time())
            except Exception as e:
                self.logger.error(f"Error in deletion cleanup task: {e}")
                await asyncio.sleep(30)  # Wait longer on error

    async def _settle_expired_holds(self, current_time: float) -> None:
        """Settles every deletion and addition held longer than the window as of current_time: a deletion no
        addition followed is recorded as lasting, and an addition no deletion followed is processed as an added
        item in its own right, such as a second copy in another library. A deletion whose recording fails on a
        database error goes back on the pending list and is settled again in the next round."""
        for key, info in list(self.pending_deletions.items()):
            age = current_time - info['timestamp']
            if age <= self.deletion_timeout:
                self.logger.debug(f"  - {key}: aged {age:.1f}s (waiting, timeout={self.deletion_timeout}s)")
                continue
            self.pending_deletions.pop(key)
            replacement = await self._stored_replacement(info)
            if replacement:
                self.logger.info(f"{info['payload'].Name} was replaced in its folder by {replacement.ItemId}, which a "
                                 f"library sync stored before the deletion came - processing as a replacement")
                await self._handle_potential_upgrade(replacement, info)
                continue
            self.logger.info(f"Processing expired deletion for {info['payload'].Name} (no upgrade detected)")
            try:
                await self.record_lasting_deletion(info['payload'])
            except sqlite3.Error as error:
                self.pending_deletions.setdefault(key, info)
                self.logger.warning(f"Could not record the deletion of {info['payload'].Name} ({error}); it stays "
                                    f"pending and is settled again in the next round")
        for key, info in list(self.pending_additions.items()):
            if current_time - info['timestamp'] <= self.deletion_timeout:
                continue
            self.pending_additions.pop(key)
            self.logger.info(f"No deletion followed the held addition of {info['payload'].Name} - processing it as "
                             f"an added item")
            await self._process_item_added(info['payload'])

    async def record_lasting_deletion(self, payload: WebhookPayload) -> None:
        """A deletion no replacement followed: the stored item is marked deleted and kept, and the deletion is
        announced once the item has stayed gone for notifications.deletion_wait_minutes, at once when that is 0."""
        now = datetime.now(timezone.utc)
        await self.db.mark_deleted(payload.ItemId, now)
        wait = self.config.notifications.deletion_wait_minutes
        if wait == 0:
            await self._send_deletion_notification(payload)
            return
        await self.db.schedule_deletion_announcement(payload.ItemId, payload.model_dump_json(), now)
        self.logger.info(f"Deletion of {payload.Name} recorded; it is announced if the item is still gone in "
                         f"{wait} minutes")

    async def announce_lasting_deletions(self) -> int:
        """Announces each recorded deletion whose item has stayed gone for notifications.deletion_wait_minutes; an
        item that came back had its announcement dropped. A deletion whose item a stored item in the same slot and
        folder replaced while it waited, as when a library sync stores the new copy before its addition comes, is
        handled as that replacement instead: an upgrade or nothing, and no deletion post. Returns how many deletions
        were announced."""
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=self.config.notifications.deletion_wait_minutes)
        announced = 0
        for item_id, payload_json in await self.db.due_deletion_announcements(cutoff):
            await self.db.remove_deletion_announcement(item_id)
            deletion = {"payload": WebhookPayload.model_validate_json(payload_json), "item_id": item_id}
            replacement = await self._stored_replacement(deletion)
            if replacement is not None:
                self.logger.info(f"{deletion['payload'].Name} was replaced in its folder by {replacement.ItemId} while "
                                 f"its deletion waited - processing as a replacement")
                await self._handle_potential_upgrade(replacement, deletion)
                continue
            await self._send_deletion_notification(deletion["payload"])
            announced += 1
        return announced

    async def purge_retained_deletions(self) -> int:
        """Removes the stored items deleted longer than database.deleted_item_retention_days ago."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.config.database.deleted_item_retention_days)
        purged = await self.db.purge_deleted(cutoff)
        if purged:
            self.logger.info(f"Removed {purged} items deleted more than "
                             f"{self.config.database.deleted_item_retention_days} days ago")
        return purged

    async def _returned_under_new_id(self, media_item: MediaItem, payload: WebhookPayload,
                                     start_time: float) -> Optional[Dict[str, Any]]:
        """An added item that is a deleted item still kept, come back under a new id: the same kind, name, series,
        season, episode and content, as a rename or a move out of the library and back gives. The kept row is
        replaced by the new one and neither the deletion nor the item is announced. None for any other item."""
        db_item = DatabaseItem.from_media_item(media_item)
        old_id = await self.db.find_deleted_match(db_item)
        if old_id is None:
            return None
        await self.db.delete_item(old_id)
        announcement_dropped = await self.db.remove_deletion_announcement(old_id)
        await self.db.save_item(db_item)
        self.logger.info(f"{payload.Name} came back under a new id as the deleted item {old_id} - not announced")
        if self.web_db:
            if announcement_dropped:
                await self.web_db.record_webhook_event("delete_filtered", payload.ItemType)
            await self.web_db.record_webhook_event("rename_filtered", payload.ItemType)
            await self.web_db.record_webhook_event("webhook_processed", payload.ItemType)
        return {
            "status": "filtered",
            "action": "rename_filtered",
            "item_id": payload.ItemId,
            "item_name": payload.Name,
            "message": "A deleted item came back under a new id; not announced",
            "processing_time": round(time.time() - start_time, 3),
        }