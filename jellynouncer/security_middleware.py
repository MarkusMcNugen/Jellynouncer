#!/usr/bin/env python3
"""
Security Middleware for Jellynouncer

This module provides security enhancements including:
- Security headers (CSP, HSTS, X-Frame-Options, etc.)
- Rate limiting with exemptions for webhook endpoints
- Fail2ban-like functionality for authentication attempts
- IP-based blocking for suspicious activity

Author: Mark Newton
Project: Jellynouncer
License: MIT
"""

import ipaddress
import os
import sqlite3
import time
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Dict, List, Optional, Tuple, Union
from collections import defaultdict, deque
from pathlib import Path
import aiosqlite
from fastapi import Request, status
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send
import logging

logger = logging.getLogger("jellynouncer.security")

# Proxies whose X-Forwarded-For and X-Forwarded-Proto uvicorn honours unless FORWARDED_ALLOW_IPS names others:
# loopback and the range Docker gives its bridge networks, where a reverse proxy beside the container sits. A device
# on the LAN is not trusted, so it cannot claim another address past the sign-in lockout and the rate limits; a proxy
# at a LAN address is named in FORWARDED_ALLOW_IPS
DEFAULT_TRUSTED_PROXIES = "127.0.0.0/8,::1,172.16.0.0/12"


def trusted_proxies() -> str:
    """The proxies uvicorn takes the client address and scheme from: FORWARDED_ALLOW_IPS, else the defaults."""
    return os.environ.get("FORWARDED_ALLOW_IPS", DEFAULT_TRUSTED_PROXIES)


def uvicorn_settings() -> Dict[str, object]:
    """The uvicorn.run arguments every listener shares: forwarding headers taken from trusted proxies only, and no
    Server header naming the software that answers."""
    return {"proxy_headers": True, "forwarded_allow_ips": trusted_proxies(), "server_header": False}


def client_address(request: Request) -> str:
    """The client's address. uvicorn has already put the forwarded client in place of a trusted proxy, and
    forwarding headers from any other peer are not read."""
    return request.client.host if request.client else "unknown"


