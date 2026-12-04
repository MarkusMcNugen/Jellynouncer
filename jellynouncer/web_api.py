#!/usr/bin/env python3
"""
Jellynouncer Web Interface API Server

This module provides a comprehensive web interface for managing and monitoring
the Jellynouncer service. It runs on a separate port (1985) from the main webhook
service and provides REST API endpoints for the React frontend.

Architecture:
    - FastAPI backend with async support
    - JWT-based authentication with refresh tokens
    - Separate SQLite database for web-specific data
    - Real-time statistics from the main Jellynouncer database
    - Template management with file system operations
    - Log streaming and filtering capabilities

Security Features:
    - Bcrypt password hashing
    - JWT tokens with expiration
    - CORS configuration for production
    - Rate limiting on authentication endpoints
    - Secure session management

Author: Mark Newton
Project: Jellynouncer Web Interface
License: MIT
"""

import os
import re
import sys
import hashlib
import json
import secrets
import asyncio
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional, List, Tuple
from contextlib import asynccontextmanager

# Third-party imports
from fastapi import FastAPI, HTTPException, Depends, Security, status, Request, File, Form, UploadFile, Query
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
import uvicorn
from pydantic import BaseModel, Field, field_validator, model_validator, ValidationError
import aiohttp
import jwt
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from jellynouncer import __version__
from jellynouncer.backup_manager import BackupManager, backup_paths
from jellynouncer.config_models import (
    ConfigurationValidator, HIDDEN, data_directory, drop_retired_settings, environment_overrides,
    is_discord_webhook_url, is_placeholder, logging_settings, secret_slots, validation_error_summary
)
from jellynouncer.database_manager import DatabaseManager
from jellynouncer.discord_services import FORUM_THREAD_REQUIRED, discord_error_code, forum_post
from jellynouncer.jellyfin_api import JellyfinAPI
from jellynouncer.security_middleware import (BodyLimitMiddleware, LocalUntilSignInMiddleware, setup_security_middleware,
                                               uvicorn_settings)
from jellynouncer.ssl_manager import SSLManager, key_for_certificate, web_listener, write_private
from jellynouncer.sync_progress import sync_rate
from jellynouncer.utils import ANSI_ESCAPE, get_client_logger, get_web_logger, setup_web_logging
from jellynouncer.web_database import WebDatabaseManager, web_database_path
from jellynouncer.webhook_service import WebhookService

from jellynouncer.jwt_secret import jwt_secret
from jellynouncer.template_files import (
    create_template_environment,
    restore_default_template as restore_shipped_template,
    shipped_template_names,
    template_path,
)


# Constants
# The configuration file, relative to the working directory: /app/config/config.json in the container
CONFIG_FILE = Path("config/config.json")
JWT_ALGORITHM = "HS256"
JWT_ACCESS_TOKEN_EXPIRE_MINUTES = 30
JWT_REFRESH_TOKEN_EXPIRE_DAYS = 7


def signing_secret() -> str:
    """The secret sign-in tokens are signed and checked with, read once the configuration has loaded:
    JWT_SECRET_KEY, or the secret kept in server.data_dir. Raises RuntimeError before then."""
    if web_service.jwt_secret_key is None:
        raise RuntimeError("Sign-in tokens are unavailable until the configuration has loaded")
    return web_service.jwt_secret_key


def log_directory() -> Path:
    """The log directory: server.log_dir, which LOG_DIR overrides."""
    return Path(logging_settings(web_service.config)[1])


