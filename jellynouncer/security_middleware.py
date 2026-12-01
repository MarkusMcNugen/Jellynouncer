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

import os
import time
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional, Union
from collections import defaultdict, deque
from pathlib import Path
import aiosqlite
from fastapi import Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp
import logging

logger = logging.getLogger("jellynouncer.security")

# Proxies whose X-Forwarded-For and X-Forwarded-Proto uvicorn honours unless FORWARDED_ALLOW_IPS names others:
# loopback and the private networks a reverse proxy in front of the container sits on
DEFAULT_TRUSTED_PROXIES = "127.0.0.0/8,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7"


def trusted_proxies() -> str:
    """The proxies uvicorn takes the client address and scheme from: FORWARDED_ALLOW_IPS, else the defaults."""
    return os.environ.get("FORWARDED_ALLOW_IPS", DEFAULT_TRUSTED_PROXIES)


def proxy_settings() -> Dict[str, object]:
    """The uvicorn.run arguments that apply forwarding headers from trusted proxies only."""
    return {"proxy_headers": True, "forwarded_allow_ips": trusted_proxies()}


def client_address(request: Request) -> str:
    """The client's address. uvicorn has already put the forwarded client in place of a trusted proxy, and
    forwarding headers from any other peer are not read."""
    return request.client.host if request.client else "unknown"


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
        """Scripts and requests stay on the page's own origin. Styles and fonts also come from Google Fonts and the
        Font Awesome CDN, and images from any origin, so Jellyfin thumbnails load over http or https."""
        return (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com; "
            "font-src 'self' data: https://fonts.gstatic.com https://cdnjs.cloudflare.com; "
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
        
        # HSTS (only for HTTPS)
        hsts = self.hsts_header() if self.hsts_header and request.url.scheme == "https" else None
        if hsts:
            response.headers["Strict-Transport-Security"] = hsts
        
        # Content Security Policy
        if self.enable_csp:
            response.headers["Content-Security-Policy"] = self.csp_policy
        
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
        self.requests: Dict[str, deque] = defaultdict(deque)
        
        # Endpoint-specific limits (per minute)
        self.endpoint_limits = {
            "/api/auth/login": 10,  # 10 login attempts per minute (still restrictive for security)
            "/api/auth/register": 5,  # 5 registrations per minute
            "/api/auth/refresh": 30,  # 30 refreshes per minute
        }
        
        # The loop keeps only weak references to tasks, so the middleware holds its cleanup task
        self._cleanup_task = asyncio.create_task(self._cleanup_old_requests())
    
    async def _cleanup_old_requests(self):
        """Periodically clean up old request records"""
        while True:
            await asyncio.sleep(60)  # Run every minute
            current_time = time.time()
            for ip in list(self.requests.keys()):
                # Remove timestamps older than window
                while self.requests[ip] and self.requests[ip][0] < current_time - self.window_seconds:
                    self.requests[ip].popleft()
                # Remove empty deques
                if not self.requests[ip]:
                    del self.requests[ip]
    
    def _is_exempt(self, path: str) -> bool:
        """Check if path is exempt from rate limiting"""
        return any(path.startswith(exempt) for exempt in self.exempt_paths)
    
    def _get_limit_for_path(self, path: str) -> int:
        """Get rate limit for specific path"""
        for endpoint, limit in self.endpoint_limits.items():
            if path.startswith(endpoint):
                return limit
        return self.default_limit
    
    async def dispatch(self, request: Request, call_next):
        # Skip rate limiting for exempt paths
        if self._is_exempt(request.url.path):
            return await call_next(request)
        
        client_ip = client_address(request)
        current_time = time.time()
        
        # Get limit for this endpoint
        limit = self._get_limit_for_path(request.url.path)
        
        # Add current request timestamp
        self.requests[client_ip].append(current_time)
        
        # Count requests in current window
        window_start = current_time - self.window_seconds
        request_count = sum(1 for ts in self.requests[client_ip] if ts > window_start)
        
        # Check if limit exceeded
        if request_count > limit:
            logger.warning(f"Rate limit exceeded for {client_ip} on {request.url.path}")
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "detail": "Rate limit exceeded",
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
                 request.headers.get("User-Agent", ""),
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