def is_public(host: str) -> bool:
    """Whether a client address is public on the internet: not loopback, a private or Docker network, a shared range
    such as a VPN's 100.64.0.0/10, or link-local. A client given by name rather than address, as a test client or a
    Unix socket gives one, is not."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_global


# What a public client is told while sign-in is off, as a page and as an API answer
LOCAL_ONLY_REASON = ("Sign-in is off, so this Jellynouncer answers only on its own network. Open it from a device on "
                     "that network and turn on Require sign-in for this web interface under Configuration, Web "
                     "interface; it then answers here too.")
LOCAL_ONLY_PAGE = ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>Jellynouncer</title></head>"
                   "<body style=\"font-family: sans-serif; max-width: 40em; margin: 4em auto\"><h1>Sign-in is off</h1>"
                   f"<p>{LOCAL_ONLY_REASON}</p></body></html>")


class LocalUntilSignInMiddleware:
    """While sign-in is off, answers only clients whose address is not public on the internet and refuses the rest
    with 403. A new install starts with sign-in off and lets anyone make the first account, so an install published
    to the internet before its owner turns sign-in on cannot be taken over from outside. ALWAYS_ANSWERED paths are
    answered to anyone. When the sign-in setting cannot be read, sign-in counts as off."""

    ALWAYS_ANSWERED = ("/api/health",)

    def __init__(self, app: ASGIApp, sign_in_on: Callable[[], Awaitable[bool]]):
        self.app = app
        self.sign_in_on = sign_in_on

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        client = scope.get("client") if scope["type"] == "http" else None
        if not client or not is_public(client[0]) or scope["path"] in self.ALWAYS_ANSWERED:
            await self.app(scope, receive, send)
            return
        try:
            on = await self.sign_in_on()
        except (sqlite3.Error, OSError) as error:
            logger.error(f"Could not read whether sign-in is on, so {client[0]} is refused: {error}")
            on = False
        if on:
            await self.app(scope, receive, send)
            return
        logger.warning(f"Refused {client[0]}, a public address, while sign-in is off")
        if scope["path"].startswith("/api/"):
            response = JSONResponse({"detail": LOCAL_ONLY_REASON}, status_code=status.HTTP_403_FORBIDDEN)
        else:
            response = HTMLResponse(LOCAL_ONLY_PAGE, status_code=status.HTTP_403_FORBIDDEN)
        await response(scope, receive, send)


# The largest request body either service reads: far above a Jellyfin webhook, a configuration save, a template or a
# certificate, and small enough that no request can fill memory
MAX_BODY_BYTES = 1024 * 1024


class BodyLimitMiddleware:
    """Refuses with 413 a request whose body is larger than limit bytes before the application reads any of it: one
    declaring a larger Content-Length at once, and one streamed without a declared length as soon as it passes the
    limit. A streamed body within the limit is read here and handed to the application whole. It is the outermost
    middleware, so nothing reads a body before it."""

    def __init__(self, app: ASGIApp, limit: int = MAX_BODY_BYTES):
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = next((value for name, value in scope["headers"] if name == b"content-length"), None)
        if declared is not None:
            if not declared.isdigit() or int(declared) > self.limit:
                await self._refuse(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return
        chunks: List[bytes] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                # The client left before its body ended
                return
            chunks.append(message.get("body", b""))
            size += len(chunks[-1])
            if size > self.limit:
                await self._refuse(scope, receive, send)
                return
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        handed = False

        async def whole_body() -> Message:
            nonlocal handed
            if handed:
                return await receive()
            handed = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, whole_body, send)

    async def _refuse(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Answers 413 and closes the connection, whose unread body could not be told from a next request."""
        logger.warning(f"Refused a request to {scope.get('path')} with a body over {self.limit} bytes")
        response = JSONResponse({"detail": f"The request body is larger than {self.limit} bytes"},
                                status_code=status.HTTP_413_CONTENT_TOO_LARGE, headers={"Connection": "close"})
        await response(scope, receive, send)