def mask_config_secrets(config_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Replaces every secret that is set in a config dump with HIDDEN, in place, and returns the dump.
    An empty secret keeps its empty value, so the client can tell a secret that is set from one that is not."""
    for container, key, _ in secret_slots(config_dict):
        if container[key]:
            container[key] = HIDDEN
    return config_dict


# A log file the logs API may read: a plain file name such as jellynouncer.log or the rotated
# jellynouncer.log.3, never a path.
LOG_FILE_NAME = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*\.log(?:\.\d+)?$")


def resolve_log_file(name: str) -> Path:
    """The log file of that name in the log directory. Raises ValueError for a name that is not a plain log file
    name and for a log file that does not exist."""
    if not name or not LOG_FILE_NAME.match(name):
        raise ValueError(f"Invalid log file name: {name!r}")
    candidate = log_directory() / name
    if candidate.is_file():
        return candidate
    raise ValueError(f"Log file {name} not found")

# JWT token handler - auto_error=False to allow optional authentication
security = HTTPBearer(auto_error=False)

# Logger setup with extensive debug logging - uses separate web log file
logger = get_web_logger("jellynouncer.web_api")


# ==================== Pydantic Models ====================

# Set to 1, true, yes or on, turns sign-in off at every start, so an owner who forgot the password can set a new one
RESET_SIGN_IN_VARIABLE = "JELLYNOUNCER_RESET_SIGN_IN"


def environment_flag(name: str) -> bool:
    """Whether the environment variable is set to 1, true, yes or on, in any case."""
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


class PasswordReset(BaseModel):
    """A new password for the account, set while sign-in is off"""
    new_password: str = Field(..., min_length=8)


class UserCreate(BaseModel):
    """Model for user creation request"""
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=8)
    email: Optional[str] = None
    
    @field_validator('username')
    @classmethod
    def username_alphanumeric(cls, v):
        if not v.replace('_', '').replace('-', '').isalnum():
            raise ValueError('Username must be alphanumeric with optional _ or -')
        return v


class AccountCreate(UserCreate):
    """Another account: is_admin makes one that may change things, and without it the account can only view"""
    is_admin: bool = False


class UserLogin(BaseModel):
    """Model for user login request"""
    username: str
    password: str


class TokenResponse(BaseModel):
    """Model for JWT token response"""
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_in: int


class RefreshRequest(BaseModel):
    """A refresh token, sent to renew a session or to end it"""
    refresh_token: str


class PasswordChange(BaseModel):
    """Model for a password change request"""
    current_password: str
    new_password: str = Field(..., min_length=8)


class SystemHealth(BaseModel):
    """Model for system health information"""
    database: str = "disconnected"
    database_size_mb: float = 0
    uptime_hours: float = 0
    cpu_usage: float = 0
    memory_usage: float = 0
    disk_usage: float = 0


class RecentNotification(BaseModel):
    """One notification-history row as the overview lists it; id is the Jellyfin item id"""
    id: Optional[str] = None
    name: str = "Unknown"
    type: Optional[str] = None
    event: Optional[str] = None
    status: Optional[str] = None
    discord_webhook: Optional[str] = None
    error_message: Optional[str] = None
    processing_time_ms: Optional[int] = None
    timestamp: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class SyncedItems(BaseModel):
    """Model for synced items information"""
    total: int = 0
    by_type: Dict[str, int] = {}
    database_size_mb: float = 0
    last_sync_time: Optional[str] = None
    # The kind of the last pass: "full" or "changes"
    sync_type: Optional[str] = None
    last_full_check: Optional[str] = None
    recent_additions: int = 0
    # Sync progress fields
    is_syncing: bool = False
    sync_progress: float = 0  # 0-100 percentage
    items_processed: int = 0
    items_total: int = 0
    items_per_second: float = 0
    eta_seconds: Optional[int] = None
    sync_started_at: Optional[str] = None


def sync_progress_fields(progress: Optional[Dict[str, Any]], now: datetime) -> Dict[str, Any]:
    """The SyncedItems fields describing a library sync in progress, from the progress record the webhook service
    keeps while one runs (DatabaseManager.get_stats()["sync_progress"]); none without a record."""
    if not progress:
        return {}
    started = datetime.fromisoformat(progress["started_at"])
    percent, rate, eta = sync_rate(progress["items_stored"], progress["items_total"],
                                   (now - started).total_seconds())
    return {
        "is_syncing": True,
        "sync_progress": round(percent, 1),
        "items_processed": progress["items_stored"],
        "items_total": progress["items_total"],
        "items_per_second": round(rate, 1),
        "eta_seconds": eta,
        "sync_started_at": progress["started_at"],
    }


class HistoricalStats(BaseModel):
    """Model for historical statistics"""
    hourly: List[Dict[str, Any]] = []
    totals: Dict[str, Any] = {}
    period_hours: int = 24


class OverviewStats(BaseModel):
    """Model for overview statistics response"""
    total_items: int = 0
    items_today: int = 0
    recent_notifications: List[RecentNotification] = []
    system_health: SystemHealth = SystemHealth()
    jellyfin_stats: Optional[Dict[str, Any]] = None
    historical_stats: Optional[HistoricalStats] = None
    synced_items: Optional[SyncedItems] = None  # Added missing field for database sync stats
    webhook_stats: Optional[Dict[str, Any]] = None  # Processing pipeline webhook statistics
    notification_stats: Optional[Dict[str, Any]] = None  # Processing pipeline notification statistics
    filtering_stats: Optional[Dict[str, Any]] = None  # Processing pipeline filtering statistics
    channel_routing: Optional[Dict[str, Any]] = None  # Discord channel routing statistics


class ConfigUpdate(BaseModel):
    """Model for configuration updates"""
    section: str
    key: str
    value: Any
    
    
class TemplateUpdate(BaseModel):
    """Model for template updates"""
    name: str
    content: str
    

class LogQuery(BaseModel):
    """Model for log query parameters"""
    file: str = "jellynouncer.log"
    lines: int = Field(100, le=1000)
    level: Optional[str] = None
    component: Optional[str] = None
    search: Optional[str] = None


# The first line of a log entry: [time][level][component] message
LOG_ENTRY_START = re.compile(r'^\[([^\]]+)\]\[([^\]]+)\]\[([^\]]+)\]\s*(.*)')


def log_entry_matches(query: LogQuery, level: str, component: str, message: str) -> bool:
    """Whether a log entry passes the query's filters, all ignoring case, as the Logs page filters: level is the
    entry's level, component is part of its component, and search is part of its component or of its message, the
    lines that continue it included."""
    if query.level and level.upper() != query.level.upper():
        return False
    if query.component and query.component.lower() not in component.lower():
        return False
    search = (query.search or "").lower()
    return not search or search in component.lower() or search in message.lower()


def raw_log_entries(lines: List[str]) -> List[List[str]]:
    """Log lines grouped into entries: a line that starts with [time][level][component] begins one, and the lines
    after it that begin none, such as a traceback's, continue it. Lines before the first such line form an entry of
    their own, with no level or component."""
    entries: List[List[str]] = []
    for line in lines:
        if LOG_ENTRY_START.match(line) or not entries:
            entries.append([line])
        else:
            entries[-1].append(line)
    return entries


def raw_entry_matches(query: LogQuery, entry: List[str]) -> bool:
    """Whether a log entry, given as its lines, passes the query's filters."""
    start = LOG_ENTRY_START.match(entry[0])
    if start is None:
        return log_entry_matches(query, "", "", "".join(entry))
    return log_entry_matches(query, start.group(2), start.group(3), "\n".join([start.group(4)] + entry[1:]))


# A page's report of its log lines holds at most CLIENT_LOG_ENTRIES entries, each at most CLIENT_LOG_ENTRY_BYTES
# serialized; the page cuts what it sends to fit
CLIENT_LOG_ENTRIES = 100
CLIENT_LOG_ENTRY_BYTES = 8192


class ClientLogEntry(BaseModel):
    """One line a page sends, at most CLIENT_LOG_ENTRY_BYTES serialized"""
    timestamp: str
    level: str
    sessionId: str
    url: str
    message: str
    metadata: Optional[Dict[str, Any]] = {}
    userAgent: Optional[str] = None

    @model_validator(mode="after")
    def within_size(self) -> "ClientLogEntry":
        size = len(json.dumps(self.model_dump(), ensure_ascii=False).encode())
        if size > CLIENT_LOG_ENTRY_BYTES:
            raise ValueError(f"A log entry is {size} bytes serialized, over {CLIENT_LOG_ENTRY_BYTES}")
        return self


class ClientLogBatch(BaseModel):
    """A page's report of its log lines, at most CLIENT_LOG_ENTRIES entries"""
    logs: List[ClientLogEntry] = Field(max_length=CLIENT_LOG_ENTRIES)
    sessionId: str = Field(max_length=256)
    timestamp: str = Field(max_length=64)


# ==================== Authentication ====================
# The database manager is now imported from web_database.py
# This provides a shared module for both web_api and webhook_api

# NOTE: The LocalWebDatabaseManager class has been removed.
# All functionality is now in the shared WebDatabaseManager from web_database.py

def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """Create a JWT access token"""
    logger.debug(f"Creating access token for data: {data}")
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    
    logger.debug(f"Access token will expire at: {expire.isoformat()}")
    to_encode.update({"exp": expire.timestamp(), "type": "access"})
    encoded_jwt = jwt.encode(to_encode, signing_secret(), algorithm=JWT_ALGORITHM)
    logger.debug(f"Access token created, length: {len(encoded_jwt)} chars")
    return encoded_jwt


def create_refresh_token(data: Dict[str, Any]) -> str:
    """Create a JWT refresh token"""
    logger.debug(f"Creating refresh token for data: {data}")
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(days=JWT_REFRESH_TOKEN_EXPIRE_DAYS)
    logger.debug(f"Refresh token will expire at: {expire.isoformat()}")
    # jti makes every refresh token distinct; the sessions table stores each one's digest under a unique key
    to_encode.update({"exp": expire.timestamp(), "type": "refresh", "jti": secrets.token_hex(16)})
    encoded_jwt = jwt.encode(to_encode, signing_secret(), algorithm=JWT_ALGORITHM)
    logger.debug(f"Refresh token created, length: {len(encoded_jwt)} chars")
    return encoded_jwt


async def issue_tokens(user_id: int, username: str) -> TokenResponse:
    """A new access token and a new refresh token for an account; the refresh token is stored by its digest."""
    access_token = create_access_token({"user_id": user_id, "username": username})
    refresh = create_refresh_token({"user_id": user_id})
    expires_at = datetime.now(timezone.utc) + timedelta(days=JWT_REFRESH_TOKEN_EXPIRE_DAYS)
    await web_service.web_db.save_refresh_token(user_id, refresh, expires_at)
    return TokenResponse(access_token=access_token, refresh_token=refresh,
                         expires_in=JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60)


async def get_current_user_optional(credentials: Optional[HTTPAuthorizationCredentials] = Security(security)) -> Optional[Dict[str, Any]]:
    """Validate JWT token if provided, return user or None"""
    if not credentials:
        logger.debug("No credentials provided in request")
        return None
        
    token = credentials.credentials
    logger.debug(f"Validating JWT token (length: {len(token)} chars)")
    
    try:
        payload = jwt.decode(token, signing_secret(), algorithms=[JWT_ALGORITHM])

        token_type = payload.get("type")
        if token_type != "access":
            logger.debug(f"Invalid token type: {token_type}, expected 'access'")
            return None
        
        user_id = payload.get("user_id")
        username = payload.get("username")
        logger.debug(f"Token validated successfully for user {username} (ID: {user_id})")
        return payload
    except jwt.ExpiredSignatureError:
        logger.warning("JWT token has expired")
        return None
    except jwt.InvalidTokenError as e:
        logger.warning(f"Invalid JWT token: {str(e)}")
        return None
    except Exception as e:
        logger.error(f"Unexpected error validating JWT: {str(e)}", exc_info=True)
        return None


async def get_current_user(credentials: HTTPAuthorizationCredentials = Security(security)) -> Dict[str, Any]:
    """Validate JWT token and return user, raises exception if not authenticated"""
    if not credentials:
        logger.debug("No credentials provided, authentication required")
        raise HTTPException(
            status_code=401,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
        
    token = credentials.credentials
    logger.debug(f"Validating required JWT token (length: {len(token)} chars)")
    
    try:
        payload = jwt.decode(token, signing_secret(), algorithms=[JWT_ALGORITHM])

        token_type = payload.get("type")
        if token_type != "access":
            logger.debug(f"Invalid token type: {token_type}, expected 'access'")
            raise HTTPException(
                status_code=401,
                detail="Invalid token type",
                headers={"WWW-Authenticate": "Bearer"},
            )
        
        user_id = payload.get("user_id")
        username = payload.get("username")
        logger.debug(f"Token validated successfully for user {username} (ID: {user_id})")
        return payload
    except jwt.ExpiredSignatureError:
        logger.warning("JWT token has expired")
        raise HTTPException(
            status_code=401,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError as e:
        logger.warning(f"Invalid JWT token: {str(e)}")
        raise HTTPException(
            status_code=401,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception as e:
        logger.error(f"Unexpected error validating JWT: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=401,
            detail="Authentication error",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def check_auth_required(user: Optional[Dict[str, Any]] = Depends(get_current_user_optional)) -> Optional[Dict[str, Any]]:
    """Returns the authenticated user, or None when authentication is off. Raises 401 when authentication
    is on and the request carries no valid token, and 503 when the security settings cannot be read, so an
    error never opens the API."""
    if not web_service or not web_service.web_db:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Web interface is not ready")
    
    try:
            
        
        settings = await web_service.web_db.get_security_settings()
        
        
        auth_enabled = settings.get("auth_enabled", False)
        
        if auth_enabled:
            if not user:
                logger.debug("Authentication required but no valid token was provided")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication required",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            # A token outlives a removed account by up to its lifetime; the account must still be there
            if not await web_service.web_db.get_active_username(user.get("user_id")):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="This account no longer exists",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            return user
        
        return user
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Could not check authentication: {type(e).__name__}: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Security settings unavailable")


async def may_change(user: Optional[Dict[str, Any]]) -> bool:
    """Whether a request may change things: always while sign-in is off, when anyone may, and otherwise only for an
    admin account, looked up on every request so a changed role counts at once."""
    settings = await web_service.web_db.get_security_settings()
    if not settings.get("auth_enabled", False):
        return True
    return user is not None and await web_service.web_db.is_admin_account(user.get("user_id"))


async def check_admin_required(user: Optional[Dict[str, Any]] = Depends(check_auth_required)) -> Optional[Dict[str, Any]]:
    """check_auth_required for a route that changes something: a view-only account is refused with 403. Answers 503,
    as that check does, when the security settings cannot be read."""
    try:
        allowed = await may_change(user)
    except Exception as e:
        logger.error(f"Could not check the account's role: {type(e).__name__}: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Security settings unavailable")
    if not allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="This account can view but not change anything")
    return user


async def check_webhook_key_auth(user: Optional[Dict[str, Any]] = Depends(get_current_user_optional)) -> Optional[Dict[str, Any]]:
    """
    Special auth check for webhook API key management.
    Allows access if:
    1. User is authenticated (normal flow)
    2. No admin users exist yet (setup flow)
    3. Auth is disabled (no auth required)
    """
    logger.info(f"[WEBHOOK_KEY_AUTH] Starting webhook key auth check - user provided: {user is not None}")
    
    try:
        # Check if web_service is initialized
        if not web_service or not web_service.web_db:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Web interface is not ready")
        
        # Get security settings
        settings = await web_service.web_db.get_security_settings()
        auth_enabled = settings.get("auth_enabled", False)
        
        # If auth is disabled, allow access
        if not auth_enabled:
            logger.info("[WEBHOOK_KEY_AUTH] Auth disabled, allowing access")
            return user  # Return user if provided, None otherwise
        
        # Check if any admin accounts exist
        try:
            has_admin = await web_service.web_db.count_users() > 0
        except Exception as e:
            logger.error(f"Could not count users: {e}")
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Security settings unavailable")
        
        # If no admin exists, allow access for initial setup
        if not has_admin:
            logger.info("[WEBHOOK_KEY_AUTH] No admin user exists, allowing access for setup")
            return None  # Return None to indicate anonymous/setup access
        
        # Admin exists and auth is enabled, require authentication
        if not user:
            logger.warning("[WEBHOOK_KEY_AUTH] Authentication required but no valid user token provided")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        
        logger.info(f"[WEBHOOK_KEY_AUTH] User authenticated: {user.get('username', 'unknown')}")
        return user
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Could not check webhook key access: {type(e).__name__}: {e}", exc_info=True)
        
        # Database exists but error occurred - deny access for security
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Authentication service temporarily unavailable"
        )


async def check_webhook_key_change(user: Optional[Dict[str, Any]] = Depends(check_webhook_key_auth)) -> Optional[Dict[str, Any]]:
    """check_webhook_key_auth for creating or revoking a key: a signed-in view-only account is refused with 403, while
    the setup flow, before any account exists, stays open as that check leaves it."""
    if user is not None and not await may_change(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="This account can view but not change anything")
    return user


# ==================== Service Manager ====================

class WebInterfaceService:
    """Main service class for web interface operations"""
    
    def __init__(self, webhook_service: Optional[WebhookService] = None):
        self.webhook_service = webhook_service
        self.config = None
        self._config_digest: Optional[str] = None  # SHA-256 of the config.json contents self.config was read from
        self.jellyfin = None  # Own Jellyfin client for web interface
        self.db = None  # Own database connection for web interface
        # Opened in server.data_dir once the configuration has loaded
        self.web_db: Optional[WebDatabaseManager] = None
        self.ssl_manager: Optional[SSLManager] = None
        self.jwt_secret_key: Optional[str] = None  # The secret sign-in tokens are signed with
        self.backup_manager = None  # Will be initialized after config is loaded
        self.stats_refresh: Optional[asyncio.Task] = None  # The running background refresh of the Jellyfin statistics
        self.periodic_refresh: Optional[asyncio.Task] = None  # The loop refreshing them every 30 minutes
        self.logger = get_web_logger("jellynouncer.web_interface")
        self.logger.debug("Initializing WebInterfaceService")
        
        if webhook_service:
            self.logger.debug("WebhookService provided - will have access to main database")
        else:
            self.logger.debug("No WebhookService - running in standalone mode")
        
    async def open_data_files(self) -> None:
        """Opens what the web interface keeps in server.data_dir: the web database, the sign-in token secret, and
        the SSL folder that certificate signing requests keep their keys in."""
        data_dir = Path(self.config.server.data_dir)
        self.web_db = WebDatabaseManager(web_database_path(data_dir))
        await self.web_db.initialize()
        if environment_flag(RESET_SIGN_IN_VARIABLE):
            settings = await self.web_db.get_security_settings()
            await self.web_db.update_security_settings(False, settings.get("require_webhook_auth", False))
            self.logger.warning(f"Sign-in is off because {RESET_SIGN_IN_VARIABLE} is set: set a new password in the "
                                "Turn on sign-in window, turn sign-in on, then remove the variable")
        self.jwt_secret_key = jwt_secret(data_dir, self.logger)
        self.ssl_manager = SSLManager(str(web_database_path(data_dir)), cert_dir=data_dir / "ssl")
        await self.ssl_manager.initialize()

    async def initialize(self):
        """Initialize the web interface service: the configuration, then the files it keeps in server.data_dir"""
        self.logger.debug("Starting web interface service initialization")

        # Load configuration
        self.logger.debug("Loading configuration...")
        try:
            config_validator = ConfigurationValidator()
            self.config = config_validator.load_and_validate_config()
            self.logger.debug(f"Configuration loaded successfully from {config_validator.config_path if hasattr(config_validator, 'config_path') else 'default path'}")

            self.logger.debug("Opening the web database, the token secret and the SSL folder...")
            await self.open_data_files()

            # Initialize backup manager with config
            self.logger.debug("Initializing backup manager...")
            self.backup_manager = BackupManager(self.config.backup, backup_paths(self.config))
            await self.backup_manager.start_scheduler()
            self.logger.debug("Backup manager initialized and scheduler started")
            
            # Initialize Jellyfin API client
            self.logger.debug("Initializing Jellyfin API client...")
            try:
                # Log the config we're using
                self.logger.debug(f"Jellyfin config - Server URL: {self.config.jellyfin.server_url if self.config.jellyfin else 'None'}")
                self.logger.debug(f"Jellyfin config - Has API Key: {bool(self.config.jellyfin.api_key) if self.config.jellyfin else False}")
                self.logger.debug(f"Jellyfin config - User ID: {self.config.jellyfin.user_id if self.config.jellyfin else 'None'}")
                
                self.jellyfin = JellyfinAPI(self.config.jellyfin)
                if await self.jellyfin.connect():
                    self.logger.info("Connected to Jellyfin API successfully")
                    # Try to get initial stats
                    try:
                        stats = await self.jellyfin.get_server_stats()
                        self.logger.info(f"Initial Jellyfin stats retrieved: {stats.get('server_name', 'Unknown')} v{stats.get('server_version', 'Unknown')}")
                    except Exception as stats_e:
                        self.logger.warning(f"Could not retrieve initial stats: {stats_e}")
                else:
                    self.logger.warning("Failed to connect to Jellyfin API - stats will be limited")
                    self.jellyfin = None
            except Exception as e:
                self.logger.error(f"Jellyfin API initialization failed: {e}", exc_info=True)
                self.jellyfin = None
            
            # Initialize main database connection
            self.logger.debug("Initializing main database connection...")
            if self.config and self.config.database:
                import os
                db_path = self.config.database.path
                self.logger.debug(f"Database config: path={db_path}")
                self.logger.debug(f"Database file exists: {os.path.exists(db_path)}")
                self.logger.debug(f"Database file absolute path: {os.path.abspath(db_path)}")
                self.logger.debug(f"Current working directory: {os.getcwd()}")
            else:
                self.logger.debug(f"Database config: None")
            try:
                if not self.config.database:
                    self.logger.warning("No database configuration found - running without database")
                    self.db = None
                else:
                    self.logger.debug(f"Creating DatabaseManager with path: {self.config.database.path}")
                    if DatabaseManager is None:
                        self.logger.error("DatabaseManager class is None - import failed")
                        self.db = None
                    else:
                        self.db = DatabaseManager(self.config.database)
                        self.logger.debug("DatabaseManager created, calling initialize()...")
                        await self.db.initialize()
                        self.logger.info(f"Connected to main database successfully at {self.config.database.path}")
                        
                        # Test the connection
                        test_stats = await self.db.get_stats()
                        self.logger.debug(f"Database test query successful - total items: {test_stats.get('total_items', 0)}")
            except ImportError as e:
                self.logger.error(f"Failed to import DatabaseManager: {e}")
                self.db = None
            except FileNotFoundError as e:
                self.logger.error(f"Database file not found: {e}")
                self.db = None
            except Exception as e:
                self.logger.error(f"Main database initialization failed: {e}", exc_info=True)
                self.logger.debug(f"Exception type: {type(e).__name__}")
                self.logger.debug(f"Exception args: {e.args}")
                self.db = None
                
        except Exception as e:
            self.logger.error(f"Failed to load configuration: {e}", exc_info=True)
            raise
        
        self.periodic_refresh = asyncio.create_task(self._periodic_stats_refresh())
        self.logger.info("Started periodic Jellyfin stats refresh task")

    async def stop_background_tasks(self) -> None:
        """Cancels the periodic and the on-demand Jellyfin statistics refreshes and waits for them to end."""
        for task in (self.periodic_refresh, self.stats_refresh):
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
    
    async def _periodic_stats_refresh(self):
        """Periodically refresh Jellyfin stats"""
        # Do initial refresh immediately on startup
        try:
            self.logger.info("Performing initial Jellyfin stats collection...")
            await self.refresh_jellyfin_stats()
            self.logger.info("Initial Jellyfin stats collection complete")
        except Exception as e:
            self.logger.error(f"Initial stats refresh failed: {e}")
        
        # Then refresh periodically
        while True:
            try:
                # Wait 30 minutes between refreshes
                await asyncio.sleep(1800)
                
                # Refresh stats
                self.logger.debug("Refreshing Jellyfin stats...")
                await self.refresh_jellyfin_stats()
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.logger.error(f"Error in periodic stats refresh: {e}")
                # Wait 5 minutes before retry on error
                await asyncio.sleep(300)
    
    def refresh_stats_in_background(self) -> None:
        """Starts a background refresh of the Jellyfin statistics unless one is running, keeping the task, so the
        overview requests made while the statistics are stale share one refresh."""
        if self.stats_refresh is None or self.stats_refresh.done():
            self.stats_refresh = asyncio.create_task(self.refresh_jellyfin_stats())

    async def refresh_jellyfin_stats(self) -> Dict[str, Any]:
        """
        Refresh Jellyfin server statistics and store in database.
        
        Returns:
            Latest statistics dictionary
        """
        try:
            # Use web interface's own Jellyfin client first
            if self.jellyfin:
                self.logger.debug("Fetching stats from Jellyfin server using web interface client...")
                stats = await self.jellyfin.get_server_stats()
                self.logger.debug(f"Retrieved Jellyfin stats: {len(stats)} fields")
                
                # Save to web database
                if self.web_db:
                    self.logger.debug("Saving stats to web database...")
                    await self.web_db.save_jellyfin_stats(stats)
                    self.logger.info(f"Jellyfin stats saved to web database successfully")
                else:
                    self.logger.warning("Web database not available to save Jellyfin stats")
                
                return stats
            # Fall back to webhook service if available
            elif self.webhook_service and self.webhook_service.jellyfin:
                self.logger.debug("Fetching stats from Jellyfin server via webhook service...")
                stats = await self.webhook_service.jellyfin.get_server_stats()
                self.logger.debug(f"Retrieved Jellyfin stats: {len(stats)} fields")
                
                # Save to web database
                if self.web_db:
                    self.logger.debug("Saving stats to web database...")
                    await self.web_db.save_jellyfin_stats(stats)
                    self.logger.info(f"Jellyfin stats saved to web database successfully")
                
                return stats
            else:
                self.logger.warning(f"Cannot fetch Jellyfin stats - jellyfin: {self.jellyfin is not None}, webhook_service: {self.webhook_service is not None}")
                # Try to get from web database
                if self.web_db:
                    self.logger.debug("Fetching cached stats from web database...")
                    return await self.web_db.get_latest_jellyfin_stats()
                
            return {}
        except Exception as e:
            self.logger.error(f"Failed to refresh Jellyfin stats: {e}", exc_info=True)
            return {}
    
    async def get_overview_stats(self) -> OverviewStats:
        """Get statistics for the overview page"""
        import psutil
        from datetime import datetime, timezone
        
        self.logger.debug("Starting get_overview_stats...")
        
        stats = {
            "total_items": 0,
            "items_today": 0,
            "recent_notifications": [],
            "system_health": {
                "database": "connected",
                "database_size_mb": 0,
                "uptime_hours": 0,
                "cpu_usage": 0,
                "memory_usage": 0,
                "disk_usage": 0
            },
            "jellyfin_stats": None,  # Will be populated from database
            "synced_items": SyncedItems(),  # Initialize with default SyncedItems model
            "webhook_stats": {
                "received": 0,
                "processed": 0,
                "failed": 0,
                "processing_rate": 0.0
            },
            "notification_stats": {
                "sent": 0,
                "failed": 0,
                "queued": 0,
                "success_rate": 0.0
            },
            "filtering_stats": {
                "renames_filtered": 0,
                "deletes_filtered": 0,
                "mass_renames_caught": 0,
                "library_items_filtered": 0,
                "metadata_only": 0
            },
            "channel_routing": {
                "default": 0,
                "movies": 0,
                "tv": 0,
                "music": 0
            },
            "historical_stats": {
                "hourly": [],
                "totals": {},
                "period_hours": 24
            }
        }
        
        # System metrics
        try:
            # CPU and Memory
            # Usage since the previous call, without the 0.1 s wait an interval would block the event loop for
            stats["system_health"]["cpu_usage"] = psutil.cpu_percent(interval=None)
            memory = psutil.virtual_memory()
            stats["system_health"]["memory_usage"] = memory.percent
            
            # Disk usage of the data directory, and the size of the library database
            if self.config is not None:
                data_dir = Path(self.config.server.data_dir)
                if data_dir.exists():
                    stats["system_health"]["disk_usage"] = psutil.disk_usage(str(data_dir)).percent
                db_path = Path(self.config.database.path)
                if db_path.exists():
                    stats["system_health"]["database_size_mb"] = round(db_path.stat().st_size / (1024 * 1024), 2)
            
            # How long this service has been running
            stats["system_health"]["uptime_hours"] = round((time.time() - psutil.Process().create_time()) / 3600, 1)
            
        except Exception as e:
            self.logger.warning(f"Could not get system metrics: {e}")
        
        # Get Jellyfin stats from database
        try:
            self.logger.debug(f"Attempting to get Jellyfin stats - web_db: {self.web_db is not None}")
            jellyfin_stats = None
            if self.web_db:
                self.logger.debug("Getting stats from web database...")
                jellyfin_stats = await self.web_db.get_latest_jellyfin_stats()
            
            self.logger.debug(f"Retrieved jellyfin_stats: {bool(jellyfin_stats)}")
            
            if jellyfin_stats:
                # Check if stats are stale (older than 1 hour)
                if 'last_check' in jellyfin_stats:
                    last_check = datetime.fromisoformat(jellyfin_stats['last_check'])
                    if (datetime.now(timezone.utc) - last_check).total_seconds() > 3600:
                        self.logger.debug("Stats are stale, triggering refresh...")
                        self.refresh_stats_in_background()
                
                stats["jellyfin_stats"] = jellyfin_stats
            else:
                self.logger.debug("No stats in database, triggering refresh and providing defaults...")
                # No stats in database, trigger refresh and provide defaults
                self.refresh_stats_in_background()
                # Provide default structure for Jellyfin stats
                stats["jellyfin_stats"] = {
                    "server_name": "Unknown",
                    "server_version": "Unknown",
                    "server_id": None,
                    "server_status": "unknown",
                    "total_users": 0,
                    "active_users": 0,
                    "total_items": 0,
                    "movie_count": 0,
                    "series_count": 0,
                    "season_count": 0,
                    "episode_count": 0,
                    "music_count": 0,
                    "music_album_count": 0,
                    "photo_count": 0,
                    "book_count": 0,
                    "total_size_gb": 0,
                    "total_play_count": 0,
                    "total_watch_time_minutes": 0,
                    "library_stats": {},
                    "plugin_stats": {},
                    "last_check": None,
                    "last_error": None
                }
        except Exception as e:
            self.logger.warning(f"Could not get Jellyfin stats: {e}")
            # Provide default Jellyfin stats structure on error
            if not stats.get("jellyfin_stats"):
                stats["jellyfin_stats"] = {
                    "server_name": "Error",
                    "server_version": "Unknown",
                    "server_id": None,
                    "server_status": "error",
                    "total_users": 0,
                    "active_users": 0,
                    "total_items": 0,
                    "movie_count": 0,
                    "series_count": 0,
                    "season_count": 0,
                    "episode_count": 0,
                    "music_count": 0,
                    "music_album_count": 0,
                    "photo_count": 0,
                    "book_count": 0,
                    "total_size_gb": 0,
                    "total_play_count": 0,
                    "total_watch_time_minutes": 0,
                    "library_stats": {},
                    "plugin_stats": {},
                    "last_check": None,
                    "last_error": str(e)
                }
        
        # Get historical statistics from web database
        self.logger.debug("Fetching historical notification stats...")
        try:
            historical_stats = await self.web_db.get_notification_stats(hours=24)
            self.logger.debug(f"Historical stats retrieved: {len(historical_stats.get('hourly', []))} hourly records")
            stats["historical_stats"] = historical_stats
            
            # Update totals with historical data if available
            if historical_stats.get("totals"):
                totals = historical_stats["totals"]
                
                # Webhook and notification statistics
                stats["webhook_stats"] = {
                    "received": totals.get("total_webhooks_received", 0),
                    "processed": totals.get("total_webhooks_processed", 0),
                    "failed": totals.get("total_webhooks_failed", 0),
                    "processing_rate": round((totals.get("total_webhooks_processed", 0) / max(totals.get("total_webhooks_received", 1), 1)) * 100, 1)
                }
                
                stats["notification_stats"] = {
                    "sent": totals.get("total_sent", 0),
                    "failed": totals.get("total_failed", 0),
                    "queued": totals.get("total_queued", 0),
                    "success_rate": round((totals.get("total_sent", 0) / max(totals.get("total_sent", 0) + totals.get("total_failed", 0), 1)) * 100, 1)
                }
                
                stats["filtering_stats"] = {
                    "renames_filtered": totals.get("total_renames_filtered", 0),
                    "deletes_filtered": totals.get("total_deletes_filtered", 0),
                    "mass_renames_caught": totals.get("total_mass_renames", 0),
                    "library_items_filtered": totals.get("total_library_items_filtered", 0),
                    "metadata_only": totals.get("total_metadata_only", 0)
                }
                
                stats["channel_routing"] = {
                    "default": totals.get("total_sent_default", 0),
                    "movies": totals.get("total_sent_movies", 0),
                    "tv": totals.get("total_sent_tv", 0),
                    "music": totals.get("total_sent_music", 0)
                }
                
                # Legacy fields for compatibility
                stats["total_items"] = totals.get("total_sent", 0)
                new_items = totals.get("total_new") or 0
                upgraded_items = totals.get("total_upgraded") or 0
                stats["items_today"] = new_items + upgraded_items
                self.logger.debug(f"Stats from historical data: total_items={stats['total_items']}, items_today={stats['items_today']}")
            else:
                self.logger.debug("No historical totals available, using defaults")
                # Defaults are already set in the initial stats dictionary
        except Exception as e:
            self.logger.error(f"Error getting historical stats: {e}", exc_info=True)
            # Keep defaults that were already set
        
        # Get statistics from main database if webhook service is available
        self.logger.debug(f"Checking database availability: self.db={self.db is not None}, webhook_service.db={hasattr(self.webhook_service, 'db') if self.webhook_service else False}")
        
        if self.db or (self.webhook_service and hasattr(self.webhook_service, 'db') and self.webhook_service.db):
            try:
                # Get comprehensive database stats
                if self.db:
                    self.logger.debug("Using web interface's own database connection")
                    db_stats = await self.db.get_stats()
                    self.logger.debug(f"Database stats retrieved: {db_stats.keys() if db_stats else 'None'}")
                else:
                    self.logger.debug("Using webhook service's database connection")
                    db_stats = await self.webhook_service.db.get_stats()
                    self.logger.debug(f"Database stats retrieved via webhook service: {db_stats.keys() if db_stats else 'None'}")
                
                # Store synced items information
                stats["synced_items"] = SyncedItems(
                    total=db_stats.get("total_items", 0),
                    by_type=db_stats.get("item_counts", {}),
                    database_size_mb=db_stats.get("db_size_mb", 0),
                    last_sync_time=db_stats.get("last_sync_time"),
                    sync_type=db_stats.get("sync_type"),
                    last_full_check=db_stats.get("last_full_check"),
                    recent_additions=db_stats.get("recent_additions", 0),
                    **sync_progress_fields(db_stats.get("sync_progress"), datetime.now(timezone.utc))
                )
                
                # Also update legacy fields for compatibility
                stats["total_items"] = db_stats.get("total_items", 0)
                
                # Get recent notifications from notification history (last 24 hours, max 10 items)
                try:
                    if self.web_db:
                        # Use the actual notification history with delivery status
                        recent_notifications = await self.web_db.get_recent_notifications(limit=10, hours=24)
                        stats["recent_notifications"] = recent_notifications
                    else:
                        # Fallback to old method if web_db not available
                        if self.db:
                            recent = await self.db.get_recent_changes(limit=10)
                        else:
                            recent = await self.webhook_service.db.get_recent_changes(limit=10)
                        stats["recent_notifications"] = [
                            {
                                "id": item.get("id"),
                                "name": item.get("name", "Unknown"),
                                "type": item.get("media_type"),
                                "event": item.get("last_event"),
                                "status": "pending",  # Old method doesn't track status
                                "timestamp": item.get("last_updated")
                            }
                            for item in recent
                        ]
                except Exception as e:
                    self.logger.warning(f"Failed to get recent notifications: {e}")
                    stats["recent_notifications"] = []

            except Exception as e:
                self.logger.error(f"Failed to get database statistics: {e}", exc_info=True)
                self.logger.debug(f"Database error type: {type(e).__name__}")
                self.logger.debug(f"Database error details: {e.args}")
                stats["system_health"]["database"] = f"error: {str(e)[:50]}"  # Include error snippet
                # Keep default values for synced_items that were already set
        else:
            # Running in standalone mode without webhook service
            self.logger.warning("No database connection available")
            self.logger.debug(f"Standalone mode details: self.db={self.db}, webhook_service={self.webhook_service is not None}")
            if self.webhook_service:
                self.logger.debug(f"Webhook service exists but has no db: {hasattr(self.webhook_service, 'db')}")
            stats["system_health"]["database"] = "not connected"
            # Keep all default values that were already set
        
        self.logger.debug(f"Returning overview stats: total_items={stats.get('total_items', 0)}, items_today={stats.get('items_today', 0)}, has_historical={bool(stats.get('historical_stats'))}")
        return OverviewStats(**stats)
    
    async def get_config(self, include_sensitive: bool = False) -> Dict[str, Any]:
        """The configuration in force: config.json with the settings environment variables set applied, its
        secrets masked unless include_sensitive. The file is read again whenever its contents changed since it
        was last read here, as a restore or an edit by hand changes them; contents that do not validate leave the
        configuration last read."""
        try:
            contents = CONFIG_FILE.read_bytes()
            digest = hashlib.sha256(contents).hexdigest()
            if self.config is None or digest != self._config_digest:
                self.config = ConfigurationValidator().validate_config_data(json.loads(contents))
                self._config_digest = digest
        except (OSError, ValueError) as error:
            if self.config is None:
                raise
            self.logger.warning(f"config.json could not be read again ({error}); showing the configuration last read")
        
        config_dict = self.config.model_dump()
        
        # Remove sensitive information unless requested
        if not include_sensitive:
            mask_config_secrets(config_dict)
        
        return config_dict
    
    async def update_config(self, section: str, key: str, value: Any) -> bool:
        """Sets one setting in config.json. Raises ValueError for a setting an environment variable sets, since
        the variable keeps setting it whatever the file says."""
        config_path = Path("config/config.json")
        variable = environment_overrides().get(f"{section}.{key}")
        if variable:
            raise ValueError(f"{section}.{key} is set by the {variable} environment variable; change it there")

        try:
            # Load current config
            with open(config_path, 'r') as f:
                config_data = json.load(f)
            
            # Update the value; a secret sent back as the placeholder keeps its stored value. The saved file keeps no
            # retired setting.
            if section not in config_data:
                config_data[section] = {}
            if not is_placeholder(value):
                config_data[section][key] = value
            drop_retired_settings(config_data)

            # Validate the configuration as the application will run it
            validated_config = ConfigurationValidator().validate_config_data(config_data)

            # Save the updated config
            with open(config_path, 'w') as f:
                json.dump(config_data, f, indent=2)

            # Update in-memory config
            self.config = validated_config

            self.logger.info(f"Updated config: {section}.{key}")
            return True

        except ValidationError as e:
            summary = validation_error_summary(e)
            self.logger.error(f"Failed to update config: {summary}")
            raise ValueError(f"Configuration update failed: {summary}")
        except Exception as e:
            self.logger.error(f"Failed to update config: {e}")
            raise ValueError(f"Configuration update failed: {str(e)}")
    
    def templates_dir(self) -> Path:
        """The configured template directory, or ./templates before the configuration has loaded."""
        if self.config is not None:
            return Path(self.config.templates.directory)
        return Path("templates")

    async def get_templates(self) -> List[Dict[str, Any]]:
        """Every template in the template directory, by name; is_default marks the ones Jellynouncer ships, which
        can be restored to the shipped version."""
        templates = []
        shipped = shipped_template_names()

        for template_file in self.templates_dir().glob("*.j2"):
            templates.append({
                "name": template_file.stem,
                "filename": template_file.name,
                "size": template_file.stat().st_size,
                "modified": template_file.stat().st_mtime,
                "is_default": template_file.name in shipped
            })
        
        return sorted(templates, key=lambda x: x["name"])
    
    async def get_template_content(self, name: str) -> str:
        """Returns a template's text; raises ValueError for an invalid name or a missing template."""
        path = template_path(self.templates_dir(), name)

        if not path.exists():
            raise ValueError(f"Template {name} not found")

        with open(path, 'r') as f:
            return f.read()
    
    async def save_template(self, name: str, content: str) -> bool:
        """Saves a template; a name that is not an existing template is stored as custom_<name>. Raises
        ValueError for an invalid name or invalid Jinja2 syntax."""
        templates_dir = self.templates_dir()
        if not name.startswith("custom_") and not template_path(templates_dir, name).exists():
            name = f"custom_{name}"

        path = template_path(templates_dir, name)

        try:
            from jinja2 import TemplateSyntaxError
            try:
                create_template_environment(templates_dir).parse(content)
            except TemplateSyntaxError as e:
                raise ValueError(f"Invalid Jinja2 syntax: {str(e)}")

            with open(path, 'w') as f:
                f.write(content)
            
            self.logger.info(f"Saved template: {name}")
            return True
            
        except ValueError:
            raise  # Re-raise validation errors
        except Exception as e:
            self.logger.error(f"Failed to save template: {e}")
            raise
    
    async def restore_default_template(self, name: str) -> bool:
        """Replaces a template with the shipped one of the same name; raises ValueError when there is none."""
        restore_shipped_template(name, self.templates_dir())
        self.logger.info(f"Restored default template: {name}")
        return True
    
    async def get_logs(self, query: LogQuery) -> List[Dict[str, Any]]:
        """Get log entries based on query parameters"""
        log_path = resolve_log_file(query.file)

        logs = []
        current_log = None
        
        try:
            with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
                # Read last N lines (but we need more to handle multi-line entries)
                # Read extra lines to account for multi-line messages; a line's console color codes are dropped, as a
                # page shows them as text
                lines = [ANSI_ESCAPE.sub('', line) for line in f.readlines()[-(query.lines * 3):]]

                for line in lines:
                    # Check if this line starts a new log entry
                    match = LOG_ENTRY_START.match(line)

                    if match:
                        # Save previous log entry if it exists and passes filters
                        if current_log and log_entry_matches(query, current_log["level"], current_log["component"],
                                                             current_log["message"]):
                            logs.append(current_log)
                        
                        # Start new log entry
                        current_log = {
                            "timestamp": match.group(1),
                            "level": match.group(2),
                            "component": match.group(3),
                            "message": match.group(4)
                        }
                    elif current_log:
                        # This is a continuation line - append to current log's message
                        # Preserve the newline for multi-line messages
                        current_log["message"] += "\n" + line.rstrip()
                    # If no current_log and line doesn't match pattern, skip it
                
                # Don't forget the last log entry
                if current_log and log_entry_matches(query, current_log["level"], current_log["component"],
                                                     current_log["message"]):
                    logs.append(current_log)
                
                # Limit to requested number of entries (take from the end)
                logs = logs[-query.lines:]
                
        except Exception as e:
            self.logger.error(f"Failed to read logs: {e}")
            raise
        
        return logs


# ==================== FastAPI Application ====================

# Global service instance
web_service = WebInterfaceService()


def hsts_header() -> Optional[str]:
    """The Strict-Transport-Security value of an HTTPS response: max-age=ssl.hsts_max_age while ssl.hsts_enabled is
    on, and none while it is off or before the configuration has loaded. A save on the Configuration page applies
    to the next response."""
    config = web_service.config
    if config is None or not config.ssl.hsts_enabled:
        return None
    return f"max-age={config.ssl.hsts_max_age}"


def fail2ban_database() -> str:
    """The database failed sign-ins and bans are kept in, fail2ban.db in server.data_dir. Fail2BanMiddleware asks
    for it when the first request arrives, once the configuration has loaded."""
    return str(Path(data_directory(web_service.config)) / "fail2ban.db")

@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    """Manage application lifecycle"""
    # Initialize logging first (with colors): server.log_level and server.log_dir, which LOG_LEVEL and LOG_DIR
    # override; those variables or the defaults when the configuration does not load
    try:
        log_config = ConfigurationValidator().load_and_validate_config()
    except SystemExit:
        log_config = None
    log_level, log_dir = logging_settings(log_config)

    setup_web_logging(log_level, log_dir, every_component=True)

    # Re-get the logger to ensure it has the colored formatter for web
    global logger
    logger = get_web_logger("jellynouncer.web_api")

    # Startup
    logger.info("=" * 60)
    logger.info("Starting Jellynouncer Web Interface...")
    logger.info("=" * 60)

    logger.debug(f"Environment variables:")
    logger.debug(f"  Log level: {log_level}")
    logger.debug(f"  Log directory: {log_dir}")
    logger.debug(f"  WEB_PORT: {os.environ.get('WEB_PORT', '1985')}")
    logger.debug(f"  JELLYNOUNCER_RUN_MODE: {os.environ.get('JELLYNOUNCER_RUN_MODE', 'all')}")
    logger.debug(f"  JWT_SECRET_KEY: {'SET' if os.environ.get('JWT_SECRET_KEY', '').strip() else 'NOT SET'}")
    logger.debug(f"  Working directory: {os.getcwd()}")
    logger.debug(f"  Python version: {sys.version}")
    
    logger.info(f"Web logs will be written to {log_dir}/jellynouncer-web.log")
    
    try:
        logger.debug("Initializing web service...")
        await web_service.initialize()
        logger.debug("Web service initialization complete")
    except Exception as e:
        logger.error(f"Failed to initialize web service: {str(e)}", exc_info=True)
        raise
    
    logger.info("Web interface ready")
    
    # Start background task for cleaning up old notification history
    cleanup_task = None
    async def cleanup_old_notifications():
        """Background task to clean up notification history older than 7 days"""
        logger.info("Starting notification history cleanup task")
        while True:
            try:
                await asyncio.sleep(86400)  # Run once per day (24 hours)
                if web_service.web_db:
                    await web_service.web_db.cleanup_old_notifications(days=7)
                    logger.info("Cleaned up notification history older than 7 days")
            except Exception as e:
                logger.error(f"Failed to cleanup old notifications: {e}")
                await asyncio.sleep(3600)  # On error, wait 1 hour before retry
    
    cleanup_task = asyncio.create_task(cleanup_old_notifications())
    
    logger.info("Web interface startup complete")
    logger.debug(f"Total registered routes: {len(app_instance.routes)}")
    
    yield
    
    # Shutdown
    logger.info("=" * 60)
    logger.info("Shutting down web interface...")
    logger.info("=" * 60)
    
    # Cancel background cleanup task
    if cleanup_task:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
    
    await web_service.stop_background_tasks()


# Create FastAPI app. The interactive /docs and /redoc pages are off: they load scripts from a CDN, which the
# Content-Security-Policy does not allow. The wiki's Web API Reference
# (wiki/content/docs/reference/Web-API-Reference.md) documents the API.
app = FastAPI(
    title="Jellynouncer Web Interface",
    description="Web management interface for Jellynouncer",
    version=__version__,
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None
)

async def sign_in_is_on() -> bool:
    """Whether sign-in is on, from the web database's security settings; off until the database has opened."""
    if not web_service or not web_service.web_db:
        return False
    return (await web_service.web_db.get_security_settings()).get("auth_enabled", False)


# Added first, so it is inside the security middleware: a public client refused while sign-in is off still counts
# against the rate limit, and the refusal carries the security headers
app.add_middleware(LocalUntilSignInMiddleware, sign_in_on=sign_in_is_on)

# Setup security middleware - must be done immediately after app creation
security_config = {
    "rate_limit": 300,  # 300 requests per minute (5 per second) - much more reasonable for interactive use
    "rate_window": 60,
    "max_auth_attempts": 5,
    "ban_duration": 30,
    "exempt_paths": ["/webhook", "/health", "/api/health", "/api/auth/status", "/api/overview", "/api/config"],
    "hsts_header": hsts_header,
    "fail2ban_db": fail2ban_database,
    "enable_csp": True
}
setup_security_middleware(app, security_config)

# Request/Response logging middleware
@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Log all HTTP requests and responses with extensive debug information"""
    import time
    start_time = time.time()
    
    # Generate request ID for tracking
    request_id = secrets.token_hex(8)
    
    # Log incoming request with detailed information
    logger.debug(f"[{request_id}] Incoming request: {request.method} {request.url.path}")
    
    # Extra logging for static file requests to debug serving issues
    if not request.url.path.startswith("/api"):
        logger.debug(f"[{request_id}] Static file request detected")
        if "/assets/" in request.url.path:
            logger.debug(f"[{request_id}] Asset request: {request.url.path}")
        elif is_interface_page(request.url.path.lstrip("/")):
            logger.debug(f"[{request_id}] Interface page request: {request.url.path} - serves index.html")
    logger.debug(f"[{request_id}] Client: {request.client.host if request.client else 'unknown'}")
    # Names only: values carry bearer tokens, cookies, passwords and refresh tokens.
    logger.debug(f"[{request_id}] Header names: {sorted(request.headers.keys())}")
    logger.debug(f"[{request_id}] Query parameter names: {sorted(request.query_params.keys())}")
    
    # Log request body for POST/PUT/PATCH (be careful with sensitive data)
    if request.method in ["POST", "PUT", "PATCH"]:
        # Don't log auth endpoints bodies (contains passwords)
        if "/auth/" not in request.url.path:
            try:
                body = await request.body()
                if body:
                    # Size only: bodies carry configuration values such as API keys and webhook URLs.
                    logger.debug(f"[{request_id}] Request body size: {len(body)} bytes")
                # Need to recreate the request body stream
                from starlette.datastructures import Headers
                from starlette.requests import Request as StarletteRequest
                request = StarletteRequest(request.scope, request.receive)
                request._body = body
            except Exception as e:
                logger.debug(f"[{request_id}] Could not read request body: {e}")
    
    # Process the request
    try:
        response = await call_next(request)
    except Exception as e:
        # Log any unhandled exceptions
        logger.error(f"[{request_id}] Unhandled exception: {e}", exc_info=True)
        raise
    
    # Calculate processing time
    process_time = time.time() - start_time
    
    # Log response
    logger.debug(f"[{request_id}] Response status: {response.status_code}")
    logger.debug(f"[{request_id}] Processing time: {process_time:.3f}s")
    
    # The request's id, which its debug log lines carry; how long it took stays in the log, out of the answer, where
    # it would time the server's work for anyone
    response.headers["X-Request-ID"] = request_id
    
    # Log response details based on status code
    if response.status_code >= 400:
        logger.warning(f"[{request_id}] Error response: {response.status_code} for {request.method} {request.url.path}")
        if response.status_code == 404 and not request.url.path.startswith("/api"):
            logger.warning(f"[{request_id}] No file at {request.url.path} in the built web interface")
    elif response.status_code >= 300:
        logger.debug(f"[{request_id}] Redirect response: {response.status_code}")
    else:
        logger.debug(f"[{request_id}] Success response: {response.status_code}")
    
    return response

# Configure CORS - Disabled by default for security
# Can be enabled via environment variable if needed
cors_enabled = os.environ.get("JELLYNOUNCER_ENABLE_CORS", "false").lower() == "true"

def cors_options() -> Dict[str, Any]:
    """The CORSMiddleware options while JELLYNOUNCER_ENABLE_CORS is on: the origins JELLYNOUNCER_ALLOWED_ORIGINS
    names, separated by commas, every origin for *, or the local development servers' without it. A wildcard origin
    never carries credentials: every site could otherwise act with the browser's."""
    custom_origins = os.environ.get("JELLYNOUNCER_ALLOWED_ORIGINS", "")
    if custom_origins == "*":
        allowed_origins = ["*"]
    elif custom_origins:
        allowed_origins = [origin.strip() for origin in custom_origins.split(",")]
    else:
        allowed_origins = [
            "http://localhost:3000",
            "http://localhost:5173",
            "http://127.0.0.1:3000",
            "http://127.0.0.1:5173",
        ]
    return {"allow_origins": allowed_origins, "allow_credentials": allowed_origins != ["*"],
            "allow_methods": ["*"], "allow_headers": ["*"]}


if cors_enabled:
    cors = cors_options()
    logger.info(f"CORS enabled with origins: {cors['allow_origins']}")
    app.add_middleware(CORSMiddleware, **cors)
else:
    logger.debug("CORS disabled (default for security). Set JELLYNOUNCER_ENABLE_CORS=true to enable.")

def trusted_hosts() -> List[str]:
    """The host names the web interface answers to while JELLYNOUNCER_PRODUCTION has any value: those
    JELLYNOUNCER_ALLOWED_HOSTS names, separated by commas. None without the production flag or a named host."""
    if not os.environ.get("JELLYNOUNCER_PRODUCTION"):
        return []
    return [host.strip() for host in os.environ.get("JELLYNOUNCER_ALLOWED_HOSTS", "").split(",") if host.strip()]


# A request whose Host is not a trusted host is refused; with no trusted host, every host is answered
allowed_hosts = trusted_hosts()
if allowed_hosts:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    logger.info(f"Trusted host middleware enabled with hosts: {allowed_hosts}")
elif os.environ.get("JELLYNOUNCER_PRODUCTION"):
    logger.warning("JELLYNOUNCER_PRODUCTION is set but JELLYNOUNCER_ALLOWED_HOSTS names no host, so every host is "
                   "answered")

# Added last, so it is the outermost middleware: a body over the limit is refused before the request logger or
# anything else reads it
app.add_middleware(BodyLimitMiddleware)


# ==================== API Endpoints ====================

@app.post("/api/auth/login", response_model=TokenResponse)
async def login(user_login: UserLogin, request: Request):
    """Authenticate user and return JWT tokens"""
    client_ip = request.client.host if request.client else "unknown"
    logger.debug(f"Login attempt from {client_ip} for user: {user_login.username}")
    
    user = await web_service.web_db.verify_user(user_login.username, user_login.password)
    
    if not user:
        logger.warning(f"Failed login attempt for username: {user_login.username} from {client_ip}")
        # Log failed attempt
        await web_service.web_db.log_audit(
            None, "login_failed", f"Username: {user_login.username}", 
            request.client.host
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Wrong username or password"
        )
    
    logger.debug(f"User {user_login.username} authenticated successfully, creating tokens")
    
    tokens = await issue_tokens(user["id"], user["username"])
    await web_service.web_db.log_audit(user["id"], "login_success", None, client_ip)
    logger.info(f"User {user_login.username} logged in successfully from {client_ip}")
    return tokens


@app.post("/api/auth/refresh", response_model=TokenResponse)
async def refresh_token(refresh: RefreshRequest):
    """Exchanges a refresh token for a new access token and a new refresh token; the one sent stops working."""
    user_id = await web_service.web_db.consume_refresh_token(refresh.refresh_token)
    username = await web_service.web_db.get_active_username(user_id) if user_id else None
    if not username:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")
    return await issue_tokens(user_id, username)


@app.post("/api/auth/logout")
async def logout(refresh: RefreshRequest):
    """Ends the session a refresh token belongs to; the token stops working."""
    await web_service.web_db.revoke_refresh_token(refresh.refresh_token)
    return {"message": "Signed out"}


@app.get("/api/auth/status")
async def get_auth_status(user: Optional[Dict[str, Any]] = Depends(get_current_user_optional)):
    """Get authentication status (no auth required); can_change says whether the caller, by the token it sends, may
    change things or only view them"""
    logger.debug("Auth status check requested")
    settings = await web_service.web_db.get_security_settings()
    
    # Check if any admin accounts exist
    try:
        has_admin = await web_service.web_db.count_users() > 0
    except Exception as e:
        logger.error(f"Error checking for admin account: {e}")
        has_admin = False
    
    logger.debug(f"Returning auth status: auth_enabled={settings.get('auth_enabled', False)}, has_admin={has_admin}")
    # With sign-in off anyone can open the interface, so the account's name is shown to the setup window
    account = None if settings.get("auth_enabled") else next(iter(await web_service.web_db.accounts()), None)
    return {
        **settings,
        "has_admin": has_admin,
        "can_change": await may_change(user),
        **({"username": account[1]} if account else {}),
    }


@app.post("/api/auth/setup")
async def setup_authentication(user_create: UserCreate):
    """Creates the first account and turns authentication on; refused once any account exists"""
    user_id = await web_service.web_db.create_first_user(user_create.username, user_create.password, user_create.email)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Authentication already configured. Use login endpoint."
        )
    await web_service.web_db.update_security_settings(auth_enabled=True, require_webhook_auth=False)
    tokens = await issue_tokens(user_id, user_create.username)
    return {"message": "Authentication configured successfully", **tokens.model_dump()}


@app.post("/api/auth/reset-password")
async def reset_password(reset: PasswordReset, current_user: Optional[Dict] = Depends(check_auth_required)):
    """With sign-in off, gives the account a new password and ends its sessions. Refused while sign-in is on: the
    sign-in check stops a stranger, and a signed-in account changes its password with the current one."""
    settings = await web_service.web_db.get_security_settings()
    if settings.get("auth_enabled"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Sign-in is on. Change the password from the account menu instead.")
    account = next(iter(await web_service.web_db.accounts()), None)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="There is no account yet.")
    await web_service.web_db.reset_password(account[0], reset.new_password)
    await web_service.web_db.log_audit(account[0], "password_reset", "Set while sign-in was off", None)
    return {"username": account[1]}


@app.put("/api/auth/settings")
async def update_auth_settings(
    auth_enabled: bool,
    require_webhook_auth: bool,
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Update authentication settings"""
    # If disabling auth, ensure user is authenticated
    settings = await web_service.web_db.get_security_settings()
    
    if settings["auth_enabled"] and not auth_enabled:
        # Trying to disable auth - must be authenticated
        if not current_user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Must be authenticated to disable authentication"
            )
    
    await web_service.web_db.update_security_settings(auth_enabled, require_webhook_auth)
    
    if current_user:
        await web_service.web_db.log_audit(
            current_user.get("user_id"),
            "auth_settings_updated",
            f"Auth enabled: {auth_enabled}, Webhook auth: {require_webhook_auth}",
            None
        )
    
    return {"message": "Security settings updated", "auth_enabled": auth_enabled, "require_webhook_auth": require_webhook_auth}


@app.put("/api/auth/password", response_model=TokenResponse)
async def change_password(change: PasswordChange, current_user: Dict = Depends(get_current_user)):
    """Changes the signed-in user's password. Every session of the account ends; the response carries new
    tokens for this one."""
    user_id = current_user["user_id"]
    username = await web_service.web_db.get_active_username(user_id)
    if not username:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if not await web_service.web_db.verify_user(username, change.current_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    await web_service.web_db.update_user_password(user_id, change.new_password)
    await web_service.web_db.revoke_user_sessions(user_id)
    await web_service.web_db.log_audit(user_id, "password_changed", "Password changed successfully", None)
    return await issue_tokens(user_id, username)


@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
async def register(user_create: AccountCreate, current_user: Optional[Dict] = Depends(check_admin_required)):
    """Creates another account. Only a signed-in user can, whether or not sign-in is required; the first account
    comes from /api/auth/setup."""
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in to create accounts"
        )

    try:
        user_id = await web_service.web_db.create_user(
            user_create.username,
            user_create.password,
            user_create.email,
            is_admin=user_create.is_admin
        )
        kind = "admin" if user_create.is_admin else "view-only"

        await web_service.web_db.log_audit(
            current_user.get("user_id"),
            "user_created",
            f"Created {kind} user: {user_create.username}",
            None
        )

        return {"message": "User created successfully", "user_id": user_id, "is_admin": user_create.is_admin}

    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/auth/accounts")
async def list_accounts(current_user: Optional[Dict] = Depends(check_auth_required)):
    """Every account with whether it is an admin; any signed-in account may see them"""
    return {"accounts": [{"id": user_id, "username": username, "is_admin": is_admin}
                         for user_id, username, is_admin in await web_service.web_db.account_list()]}


@app.delete("/api/auth/accounts/{user_id}")
async def remove_account(user_id: int, current_user: Optional[Dict] = Depends(check_admin_required)):
    """Removes an account and ends its sessions; the last admin account stays"""
    refused = await web_service.web_db.remove_account(user_id)
    if refused == "missing":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="There is no such account")
    if refused == "last admin":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The last admin account cannot be removed")
    await web_service.web_db.log_audit(current_user.get("user_id") if current_user else None, "user_removed",
                                       f"Removed account {user_id}", None)
    return {"removed": user_id, "self": bool(current_user and current_user.get("user_id") == user_id)}


# ==================== Webhook API Key Management ====================

@app.get("/api/webhook-keys")
async def get_webhook_api_keys(current_user: Optional[Dict] = Depends(check_webhook_key_auth)):
    """Get all webhook API keys"""
    logger.debug(f"Webhook API keys requested by user: {current_user.get('username') if current_user else 'anonymous/setup'}")
    
    try:
        keys = await web_service.web_db.get_webhook_api_keys()
        logger.debug(f"Returning {len(keys)} webhook API keys")
        return {"keys": keys}
    except Exception as e:
        logger.error(f"Failed to get webhook API keys: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve API keys")


@app.post("/api/webhook-keys")
async def create_webhook_api_key(
    request: Dict[str, str],
    current_user: Optional[Dict] = Depends(check_webhook_key_change)
):
    """Create a new webhook API key"""
    name = request.get("name", "").strip()
    description = request.get("description", "").strip() or None
    
    if not name:
        raise HTTPException(status_code=400, detail="API key name is required")
    
    if len(name) > 100:
        raise HTTPException(status_code=400, detail="API key name must be 100 characters or less")
    
    try:
        # Create the API key
        created_by = current_user.get("user_id") if current_user else None
        key_info = await web_service.web_db.create_webhook_api_key(name, description, created_by)
        
        logger.info(f"Created webhook API key '{name}' (ID: {key_info['id']}) by user: {current_user.get('username') if current_user else 'setup/anonymous'}")
        
        # Log audit event if user is authenticated
        if current_user:
            await web_service.web_db.log_audit(
                current_user.get("user_id"),
                "webhook_api_key_created",
                f"Created webhook API key: {name}",
                None  # IP address parameter, not metadata dict
            )
        
        return {
            "success": True,
            "key": key_info["key"],  # Return the actual key only on creation
            "id": key_info["id"],
            "name": key_info["name"],
            "message": "API key created successfully. Save this key securely - it cannot be viewed again."
        }
    except Exception as e:
        logger.error(f"Failed to create webhook API key: {e}")
        raise HTTPException(status_code=500, detail="Failed to create API key")


@app.delete("/api/webhook-keys/{key_id}")
async def revoke_webhook_api_key(
    key_id: int,
    current_user: Optional[Dict] = Depends(check_webhook_key_change)
):
    """Revoke a webhook API key"""
    try:
        revoked_by = current_user.get("user_id") if current_user else None
        success = await web_service.web_db.revoke_webhook_api_key(key_id, revoked_by)
        
        if success:
            logger.info(f"Revoked webhook API key ID: {key_id} by user: {current_user.get('username') if current_user else 'system'}")
            
            # Log audit event if user is authenticated
            if current_user:
                await web_service.web_db.log_audit(
                    current_user.get("user_id"),
                    "webhook_api_key_revoked",
                    f"Revoked webhook API key ID: {key_id}",
                    None  # IP address parameter
                )
            
            return {"success": True, "message": "API key revoked successfully"}
        else:
            raise HTTPException(status_code=404, detail="API key not found or already revoked")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to revoke webhook API key: {e}")
        raise HTTPException(status_code=500, detail="Failed to revoke API key")


@app.get("/api/notifications")
async def get_notifications(
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    hours: int = Query(4, ge=1, le=24),
    current_user: Optional[Dict] = Depends(check_auth_required)
):
    """Get paginated notification history"""
    logger.debug(f"[API] Notifications requested - page: {page}, limit: {limit}, hours: {hours}")
    
    try:
        if web_service.web_db:
            total_count = await web_service.web_db.count_recent_notifications(hours=hours)
            notifications = await web_service.web_db.get_recent_notifications(
                limit=limit, hours=hours, offset=(page - 1) * limit)

            return {
                "notifications": notifications,
                "page": page,
                "limit": limit,
                "total": total_count,
                "total_pages": (total_count + limit - 1) // limit  # Ceiling division
            }
        else:
            return {
                "notifications": [],
                "page": 1,
                "limit": limit,
                "total": 0,
                "total_pages": 0
            }
    except Exception as e:
        logger.error(f"[API] Error fetching notifications: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to fetch notifications: {str(e)}")


@app.get("/api/overview", response_model=OverviewStats)
async def get_overview(current_user: Optional[Dict] = Depends(check_auth_required)):
    """Get overview statistics"""
    # The web interface polls this endpoint, so each call is logged at DEBUG only
    logger.debug(f"[ENDPOINT] /api/overview called - user: {current_user.get('username') if current_user else 'anonymous'}")
    try:
        result = await web_service.get_overview_stats()
        logger.debug("[ENDPOINT] /api/overview returning stats successfully")
        return result
    except Exception as e:
        logger.error(f"[ENDPOINT] /api/overview failed: {type(e).__name__}: {e}", exc_info=True)
        raise


@app.post("/api/overview/refresh")
async def refresh_overview(current_user: Optional[Dict] = Depends(check_auth_required)):
    """Force refresh all statistics including Jellyfin stats"""
    logger.info(f"[ENDPOINT] /api/overview/refresh called - user: {current_user.get('username') if current_user else 'anonymous'}")
    try:
        # The shared background refresh, which a refresh already running stands in for
        logger.info("Force refreshing Jellyfin stats...")
        web_service.refresh_stats_in_background()
        
        # Also get current stats
        result = await web_service.get_overview_stats()
        
        return {
            "success": True,
            "message": "Refresh initiated",
            "stats": result
        }
    except Exception as e:
        logger.error(f"[ENDPOINT] /api/overview/refresh failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# web_interface fields that are the security settings: they live in the web database and change through
# PUT /api/auth/settings, so the configuration page is shown them as they are and its saves leave them out
SECURITY_SETTING_FIELDS = ("auth_enabled", "require_webhook_auth")


@app.get("/api/config")
async def get_config(current_user: Optional[Dict] = Depends(check_auth_required)):
    """The configuration with its secrets masked, and in web_interface the security settings in force"""
    logger.debug(f"Config requested by user: {current_user.get('username') if current_user else 'anonymous'}")
    config = await web_service.get_config(include_sensitive=False)
    security = await web_service.web_db.get_security_settings()
    config["web_interface"].update({field: security[field] for field in SECURITY_SETTING_FIELDS})
    logger.debug(f"Returning config with {len(config)} sections")
    return config


@app.get("/api/config/environment")
async def get_config_environment(current_user: Optional[Dict] = Depends(check_auth_required)):
    """The settings environment variables set, as {"overrides": {setting key path joined with dots: variable
    name}}. The Configuration page shows them read-only, and saving the page leaves them as config.json has them."""
    return {"overrides": environment_overrides()}


def keep_file_setting(merged: Dict[str, Any], stored: Dict[str, Any], path: List[str]) -> None:
    """Puts the setting at path in merged back to its value in stored, or removes it when stored has none. A
    placeholder stored there becomes None, so the file never keeps one."""
    *sections, key = path
    for section in sections:
        merged = merged.get(section) if isinstance(merged, dict) else None
        stored = stored.get(section) if isinstance(stored, dict) else None
    if not isinstance(merged, dict):
        return
    if isinstance(stored, dict) and key in stored:
        merged[key] = None if is_placeholder(stored[key]) else stored[key]
    else:
        merged.pop(key, None)


@app.put("/api/config")
async def update_config(
    config_update: ConfigUpdate,
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Update configuration value"""
    logger.debug(f"Config update request: {config_update.section}.{config_update.key} by user {current_user.get('username') if current_user else 'anonymous'}")
    
    # Log the value type but not the actual value (could be sensitive)
    value_type = type(config_update.value).__name__
    logger.debug(f"Value type: {value_type}, is_none: {config_update.value is None}")
    
    try:
        success = await web_service.update_config(
            config_update.section,
            config_update.key,
            config_update.value
        )
        
        if success:
            logger.info(f"Configuration updated: {config_update.section}.{config_update.key}")
        else:
            logger.warning(f"Configuration update failed: {config_update.section}.{config_update.key}")
        
        if current_user:
            await web_service.web_db.log_audit(
                current_user.get("user_id"),
                "config_updated",
                f"Updated {config_update.section}.{config_update.key}",
                None
            )
        
        return {"success": success, "message": "Configuration updated"}
        
    except Exception as e:
        logger.error(f"Error updating config {config_update.section}.{config_update.key}: {str(e)}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.put("/api/config/full")
async def update_full_config(
    config_data: Dict[str, Any],
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Update entire configuration at once"""
    logger.debug(f"Full config update request by user {current_user.get('username') if current_user else 'anonymous'}")
    
    try:
        # Load current config
        config_path = Path("config/config.json")
        with open(config_path, 'r') as f:
            current_config = json.load(f)
        
        # Merge the sent configuration over the stored one. A secret sent back as the placeholder keeps
        # its stored value; when nothing real is stored it stays unset, so the file never holds the placeholder.
        def merge_configs(current: Dict, new: Dict) -> Dict:
            """Recursively merges new over current; keys only current holds are kept"""
            result = {}
            for key, new_value in new.items():
                stored = current.get(key)
                if isinstance(new_value, dict):
                    result[key] = merge_configs(stored if isinstance(stored, dict) else {}, new_value)
                elif is_placeholder(new_value):
                    if key in current:
                        result[key] = None if is_placeholder(stored) else stored
                else:
                    result[key] = new_value

            for key in current:
                if key not in result:
                    result[key] = current[key]

            return result
        
        sent_web_interface = config_data.get("web_interface")
        if isinstance(sent_web_interface, dict):
            for field in SECURITY_SETTING_FIELDS:
                sent_web_interface.pop(field, None)

        # Merge the configurations; the saved file keeps no retired setting, and a setting an environment variable
        # sets keeps the value config.json has for it
        merged_config = merge_configs(current_config, config_data)
        drop_retired_settings(merged_config)
        for setting in environment_overrides():
            keep_file_setting(merged_config, current_config, setting.split("."))

        # Validate the configuration as the application will run it
        validated_config = ConfigurationValidator().validate_config_data(merged_config)
        
        # Save the merged config (with actual values, not hidden placeholders)
        with open(config_path, 'w') as f:
            json.dump(merged_config, f, indent=2)
        
        # Update in-memory config
        web_service.config = validated_config
        
        logger.info("Full configuration updated successfully")
        
        if current_user:
            await web_service.web_db.log_audit(
                current_user.get("user_id"),
                "config_updated",
                "Updated full configuration",
                None
            )
        
        return {"success": True, "message": "Configuration saved successfully"}
        
    except ValidationError as e:
        # Paths and messages only: an error's input value can be a stored secret the client never saw
        errors = [{"loc": item["loc"], "msg": item["msg"], "type": item["type"]} for item in e.errors()]
        logger.error(f"Configuration validation failed: {validation_error_summary(e)}")
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=errors)
    except Exception as e:
        logger.error(f"Error updating full config: {str(e)}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/jellyfin/item/{item_id}")
async def get_jellyfin_item_metadata(
    item_id: str,
    current_user: Optional[Dict] = Depends(check_auth_required)
):
    """Fetch real-time metadata for a Jellyfin item"""
    try:
        # Use the existing Jellyfin client
        if web_service.jellyfin:
            logger.debug(f"Fetching metadata for item {item_id}")
            
            # Get full item details from Jellyfin
            try:
                item_data = await web_service.jellyfin.get_item(item_id)
                
                if not item_data:
                    raise HTTPException(status_code=404, detail="Item not found in Jellyfin")
                
                # Get additional metadata based on item type
                item_type = item_data.get('Type', '').lower()
                
                # Build response with relevant metadata
                metadata = {
                    "id": item_data.get("Id"),
                    "name": item_data.get("Name"),
                    "type": item_type,
                    "overview": item_data.get("Overview"),
                    "year": item_data.get("ProductionYear"),
                    "genres": item_data.get("Genres", []),
                    # Jellyfin sends each studio as {Name, Id}; the page shows the names
                    "studios": [studio["Name"] for studio in item_data.get("Studios") or [] if studio.get("Name")],
                    "taglines": item_data.get("Taglines", []),
                    "community_rating": item_data.get("CommunityRating"),
                    "official_rating": item_data.get("OfficialRating"),
                    "runtime_ticks": item_data.get("RunTimeTicks"),
                    "premiere_date": item_data.get("PremiereDate"),
                    "end_date": item_data.get("EndDate"),
                    "status": item_data.get("Status"),
                    "image_tags": item_data.get("ImageTags", {}),
                    "backdrop_image_tags": item_data.get("BackdropImageTags", []),
                    "provider_ids": item_data.get("ProviderIds", {}),
                    "people": item_data.get("People", [])[:10],  # Limit cast/crew to 10
                    "media_streams": item_data.get("MediaStreams", []),
                    "path": item_data.get("Path"),
                    "container": item_data.get("Container"),
                    "video_codec": None,
                    "audio_codec": None,
                    "resolution": None,
                    "aspect_ratio": item_data.get("AspectRatio"),
                }
                
                # Extract video/audio codec info from media streams
                for stream in metadata.get("media_streams", []):
                    if stream.get("Type") == "Video" and not metadata["video_codec"]:
                        metadata["video_codec"] = stream.get("Codec")
                        metadata["resolution"] = f"{stream.get('Width', 0)}x{stream.get('Height', 0)}"
                        if stream.get("IsHdr"):
                            metadata["hdr"] = True
                    elif stream.get("Type") == "Audio" and not metadata["audio_codec"]:
                        metadata["audio_codec"] = stream.get("Codec")
                        metadata["audio_channels"] = stream.get("Channels")
                        metadata["audio_language"] = stream.get("Language")
                
                # Type-specific metadata
                if item_type == "episode":
                    metadata.update({
                        "series_name": item_data.get("SeriesName"),
                        "season_number": item_data.get("ParentIndexNumber"),
                        "episode_number": item_data.get("IndexNumber"),
                        "series_id": item_data.get("SeriesId"),
                        "season_id": item_data.get("SeasonId"),
                        "absolute_episode_number": item_data.get("AbsoluteEpisodeNumber"),
                    })
                elif item_type == "season":
                    metadata.update({
                        "series_name": item_data.get("SeriesName"),
                        "season_number": item_data.get("IndexNumber"),
                        "series_id": item_data.get("SeriesId"),
                        "episode_count": item_data.get("ChildCount"),
                    })
                elif item_type == "series":
                    metadata.update({
                        "season_count": item_data.get("ChildCount"),
                        "episode_count": item_data.get("RecursiveItemCount"),
                        "status": item_data.get("Status"),
                        "air_days": item_data.get("AirDays", []),
                        "air_time": item_data.get("AirTime"),
                    })
                elif item_type == "movie":
                    metadata.update({
                        "tagline": next(iter(item_data.get("Taglines") or []), None),
                        "original_title": item_data.get("OriginalTitle"),
                        "sort_name": item_data.get("SortName"),
                    })
                elif item_type == "audio":
                    metadata.update({
                        "album": item_data.get("Album"),
                        "album_artist": item_data.get("AlbumArtist"),
                        "artists": item_data.get("Artists", []),
                        "track_number": item_data.get("IndexNumber"),
                        "disc_number": item_data.get("ParentIndexNumber"),
                    })
                elif item_type == "musicalbum":
                    metadata.update({
                        "album_artist": item_data.get("AlbumArtist"),
                        "artists": item_data.get("Artists", []),
                        "track_count": item_data.get("ChildCount"),
                    })
                
                # The pictures, on the address people open Jellyfin at, since the browser loads them
                base_url = web_service.config.jellyfin.public_base_url.rstrip('/')
                if metadata.get("image_tags", {}).get("Primary"):
                    metadata["thumbnail_url"] = f"{base_url}/Items/{item_id}/Images/Primary"
                if metadata.get("backdrop_image_tags"):
                    metadata["backdrop_url"] = f"{base_url}/Items/{item_id}/Images/Backdrop/0"
                
                return metadata
                
            except Exception as api_error:
                logger.error(f"Failed to fetch item from Jellyfin API: {api_error}")
                raise HTTPException(status_code=404, detail=f"Could not fetch item: {str(api_error)}")
        else:
            raise HTTPException(status_code=503, detail="Jellyfin client not available")
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching Jellyfin item metadata: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/jellyfin/libraries")
async def get_jellyfin_libraries(current_user: Optional[Dict] = Depends(check_auth_required)):
    """Jellyfin's libraries, each as {id, name, kind}, for choosing where each library's items are announced. The
    list is read from Jellyfin on every request, so a library added or renamed there is listed at once."""
    if not web_service.jellyfin:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Jellyfin is not connected")
    try:
        libraries = await web_service.jellyfin.get_libraries()
    except Exception as e:
        logger.warning(f"Could not read Jellyfin's libraries: {e}")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Jellyfin's libraries could not be read")
    return {"libraries": [{"id": library["id"], "name": library["name"], "kind": library["kind"]}
                          for library in libraries]}


@app.post("/api/test/jellyfin")
async def test_jellyfin_connection(
    config: Dict[str, Any],
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Tests a Jellyfin server connection. The masked API key stands for the stored key only when the server URL
    is the stored server's, so the stored key is never sent to another server."""
    api_key = config.get("api_key")
    if is_placeholder(api_key):
        stored = web_service.config.jellyfin if web_service.config else None
        if stored is None or (config.get("server_url") or "").rstrip("/") != stored.server_url.rstrip("/"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="Enter the API key to test a server other than the saved one")
        api_key = stored.api_key

    try:
        # Import Jellyfin API client and config model
        from jellynouncer.jellyfin_api import JellyfinAPI
        from jellynouncer.config_models import JellyfinConfig

        # Create temporary config object
        jellyfin_config = JellyfinConfig(
            server_url=config.get("server_url"),
            api_key=api_key,
            user_id=config.get("user_id")
        )

        # Create temporary client with config object
        jellyfin = JellyfinAPI(jellyfin_config)
        
        # Test connection by getting server info
        server_info = await jellyfin.get_system_info()
        
        return {
            "success": True,
            "message": "Connection successful",
            "server_name": server_info.get("ServerName", "Unknown"),
            "version": server_info.get("Version", "Unknown")
        }
    except Exception as e:
        logger.error(f"Jellyfin test failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Connection failed: {str(e)}"
        )


METADATA_SERVICE_NAMES = {"omdb": "OMDb", "tmdb": "TMDb", "tvdb": "TheTVDB", "mdblist": "MDBList"}


async def metadata_key_check(service: str, api_key: str, pin: Optional[str]) -> Optional[str]:
    """Checks an API key with one request to its service; returns None when the service accepts it, otherwise the
    reason the service gives."""
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        if service == "omdb":
            request = session.get("https://www.omdbapi.com/", params={"apikey": api_key, "i": "tt0133093"})
        elif service == "tmdb":
            request = session.get("https://api.themoviedb.org/3/configuration", params={"api_key": api_key})
        elif service == "mdblist":
            request = session.get("https://api.mdblist.com/user", params={"apikey": api_key})
        else:
            request = session.post("https://api4.thetvdb.com/v4/login",
                                   json={"apikey": api_key, **({"pin": pin} if pin else {})})
        async with request as response:
            body = await response.json(content_type=None)
    accepted = response.status == 200 and (service != "omdb" or body.get("Response") == "True")
    if accepted:
        return None
    return str(body.get("Error") or body.get("error") or body.get("status_message") or body.get("message")
               or f"HTTP {response.status}")


@app.post("/api/test/metadata/{service}")
async def test_metadata_service(
    service: str,
    config: Dict[str, Any],
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Checks an OMDb, TMDb, TheTVDB or MDBList key with one request to that service. The masked key, and for TheTVDB the
    masked subscriber PIN, stand for the stored ones; these services' addresses are fixed, so a stored key only
    ever goes to its own service."""
    name = METADATA_SERVICE_NAMES.get(service)
    if name is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No external service called {service}")
    stored = getattr(web_service.config.metadata_services, service) if web_service.config else None
    api_key = config.get("api_key")
    if is_placeholder(api_key):
        api_key = stored.api_key if stored else None
    pin = config.get("subscriber_pin") if service == "tvdb" else None
    if is_placeholder(pin):
        pin = stored.subscriber_pin if stored else None
    if not api_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Enter the {name} API key to test it")
    try:
        problem = await metadata_key_check(service, api_key, pin)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail=f"Could not reach {name}: {type(e).__name__}")
    if problem:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{name} refused the key: {problem}")
    return {"success": True, "message": f"{name} accepted the key"}


@app.post("/api/test/discord/{webhook_name}")
async def test_discord_webhook(
    webhook_name: str,
    config: Dict[str, Any],
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Sends a test message to a Discord webhook. The masked URL stands for the stored URL of that webhook; any
    other address is refused, so the server posts only to Discord webhooks."""
    webhook_url = config.get("url")
    if is_placeholder(webhook_url):
        stored = web_service.config.discord.webhooks.get(webhook_name) if web_service.config else None
        webhook_url = stored.url if stored else None
    if not is_discord_webhook_url(webhook_url):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A Discord webhook URL is required: https://discord.com/api/webhooks/<id>/<token>"
        )

    name = config.get("name") or webhook_name
    test_message = {
        "content": "🧪 Test message from Jellynouncer",
        "embeds": [{
            "title": "Webhook test",
            "description": f"This is a test message for the **{name}** webhook.",
            "color": 0x9b59b6,
            "fields": [
                {"name": "Status", "value": "✅ Discord accepted this message", "inline": True},
                {"name": "Webhook", "value": name, "inline": True},
            ],
            "footer": {"text": "Jellynouncer web interface"},
        }],
    }
    tag_ids = [tag for tag in config.get("forum_tag_ids") or [] if tag]
    try:
        async with aiohttp.ClientSession() as session:
            status_code, text = await post_to_discord(session, webhook_url, test_message)
            # A forum or media channel's webhook takes only posts, the way announcements are sent to it
            as_post = status_code == 400 and discord_error_code(text) == FORUM_THREAD_REQUIRED
            if as_post:
                status_code, text = await post_to_discord(session, webhook_url, forum_post(test_message, tag_ids))
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        logger.error(f"Discord webhook test failed: {type(e).__name__}")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Webhook test failed: Discord could not be reached ({type(e).__name__})")
    if status_code not in (200, 204):
        logger.error(f"Discord webhook test failed: Discord returned {status_code}")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Webhook test failed: Discord returned {status_code}: {text}")
    return {"success": True, "message": ("Discord accepted the test message as a forum post." if as_post
                                         else "Discord accepted the test message.")}


async def post_to_discord(session: aiohttp.ClientSession, webhook_url: str, message: Dict[str, Any]) -> Tuple[int, str]:
    """Posts a message to a Discord webhook; returns the status and, for a refusal, the body Discord sent."""
    async with session.post(webhook_url, json=message) as response:
        return response.status, "" if response.status in (200, 204) else await response.text()


@app.get("/api/templates")
async def get_templates(current_user: Optional[Dict] = Depends(check_auth_required)):
    """Get list of available templates"""
    return await web_service.get_templates()


@app.get("/api/templates/{name}")
async def get_template(name: str, current_user: Optional[Dict] = Depends(check_auth_required)):
    """Get template content"""
    try:
        content = await web_service.get_template_content(name)
        return {"name": name, "content": content}
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@app.put("/api/templates/{name}")
async def update_template(
    name: str,
    template_update: TemplateUpdate,
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Update or create template"""
    try:
        success = await web_service.save_template(name, template_update.content)
        
        if current_user:
            await web_service.web_db.log_audit(
                current_user.get("user_id"),
                "template_updated",
                f"Updated template: {name}",
                None
            )
        
        return {"success": success, "message": "Template saved"}
        
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.post("/api/templates/{name}/restore")
async def restore_template(name: str, current_user: Optional[Dict] = Depends(check_admin_required)):
    """Restore template to default"""
    try:
        success = await web_service.restore_default_template(name)
        
        if current_user:
            await web_service.web_db.log_audit(
                current_user.get("user_id"),
                "template_restored",
                f"Restored template: {name}",
                None
            )
        
        return {"success": success, "message": "Template restored"}

    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/logs/files")
async def get_log_files(current_user: Optional[Dict] = Depends(check_auth_required)):
    """The log files in the log directory, the current ones before the rotated ones"""
    try:
        log_path = log_directory()
        if not log_path.is_dir():
            return {"files": []}

        # Get all .log files in the directory, including rotated files
        log_files = []
        # Match .log files and rotated files like .log.1, .log.2, etc.
        for file in log_path.iterdir():
            if file.is_file() and (file.suffix == '.log' or (file.name.endswith('.log') or '.log.' in file.name)):
                # Get file size and last modified time
                stat = file.stat()
                log_files.append({
                    "name": file.name,
                    "size": stat.st_size,
                    "modified": stat.st_mtime,
                    "size_readable": f"{stat.st_size / 1024 / 1024:.2f} MB" if stat.st_size > 1024 * 1024 else f"{stat.st_size / 1024:.2f} KB"
                })
        
        # Sort log files: main logs first, then rotated by number
        def sort_key(file_info):
            name = file_info["name"]
            # Check if it's a rotated file
            if '.log.' in name:
                # Extract the rotation number
                try:
                    base, num = name.rsplit('.', 1)
                    return (base, int(num))
                except:
                    return (name, 0)
            else:
                # Main log file comes first
                return (name, -1)
        
        log_files.sort(key=sort_key)
        
        return {"files": log_files}
        
    except Exception as e:
        logger.error(f"Failed to list log files: {e}")
        return {"files": []}


@app.get("/api/logs/recent")
async def get_recent_logs(
    limit: int = Query(100, ge=1, le=1000, description="Number of recent log entries to retrieve"),
    level: Optional[str] = Query(None, description="Filter by log level (ERROR, WARNING, INFO, DEBUG)"),
    current_user: Optional[Dict] = Depends(check_auth_required)
):
    """The web interface log's most recent entries, without a POST body"""
    try:
        logs = await web_service.get_logs(LogQuery(file="jellynouncer-web.log", lines=limit, level=level))
        return {"logs": logs, "count": len(logs)}
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@app.post("/api/logs")
async def get_logs(log_query: LogQuery, current_user: Optional[Dict] = Depends(check_auth_required)):
    """Get log entries"""
    try:
        logs = await web_service.get_logs(log_query)
        return {"logs": logs, "count": len(logs)}
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.post("/api/logs/raw")
async def get_raw_logs(log_query: LogQuery, current_user: Optional[Dict] = Depends(check_auth_required)):
    """The last `lines` lines of a log file as text; with a filter, the entries among them that it matches, each
    whole, with the lines that continue it, such as a traceback"""
    try:
        log_path = resolve_log_file(log_query.file)

        # Read the raw log content
        with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
            # Read all lines
            lines = f.readlines()

            # Get the last N lines as requested
            if log_query.lines and log_query.lines > 0:
                lines = lines[-log_query.lines:]
            # A line's console color codes are dropped, as a page shows them as text
            lines = [ANSI_ESCAPE.sub('', line) for line in lines]

            if log_query.search or log_query.level or log_query.component:
                lines = [line for entry in raw_log_entries(lines) if raw_entry_matches(log_query, entry)
                         for line in entry]
            raw_content = ''.join(lines)

        return {"content": raw_content, "type": "raw"}
        
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to get raw logs: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.post("/api/logs/client")
async def receive_client_logs(log_batch: ClientLogBatch):
    """
    Writes the log lines a page sends to the page log, jellynouncer-client.log, each with a [CLIENT] prefix and the
    start of its session id. It takes them signed out too, so an error on the sign-in page still reaches the log;
    since anyone who can reach the web interface may send them, they go to a file of their own, which cannot rotate
    the server's lines out of the web log, and ClientLogBatch limits how much one report holds.
    """
    try:
        client_logger = get_client_logger()
        
        # Process each log entry
        for log_entry in log_batch.logs:
            # Format the client log message with session context
            # Line breaks from the client are escaped so one entry cannot forge further log lines.
            formatted_message = (f"[CLIENT] [{log_entry.sessionId[:8]}] {log_entry.url} - {log_entry.message}"
                                 .replace("\r", "\\r").replace("\n", "\\n"))
            
            # Add metadata if present
            if log_entry.metadata:
                formatted_message += f" | Metadata: {json.dumps(log_entry.metadata)}"
            
            # Log at appropriate level
            level = log_entry.level.upper()
            if level == "DEBUG":
                client_logger.debug(formatted_message)
            elif level == "INFO":
                client_logger.info(formatted_message)
            elif level == "WARN" or level == "WARNING":
                client_logger.warning(formatted_message)
            elif level == "ERROR":
                client_logger.error(formatted_message)
            else:
                # Default to info for unknown levels
                client_logger.info(formatted_message)
        
        # Log batch summary at debug level
        client_logger.debug(f"Processed {len(log_batch.logs)} client logs from session {log_batch.sessionId[:8]}")
        
        return {
            "success": True,
            "processed": len(log_batch.logs),
            "sessionId": log_batch.sessionId
        }
        
    except Exception as e:
        logger.error(f"Failed to process client logs: {e}", exc_info=True)
        # Still return success to prevent client from retrying
        # We don't want logging failures to impact the client
        return {
            "success": False,
            "error": "Failed to process logs",
            "processed": 0
        }


async def webhook_service_status() -> str:
    """The webhook service on this host as its health check reports it: "online" when it returns 200, "unhealthy"
    when it returns a health report of a failing part such as an unreachable Jellyfin, "starting" while it
    initializes, "offline" when it cannot be reached or does not respond in JSON, and "unknown" until the
    configuration naming its port has loaded."""
    config = getattr(web_service, "config", None)
    if config is None:
        return "unknown"
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2)) as session:
            async with session.get(f"http://127.0.0.1:{config.server.port}/health") as response:
                if response.status == 200:
                    return "online"
                report = await response.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return "offline"
    if response.status == 503 and not (isinstance(report, dict) and "status" in report):
        return "starting"
    return "unhealthy"


@app.get("/api/health")
async def health_check():
    """Health of the web interface and of the webhook service beside it (no auth required)"""
    return {
        "status": "healthy",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": "Jellynouncer Web Interface",
        "webhook_service": await webhook_service_status(),
    }


# ==================== SSL Certificate Management ====================

@app.post("/api/ssl/upload")
async def upload_ssl_file(
    file: UploadFile = File(...),
    type: str = Form(...),
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """
    Saves an uploaded PEM certificate ("cert") or unencrypted PEM private key ("key") in the data directory's ssl
    folder and points web_interface.ssl_cert_path or ssl_key_path at it. A certificate also moves ssl_key_path to
    the stored key it was issued for (the configured key, a signing request's key or the self-signed key); the
    response's key_path names that key, or is null when none matches.
    """
    if type not in ("cert", "key"):
        raise HTTPException(status_code=400, detail="type must be cert or key")
    content = await file.read()
    try:
        if type == "cert":
            x509.load_pem_x509_certificate(content)
        else:
            serialization.load_pem_private_key(content, password=None)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="The certificate must be a PEM certificate" if type == "cert"
                            else "The key must be an unencrypted PEM private key")

    ssl_dir = Path(web_service.config.server.data_dir) / "ssl"
    ssl_dir.mkdir(parents=True, exist_ok=True)
    if type == "key":
        file_path = ssl_dir / "key.key"
        write_private(file_path, content)
        await web_service.update_config("web_interface", "ssl_key_path", str(file_path))
        logger.info(f"SSL key uploaded to {file_path}")
        return {"status": "success", "path": str(file_path)}

    file_path = ssl_dir / "cert.crt"
    file_path.write_bytes(content)
    await web_service.update_config("web_interface", "ssl_cert_path", str(file_path))
    candidates = [web_service.config.web_interface.ssl_key_path, *await web_service.ssl_manager.csr_key_paths(),
                  str(ssl_dir / "self_signed.key")]
    key_path = key_for_certificate(content, [candidate for candidate in candidates if candidate])
    if key_path:
        await web_service.update_config("web_interface", "ssl_key_path", key_path)
    logger.info(f"SSL certificate uploaded to {file_path}; its key: {key_path or 'not among the stored keys'}")
    return {"status": "success", "path": str(file_path), "key_path": key_path}


@app.post("/api/ssl/generate-csr")
async def generate_csr_endpoint(
    csr_data: Dict[str, Any],
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Generate a Certificate Signing Request"""
    try:
        # Extract CSR parameters
        common_name = csr_data.get("commonName", "localhost")
        country = csr_data.get("country", "US")
        state = csr_data.get("state", "State")
        locality = csr_data.get("locality", "City")
        organization = csr_data.get("organization", "Organization")
        organizational_unit = csr_data.get("organizationalUnit", "IT")
        email = csr_data.get("email")
        san_list = csr_data.get("sanList", [])
        
        # Generate CSR using SSL manager
        result = await web_service.ssl_manager.create_csr_request(
            common_name=common_name,
            country=country,
            state=state,
            locality=locality,
            organization=organization,
            organizational_unit=organizational_unit,
            email=email,
            san_list=san_list if san_list else None
        )
        
        logger.info(f"Generated CSR for {common_name}")
        
        return {
            "status": "success",
            "csr": result["csr_content"],
            "private_key_path": result["key_path"]
        }
        
    except Exception as e:
        logger.error(f"Failed to generate CSR: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/ssl/generate-self-signed")
async def generate_self_signed_cert(
    cert_data: Dict[str, Any],
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Generate a self-signed certificate"""
    try:
        from pathlib import Path
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from datetime import datetime, timedelta
        
        # Extract certificate parameters
        common_name = cert_data.get("commonName", "localhost")
        days = cert_data.get("days", 365)
        
        # Generate private key
        private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )
        
        # Generate certificate
        subject = issuer = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ])
        
        cert = x509.CertificateBuilder().subject_name(
            subject
        ).issuer_name(
            issuer
        ).public_key(
            private_key.public_key()
        ).serial_number(
            x509.random_serial_number()
        ).not_valid_before(
            datetime.now(timezone.utc)
        ).not_valid_after(
            datetime.now(timezone.utc) + timedelta(days=days)
        ).add_extension(
            x509.SubjectAlternativeName([
                x509.DNSName(common_name),
                x509.DNSName("localhost"),
            ]),
            critical=False,
        ).sign(private_key, hashes.SHA256())
        
        # Save certificate and key
        ssl_dir = Path(web_service.config.server.data_dir) / "ssl"
        ssl_dir.mkdir(parents=True, exist_ok=True)
        
        cert_path = ssl_dir / "self_signed.crt"
        key_path = ssl_dir / "self_signed.key"
        
        # Write certificate
        with open(cert_path, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
        
        # Write private key, readable only by its owner
        write_private(key_path, private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption()
        ))
        
        # Update configuration
        await web_service.update_config("web_interface", "ssl_cert_path", str(cert_path))
        await web_service.update_config("web_interface", "ssl_key_path", str(key_path))
        await web_service.update_config("web_interface", "ssl_enabled", True)
        
        logger.info(f"Generated self-signed certificate for {common_name}")
        
        return {
            "status": "success",
            "cert_path": str(cert_path),
            "key_path": str(key_path),
            "valid_days": days
        }
        
    except Exception as e:
        logger.error(f"Failed to generate self-signed certificate: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ==================== BACKUP ENDPOINTS ====================

def backup_manager_or_503() -> BackupManager:
    """The backup manager, or a 503 until it has started."""
    if not web_service.backup_manager:
        raise HTTPException(status_code=503, detail="Backup system not initialized")
    return web_service.backup_manager


@app.get("/api/backup/status")
async def get_backup_status(current_user: Optional[Dict] = Depends(check_auth_required)):
    """Backup settings, statistics, and the size the enabled components occupy now"""
    if not web_service.backup_manager:
        return {"enabled": False, "message": "Backup system not initialized"}
    manager = web_service.backup_manager
    statistics = await manager.get_statistics()
    estimated_size = await asyncio.to_thread(manager.estimated_size)
    return {
        "enabled": manager.settings.enabled,
        "config": manager.settings.model_dump(),
        "statistics": statistics,
        "estimated_size": estimated_size,
        "estimated_size_mb": round(estimated_size / (1024 * 1024), 2),
        "next_backup": statistics["next_scheduled"],
    }


@app.get("/api/backup/list")
async def list_backups(current_user: Optional[Dict] = Depends(check_auth_required)):
    """Every backup, newest first"""
    return {"backups": await backup_manager_or_503().list_backups()}


@app.post("/api/backup/create")
async def create_backup(
    description: str = Form(default="Manual backup"),
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Creates a backup of the enabled components"""
    backup = await backup_manager_or_503().create_backup(kind="manual", description=description)
    return {"success": True, "backup": backup, "message": f"Backup created successfully: {backup['filename']}"}


@app.post("/api/backup/restore/{backup_name}")
async def restore_backup(
    backup_name: str,
    components: List[str] = Query(default=["config", "database", "templates"]),
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Restores components from a backup, after a pre-restore backup of the current state"""
    manager = backup_manager_or_503()
    try:
        manager.backup_path(backup_name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Backup {backup_name} not found")

    pre_restore = await manager.create_backup(kind="pre-restore", description=f"Before restoring {backup_name}")
    try:
        result = await manager.restore_backup(backup_name, components)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not result["success"]:
        raise HTTPException(
            status_code=500,
            detail=f"Restored {', '.join(result['restored']) or 'nothing'}; failed: {'; '.join(result['errors'])}. "
                   f"The state before the restore is in {pre_restore['filename']}."
        )
    return {
        "success": True,
        "pre_restore_backup": pre_restore["filename"],
        "restored_components": result["restored"],
        "message": f"Restored {', '.join(result['restored']) or 'nothing'} from {backup_name}"
    }


@app.delete("/api/backup/{backup_name}")
async def delete_backup(
    backup_name: str,
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Deletes a backup"""
    manager = backup_manager_or_503()
    try:
        deleted = await manager.delete_backup(backup_name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Backup {backup_name} not found")
    return {"success": True, "message": f"Backup {backup_name} deleted successfully"}


@app.put("/api/backup/config")
async def update_backup_config(
    config: Dict[str, Any],
    current_user: Optional[Dict] = Depends(check_admin_required)
):
    """Saves backup settings to the configuration file, validated as the application runs them, and applies them
    to the schedule"""
    config_path = Path("config/config.json")
    with open(config_path, "r") as f:
        full_config = json.load(f)
    full_config["backup"] = {**(full_config.get("backup") or {}), **config}
    try:
        validated = ConfigurationValidator().validate_config_data(full_config)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=f"Backup settings rejected: {validation_error_summary(e)}")

    with open(config_path, "w") as f:
        json.dump(full_config, f, indent=2)
    web_service.config = validated
    if web_service.backup_manager:
        web_service.backup_manager.apply_settings(validated.backup)
        await web_service.backup_manager.start_scheduler()
    return {
        "success": True,
        "message": "Backup configuration updated successfully",
        "config": validated.backup.model_dump()
    }


@app.post("/api/backup/test")
async def test_backup(current_user: Optional[Dict] = Depends(check_admin_required)):
    """Writes a configuration-only backup and deletes it again"""
    manager = backup_manager_or_503()
    backup = await manager.create_backup(kind="test", description="Backup system test", components=["config"])
    await manager.delete_backup(backup["filename"])
    return {"success": True, "message": "Backup system test completed successfully"}




# ==================== Static File Serving ====================
# IMPORTANT: This MUST come after all API route definitions
# to ensure API routes take precedence over the catch-all static route

def is_interface_page(path: str) -> bool:
    """True for a path the web interface's router shows as a page: outside api/ and assets/, with no file
    extension in its last part. Either path separator is accepted, as StaticFiles hands over the path with the
    operating system's."""
    parts = path.replace("\\", "/").split("/")
    return parts[0] not in ("api", "assets") and "." not in parts[-1]


class InterfaceFiles(StaticFiles):
    """The built web interface. A missing path that is a page of the interface (is_interface_page) gets
    index.html, so reloading or bookmarking any page works; any other missing path stays a 404."""

    async def get_response(self, path: str, scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as error:
            if error.status_code != 404 or not is_interface_page(path):
                raise
        return await super().get_response("index.html", scope)


logger.debug("=" * 60)
logger.debug("STATIC FILE SETUP - DEBUG MODE")
logger.debug("=" * 60)

# Determine the correct path for web dist
if os.path.exists('/.dockerenv'):
    # Running in Docker
    web_dist_path = "/app/web/dist"
    logger.debug("🐳 DOCKER ENVIRONMENT DETECTED")
    logger.debug(f"Looking for static files at: {web_dist_path}")
else:
    # Running locally
    web_dist_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "web", "dist")
    logger.debug("💻 LOCAL ENVIRONMENT DETECTED")
    logger.debug(f"Looking for static files at: {web_dist_path}")

# Check various possible paths (for debugging)
possible_paths = [
    web_dist_path,
    "/app/web/dist",
    os.path.join(os.path.dirname(__file__), "..", "web", "dist"),
    os.path.join(os.getcwd(), "web", "dist"),
    "web/dist"
]

logger.debug("Checking possible static file paths:")
for path in possible_paths:
    exists = os.path.exists(path) if path else False
    abs_path = os.path.abspath(path) if path else "N/A"
    logger.debug(f"  {path}: {'✓ EXISTS' if exists else '✗ NOT FOUND'} (abs: {abs_path})")

# Check if the build exists
if os.path.exists(web_dist_path):
    logger.info(f"✓ Web interface build found at {web_dist_path}")
    logger.debug(f"  Absolute path: {os.path.abspath(web_dist_path)}")
    
    # Debug: List ALL contents with details
    try:
        dist_contents = os.listdir(web_dist_path)
        logger.debug(f"📁 Dist directory contains {len(dist_contents)} items:")
        for item in dist_contents:
            item_path = os.path.join(web_dist_path, item)
            is_dir = os.path.isdir(item_path)
            if is_dir:
                try:
                    sub_items = os.listdir(item_path)
                    logger.debug(f"  📁 {item}/ ({len(sub_items)} items)")
                    # If it's the assets directory, list its contents
                    if item == "assets":
                        for asset in sub_items[:10]:  # First 10 assets
                            asset_size = os.path.getsize(os.path.join(item_path, asset))
                            logger.debug(f"    📄 {asset} ({asset_size:,} bytes)")
                except Exception as e:
                    logger.error(f"    Error listing {item}: {e}")
            else:
                size = os.path.getsize(item_path)
                logger.debug(f"  📄 {item} ({size:,} bytes)")
        
        # Specifically check for the assets that are failing
        assets_path = os.path.join(web_dist_path, "assets")
        if os.path.exists(assets_path):
            logger.debug("✓ Assets directory exists")

        else:
            logger.error(f"✗ Assets directory NOT FOUND at {assets_path}")
            
    except Exception as e:
        logger.error(f"Error listing directory contents: {e}", exc_info=True)
    
    # Mount the static files
    logger.debug("Attempting to mount static files...")
    
    try:
        # The built interface at the root, after every API route; a page path gets index.html
        app.mount("/", InterfaceFiles(directory=web_dist_path, html=True), name="static")
        
        logger.info("✓ Static files mounted successfully with SPA support")
        
        # Log all registered routes for debugging
        logger.debug("Registered routes after static mount:")
        for route in app.routes:
            if hasattr(route, 'path'):
                logger.debug(f"  {route.path} -> {route.__class__.__name__}")
            else:
                logger.debug(f"  {route} -> {route.__class__.__name__}")
                
    except Exception as e:
        logger.error(f"✗ Failed to mount static files: {e}", exc_info=True)
        
else:
    logger.error(f"✗ Web interface build NOT FOUND at {web_dist_path}")
    logger.debug(f"  Absolute path checked: {os.path.abspath(web_dist_path)}")
    logger.warning("The React frontend needs to be built first.")
    logger.warning("Run 'npm install && npm run build' in the web directory")
    
    # List what IS in the parent directory
    parent_dir = os.path.dirname(web_dist_path)
    if os.path.exists(parent_dir):
        logger.debug(f"Contents of parent directory {parent_dir}:")
        try:
            for item in os.listdir(parent_dir):
                logger.debug(f"  - {item}")
        except Exception as e:
            logger.error(f"Could not list parent directory: {e}")
    
    # Add a fallback route for when the build doesn't exist
    @app.get("/")
    async def web_ui_not_built_root():
        return JSONResponse(
            status_code=503,
            content={
                "error": "Web interface not built",
                "message": "The web interface needs to be built before it can be served.",
                "instructions": [
                    "1. Navigate to the 'web' directory",
                    "2. Run 'npm install' to install dependencies",
                    "3. Run 'npm run build' to build the production files",
                    "4. Restart the Jellynouncer service"
                ],
                "api_status": "The API endpoints are still available at /api/*"
            }
        )
    
    # Note: When the build doesn't exist, the StaticFiles mount won't work,
    # so we don't need explicit catch-all routes - the root handler above will catch everything


# ==================== Main Entry Point ====================

def listener_settings() -> Dict[str, Any]:
    """The uvicorn.run arguments for the web interface's port and HTTPS, from config.json. When the configuration
    cannot be loaded the web interface listens over HTTP on its default port, so it stays reachable to correct it."""
    try:
        config = ConfigurationValidator().load_and_validate_config()
    except SystemExit:
        logger.error("The configuration could not be loaded; the web interface listens over HTTP on port 1985")
        return {"port": 1985}
    return web_listener(config)


if __name__ == "__main__":
    listener = listener_settings()
    uvicorn.run(
        "jellynouncer.web_api:app",
        host="0.0.0.0",
        reload=os.environ.get("JELLYNOUNCER_DEV_MODE") == "true" and "ssl_certfile" not in listener,
        **listener,
        **uvicorn_settings()
    )