# The webhook service's policy: its answers are data, so a browser may load, run or frame nothing from them
WEBHOOK_CSP_POLICY = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to all responses. An HTTPS response carries the Strict-Transport-Security value
    hsts_header returns when it is called for that response, and none when it returns None."""

    def __init__(self, app: ASGIApp,
                 hsts_header: Optional[Callable[[], Optional[str]]] = None,
                 enable_csp: bool = True,
                 csp_policy: Optional[str] = None):
        super().__init__(app)
        self.hsts_header = hsts_header
        self.enable_csp = enable_csp
        self.csp_policy = csp_policy or SecurityHeadersMiddleware._default_csp_policy()
    
    @staticmethod
    def _default_csp_policy() -> str:
        """Scripts, styles, fonts and requests stay on the page's own origin, the fonts and icons being bundled with
        the page; inline styles are allowed, as the template editor and the notices add them as they run. Images
        come from any origin, so Jellyfin thumbnails load over http or https."""
        return (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "font-src 'self' data:; "
            "img-src 'self' data: blob: http: https:; "
            "connect-src 'self'; "
            "object-src 'none'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'"
        )
    
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        
        # Add security headers
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        # The browser XSS filter this header once enabled could itself be abused; "0" turns it off, and the
        # Content-Security-Policy below is the protection
        response.headers["X-XSS-Protection"] = "0"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = (
            "geolocation=(), microphone=(), camera=(), "
            "payment=(), usb=(), magnetometer=(), "
            "accelerometer=(), gyroscope=()"
        )
        # Another site's window cannot reach this one, nor load what it answers; Cross-Origin-Embedder-Policy is
        # left off, since it would stop Jellyfin's thumbnails, which come from another origin, from showing
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["X-Permitted-Cross-Domain-Policies"] = "none"
        
        # HSTS (only for HTTPS)
        hsts = self.hsts_header() if self.hsts_header and request.url.scheme == "https" else None
        if hsts:
            response.headers["Strict-Transport-Security"] = hsts
        
        # Content Security Policy
        if self.enable_csp:
            response.headers["Content-Security-Policy"] = self.csp_policy

        # An API answer can carry settings and account details, so no cache keeps one; a page is checked again on
        # every visit, so after an upgrade it names the new release's files. A route that chose its own keeps it.
        if "cache-control" not in response.headers:
            if request.url.path.startswith("/api/"):
                response.headers["Cache-Control"] = "no-store"
            elif response.headers.get("content-type", "").startswith("text/html"):
                response.headers["Cache-Control"] = "no-cache"

        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Rate limiting middleware with configurable limits per endpoint.
    Exempts webhook endpoints from rate limiting.
    """
    
    def __init__(self, app: ASGIApp,
                 default_limit: int = 60,
                 window_seconds: int = 60,
                 exempt_paths: Optional[List[str]] = None):
        super().__init__(app)
        self.default_limit = default_limit
        self.window_seconds = window_seconds
        self.exempt_paths = exempt_paths or ["/webhook", "/health", "/api/health"]
        # The times of each client's requests within the window, counted apart for each route with a limit of its
        # own and together for every other route
        self.requests: Dict[Tuple[str, str], deque] = defaultdict(deque)

        # Routes with a limit of their own, per window. Each counts only its own requests, so browsing the
        # interface does not use up a client's sign-ins
        self.endpoint_limits = {
            "/api/auth/login": 10,
            "/api/auth/register": 5,
            "/api/auth/refresh": 30,
        }

        # The loop keeps only weak references to tasks, so the middleware holds its cleanup task
        self._cleanup_task = asyncio.create_task(self._cleanup_old_requests())

    async def _cleanup_old_requests(self):
        """Every minute, drops the request times that have left the window and the counts left empty"""
        while True:
            await asyncio.sleep(60)
            window_start = time.time() - self.window_seconds
            for key in list(self.requests.keys()):
                times = self.requests[key]
                while times and times[0] <= window_start:
                    times.popleft()
                if not times:
                    del self.requests[key]

    def _is_exempt(self, path: str) -> bool:
        """Check if path is exempt from rate limiting"""
        return any(path.startswith(exempt) for exempt in self.exempt_paths)

    def _limit_for_path(self, path: str) -> Tuple[str, int]:
        """The route a request is counted under and that route's limit: a route with a limit of its own, or "" and
        the default limit for every other route"""
        for endpoint, limit in self.endpoint_limits.items():
            if path.startswith(endpoint):
                return endpoint, limit
        return "", self.default_limit

    async def dispatch(self, request: Request, call_next):
        # Skip rate limiting for exempt paths
        if self._is_exempt(request.url.path):
            return await call_next(request)

        client_ip = client_address(request)
        current_time = time.time()
        route, limit = self._limit_for_path(request.url.path)

        # This request and the client's earlier ones on the same route within the window
        times = self.requests[(client_ip, route)]
        window_start = current_time - self.window_seconds
        while times and times[0] <= window_start:
            times.popleft()
        times.append(current_time)
        request_count = len(times)
        
        # Check if limit exceeded
        if request_count > limit:
            logger.warning(f"Rate limit exceeded for {client_ip} on {request.url.path}")
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "detail": f"Too many requests. Try again in {self.window_seconds} seconds.",
                    "retry_after": self.window_seconds
                },
                headers={
                    "Retry-After": str(self.window_seconds),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(int(current_time + self.window_seconds))
                }
            )
        
        # Process request
        response = await call_next(request)
        
        # Add rate limit headers
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(limit - request_count)
        response.headers["X-RateLimit-Reset"] = str(int(current_time + self.window_seconds))
        
        return response


# How long the ban database keeps a refused sign-in, and how much of the client's User-Agent it keeps with it
FAILED_ATTEMPT_DAYS = 30
USER_AGENT_CHARACTERS = 256


class Fail2BanMiddleware(BaseHTTPMiddleware):
    """
    Fail2ban-like functionality for blocking IPs after failed authentication attempts.
    Automatically bans IPs that fail authentication too many times.
    """
    
    def __init__(self, app: ASGIApp,
                 max_attempts: int = 5,
                 ban_duration_minutes: int = 30,
                 db_path: Union[str, Callable[[], str]] = "data/fail2ban.db"):
        super().__init__(app)
        self.max_attempts = max_attempts
        self.ban_duration = timedelta(minutes=ban_duration_minutes)
        self._db_path_source = db_path
        self.db_path: Optional[str] = None  # db_path, or what it returns, once the first request arrives

        # In-memory cache for performance
        self.failed_attempts: Dict[str, List[datetime]] = defaultdict(list)
        self.banned_ips: Dict[str, datetime] = {}

        # Requests wait for the ban database, and the bans it holds, before they are checked. It is opened when the
        # first request arrives, after the application has started and loaded its configuration.
        self._database_ready: Optional[asyncio.Task] = None
        
        # The loop keeps only weak references to tasks, so the middleware holds its cleanup task
        self._cleanup_task = asyncio.create_task(self._cleanup_bans())
    
    async def _init_db(self):
        """Opens the ban database at db_path, or at the path a db_path function returns, creating its tables, and
        loads the bans it holds"""
        source = self._db_path_source
        self.db_path = str(source() if callable(source) else source)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS failed_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ip_address TEXT NOT NULL,
                    endpoint TEXT NOT NULL,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    user_agent TEXT,
                    username TEXT
                )
            """)
            
            await db.execute("""
                CREATE TABLE IF NOT EXISTS ip_bans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ip_address TEXT UNIQUE NOT NULL,
                    ban_start TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    ban_end TIMESTAMP NOT NULL,
                    reason TEXT,
                    attempt_count INTEGER
                )
            """)
            
            await db.execute("""
                CREATE INDEX IF NOT EXISTS idx_failed_ip 
                ON failed_attempts(ip_address, timestamp)
            """)
            
            await db.execute("""
                CREATE INDEX IF NOT EXISTS idx_ban_ip 
                ON ip_bans(ip_address, ban_end)
            """)
            
            await db.commit()
        
        # Load active bans into memory
        await self._load_active_bans()
    
    async def _load_active_bans(self):
        """Load active bans from database into memory"""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "SELECT ip_address, ban_end FROM ip_bans WHERE ban_end > ?",
                (datetime.now(timezone.utc).isoformat(),)
            )
            
            async for row in cursor:
                ip, ban_end_str = row
                self.banned_ips[ip] = datetime.fromisoformat(ban_end_str)
    
    async def _cleanup_bans(self):
        """Periodically clean up expired bans"""
        while True:
            await asyncio.sleep(60)  # Check every minute
            
            current_time = datetime.now(timezone.utc)
            
            # Clean in-memory bans
            expired_ips = [
                ip for ip, ban_end in self.banned_ips.items()
                if ban_end < current_time
            ]
            for ip in expired_ips:
                del self.banned_ips[ip]
                logger.info(f"Ban expired for IP: {ip}")
            
            # Clean old failed attempts from memory
            for ip in list(self.failed_attempts.keys()):
                self.failed_attempts[ip] = [
                    attempt for attempt in self.failed_attempts[ip]
                    if current_time - attempt < timedelta(hours=1)
                ]
                if not self.failed_attempts[ip]:
                    del self.failed_attempts[ip]

            if self.db_path:
                await self._prune_database(current_time)

    async def _prune_database(self, current_time: datetime):
        """Keeps the ban database's record of refused sign-ins for FAILED_ATTEMPT_DAYS and its bans until they end,
        so sign-in attempts from anyone cannot grow it without end"""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM failed_attempts WHERE timestamp < datetime('now', ?)",
                             (f"-{FAILED_ATTEMPT_DAYS} days",))
            await db.execute("DELETE FROM ip_bans WHERE ban_end < ?", (current_time.isoformat(),))
            await db.commit()
    
    async def record_failed_attempt(self, request: Request, username: Optional[str] = None):
        """Record a failed authentication attempt"""
        ip = client_address(request)
        current_time = datetime.now(timezone.utc)
        
        # Add to in-memory tracking
        self.failed_attempts[ip].append(current_time)
        
        # Record in database
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """INSERT INTO failed_attempts 
                   (ip_address, endpoint, user_agent, username) 
                   VALUES (?, ?, ?, ?)""",
                (ip, request.url.path,
                 request.headers.get("User-Agent", "")[:USER_AGENT_CHARACTERS],
                 username)
            )
            await db.commit()
        
        # Check if should ban
        recent_attempts = [
            attempt for attempt in self.failed_attempts[ip]
            if current_time - attempt < timedelta(minutes=10)
        ]
        
        if len(recent_attempts) >= self.max_attempts:
            await self._ban_ip(ip, len(recent_attempts))
    
    async def _ban_ip(self, ip: str, attempt_count: int):
        """Ban an IP address"""
        ban_end = datetime.now(timezone.utc) + self.ban_duration
        
        # Add to in-memory cache
        self.banned_ips[ip] = ban_end
        
        # Add to database
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """INSERT OR REPLACE INTO ip_bans 
                   (ip_address, ban_end, reason, attempt_count) 
                   VALUES (?, ?, ?, ?)""",
                (ip, ban_end.isoformat(), 
                 f"Too many failed authentication attempts",
                 attempt_count)
            )
            await db.commit()
        
        logger.warning(f"IP {ip} banned until {ban_end} after {attempt_count} failed attempts")
    
    async def dispatch(self, request: Request, call_next):
        if self._database_ready is None:
            self._database_ready = asyncio.create_task(self._init_db())
        await self._database_ready
        ip = client_address(request)

        # Check if IP is banned
        if ip in self.banned_ips:
            ban_end = self.banned_ips[ip]
            if ban_end > datetime.now(timezone.utc):
                remaining_seconds = int((ban_end - datetime.now(timezone.utc)).total_seconds())
                logger.warning(f"Blocked request from banned IP: {ip}")
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={
                        "detail": "IP address is temporarily banned",
                        "retry_after": remaining_seconds
                    },
                    headers={
                        "Retry-After": str(remaining_seconds)
                    }
                )
            else:
                # Ban expired, remove it
                del self.banned_ips[ip]
        
        # Process request
        response = await call_next(request)
        
        # Record failed authentication attempts
        if request.url.path.startswith("/api/auth/") and response.status_code == 401:
            await self.record_failed_attempt(request)
        
        return response


# Export middleware instances for use in FastAPI app
def setup_security_middleware(app, config: Optional[Dict] = None):
    """Setup all security middleware for the application"""
    
    config = config or {}
    
    # Add security headers
    app.add_middleware(
        SecurityHeadersMiddleware,
        hsts_header=config.get("hsts_header"),
        enable_csp=config.get("enable_csp", True),
        csp_policy=config.get("csp_policy")
    )
    
    # Add rate limiting
    app.add_middleware(
        RateLimitMiddleware,
        default_limit=config.get("rate_limit", 60),
        window_seconds=config.get("rate_window", 60),
        exempt_paths=config.get("exempt_paths", ["/webhook", "/health", "/api/health"])
    )
    
    # Add fail2ban
    app.add_middleware(
        Fail2BanMiddleware,
        max_attempts=config.get("max_auth_attempts", 5),
        ban_duration_minutes=config.get("ban_duration", 30),
        db_path=config.get("fail2ban_db", "data/fail2ban.db")
    )
    
    logger.info("Security middleware initialized")
    logger.info(f"Rate limiting: {config.get('rate_limit', 60)} requests per {config.get('rate_window', 60)} seconds")
    logger.info(f"Fail2ban: {config.get('max_auth_attempts', 5)} attempts before {config.get('ban_duration', 30)} minute ban")
    logger.info(f"Exempt paths: {config.get('exempt_paths', ['/webhook', '/health', '/api/health'])}")