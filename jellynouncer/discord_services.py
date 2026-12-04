#!/usr/bin/env python3
"""
Jellynouncer Discord Services Module

This module contains the Discord notification services including webhook management,
thumbnail verification, and template-based message formatting. The module provides
Discord integration with intelligent routing, rate limiting, and rich embed generation.

The two main classes work together to provide reliable Discord notifications:
- ThumbnailManager: Handles thumbnail URL generation, verification, and fallback strategies
- DiscordNotifier: Manages webhook delivery, template rendering, and rate limiting

Both classes include debug logging capabilities that integrate with the application's
logging system, providing detailed operational insights during development
and troubleshooting.

Classes:
    ThumbnailManager: Manages thumbnail URL generation and verification
    DiscordNotifier: Discord webhook notifier with multi-webhook support

Author: Mark Newton
Project: Jellynouncer
License: MIT
"""

import asyncio
import copy
import ipaddress
import json
import os
import time
import logging
import re
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List, Sequence, Set, Tuple
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from urllib.parse import urljoin, urlparse

import aiohttp
from jinja2 import TemplateNotFound, TemplateSyntaxError
from jinja2.sandbox import SandboxedEnvironment

from .config_models import DEFAULT_COLORS, DiscordConfig, TemplatesConfig
from .library_routing import NO_ANNOUNCEMENTS, library_route
from .discord_limits import clamped, fit_problems
from .media_models import MediaItem, deleted_file, resolution_name
from .ratings import rating_links
from .source_credits import credit_line, track_sources
from .notification_groups import GROUPABLE_ACTIONS, batch_key, category_of, group_variables, normalize_mode, template_setting
from .template_files import JELLYFIN_ICON_URL, create_template_environment
from .utils import get_logger


@dataclass
class PendingNotification:
    """A new or upgraded item waiting in its webhook's batch until the grouping delay ends."""
    action: str
    item: MediaItem
    changes: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Optional[Dict[str, Any]] = None
    thumbnail_url: Optional[str] = None


def webhook_label(url: Optional[str]) -> str:
    """A Discord webhook as logs name it: by its id, never by its URL, whose token is the secret."""
    match = re.search(r"/webhooks/(\d+)/", url or "")
    return f"webhook {match.group(1)}" if match else "webhook"


# Discord's error code for a plain message sent through a webhook of a forum channel, which takes only posts
FORUM_THREAD_REQUIRED = 220001


def discord_error_code(text: str) -> Optional[int]:
    """The code in a Discord error response's JSON body; None when the body has none."""
    try:
        body = json.loads(text)
    except ValueError:
        return None
    return body.get("code") if isinstance(body, dict) else None


def forum_post(data: Dict[str, Any], tag_ids: List[str]) -> Dict[str, Any]:
    """The message as a post of its own in a forum channel: named after its first embed's title (markdown removed,
    at most 100 characters, as Discord allows), with the tags given. A message that already names a post or a
    thread is returned as it is."""
    if "thread_name" in data or "thread_id" in data:
        return data
    embeds = data.get("embeds") or [{}]
    title = re.sub(r"[*_`~|]", "", str(embeds[0].get("title") or "")).strip()
    post = {**data, "thread_name": (title or "Jellynouncer")[:100]}
    if tag_ids:
        post["applied_tags"] = list(tag_ids)
    return post


# What became of one webhook request: Discord took it; Discord asked us to wait (429); it may work later (5xx, timeout,
# connection error); or Discord refused it for good (any other 4xx: unknown webhook, bad payload)
SENT, RATE_LIMITED, RETRY, FAILED = "sent", "rate_limited", "retry", "failed"


def retry_after_seconds(value: Optional[str]) -> float:
    """The wait a Retry-After header asks for; Discord sends decimal seconds. An unreadable value waits 60 s."""
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return 60.0


def shipped_template_name(setting: str) -> str:
    """The file name TemplatesConfig gives a template setting by default."""
    return TemplatesConfig.model_fields[setting].default


# Discord's limits for a webhook message's embeds, in characters and counts
EMBED_TEXT_LIMITS = (("title", 256), ("description", 4096))
FIELD_TEXT_LIMITS = (("name", 256), ("value", 1024))
MAX_EMBEDS, MAX_FIELDS, MAX_EMBED_TEXT = 10, 25, 6000


def clip(text: str, limit: int) -> str:
    """text cut to limit characters, its last one an ellipsis, when it is longer."""
    return text if len(text) <= limit else text[:max(limit - 1, 0)] + "…"


def embed_text_length(embed: Dict[str, Any]) -> int:
    """The characters of an embed that count towards Discord's 6000: title, description, fields, footer, author."""
    fields = embed.get("fields") if isinstance(embed.get("fields"), list) else []
    footer = embed.get("footer") if isinstance(embed.get("footer"), dict) else {}
    author = embed.get("author") if isinstance(embed.get("author"), dict) else {}
    texts = [embed.get("title"), embed.get("description"), footer.get("text"), author.get("name")]
    texts += [part for field in fields if isinstance(field, dict) for part in (field.get("name"), field.get("value"))]
    return sum(len(text) for text in texts if isinstance(text, str))


def fit_discord_limits(body: Dict[str, Any]) -> Dict[str, Any]:
    """A copy of a webhook body within the sizes Discord accepts, so a long overview or a large group is shortened
    rather than refused: at most 10 embeds of at most 25 fields, each text clipped to its limit, and when the
    embeds' text is still over 6000 characters, fields dropped and then descriptions clipped, last embed first."""
    body = copy.deepcopy(body)
    embeds = [embed for embed in body.get("embeds") or [] if isinstance(embed, dict)][:MAX_EMBEDS]
    for embed in embeds:
        for key, limit in EMBED_TEXT_LIMITS:
            if isinstance(embed.get(key), str):
                embed[key] = clip(embed[key], limit)
        if isinstance(embed.get("fields"), list):
            embed["fields"] = embed["fields"][:MAX_FIELDS]
            for field in embed["fields"]:
                for key, limit in FIELD_TEXT_LIMITS:
                    if isinstance(field, dict) and isinstance(field.get(key), str):
                        field[key] = clip(field[key], limit)
        if isinstance(embed.get("footer"), dict) and isinstance(embed["footer"].get("text"), str):
            embed["footer"]["text"] = clip(embed["footer"]["text"], 2048)
        if isinstance(embed.get("author"), dict) and isinstance(embed["author"].get("name"), str):
            embed["author"]["name"] = clip(embed["author"]["name"], 256)

    for embed in reversed(embeds):
        while sum(map(embed_text_length, embeds)) > MAX_EMBED_TEXT and embed.get("fields"):
            embed["fields"].pop()
        excess = sum(map(embed_text_length, embeds)) - MAX_EMBED_TEXT
        if excess > 0 and isinstance(embed.get("description"), str):
            embed["description"] = clip(embed["description"], max(len(embed["description"]) - excess, 1))
    if "embeds" in body:
        body["embeds"] = embeds
    return body


# The addresses in an embed that Discord checks, as (object, key): the embed's own link, and the pictures and links
# of its parts. A thumbnail or image is nothing without its address, so it goes with it.
EMBED_ADDRESSES = ((None, "url"), ("thumbnail", "url"), ("image", "url"), ("author", "url"), ("author", "icon_url"),
                   ("footer", "icon_url"))
PICTURE_PARTS = ("thumbnail", "image")
PICTURE_OBJECTS = frozenset(PICTURE_PARTS)

# A picture uploaded with a post, as an embed names it
ATTACHMENT = "attachment://"
# Name endings that only a local network resolves
LOCAL_NAME_ENDINGS = (".local", ".lan", ".home", ".internal", ".localdomain", ".home.arpa")
# The largest picture uploaded with a post, under Discord's limit for a webhook's files
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
# How long the server's own icon, read from its web client's manifest, is used before it is read again
SERVER_ICON_REFRESH_SECONDS = 3600
PICTURE_EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}


def address_parts(address: Any) -> Tuple[str, str]:
    """An address's scheme and host name, lowercased, or empty strings for what does not parse as one."""
    if not isinstance(address, str):
        return "", ""
    try:
        parsed = urlparse(address.strip())
        return parsed.scheme.lower(), (parsed.hostname or "").lower()
    except ValueError:
        return "", ""


def discord_can_reach(address: str) -> bool:
    """Whether Discord can fetch an address itself: a host name with a dot outside the endings only a local network
    resolves, or a public IP address. A name without a dot, or a private, loopback, link-local or shared address,
    is reached only from the local network."""
    _, host = address_parts(address)
    if "." not in host or host.endswith(LOCAL_NAME_ENDINGS):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return True


def manifest_icon(manifest: Any) -> Optional[str]:
    """The address a Jellyfin web client's manifest.json gives its touch icon for a footer, as written there (usually
    relative to the web client): the 144 x 144 one, else the largest no wider than 512, else the first it names; None
    when it names none."""
    if not isinstance(manifest, dict):
        return None
    icons = [icon for icon in manifest.get("icons") or [] if isinstance(icon, dict) and icon.get("src")]

    def width(icon: Dict[str, Any]) -> int:
        widths = [int(size.split("x")[0]) for size in str(icon.get("sizes") or "").split()
                  if size.split("x")[0].isdigit()]
        return max(widths, default=0)

    exact = [icon for icon in icons if width(icon) == 144]
    fitting = [icon for icon in icons if 0 < width(icon) <= 512]
    chosen = exact[0] if exact else max(fitting, key=width) if fitting else icons[0] if icons else None
    return chosen["src"] if chosen else None


def unusable_host(address: Any) -> Optional[str]:
    """For an address Discord refuses in an embed, its host name, or "" when it has none; None for an address Discord
    takes, and for a picture uploaded with the post. Discord refuses a whole message over one address whose host
    name has no dot, such as http://jellyfin:8096."""
    if isinstance(address, str) and address.startswith(ATTACHMENT):
        return None
    if not isinstance(address, str):
        return ""
    _, host = address_parts(address)
    return None if "." in host else host


def webhook_request(data: Dict[str, Any], files: Sequence[Tuple[str, bytes, str]]) -> Dict[str, Any]:
    """The keyword arguments of a webhook request: the body as JSON, or, with files, as multipart: the body in
    payload_json naming each file as an attachment, and each file as files[n]. Built for each request, since a
    multipart body is consumed by sending it."""
    if not files:
        return {"json": data}
    form = aiohttp.FormData()
    payload = dict(data, attachments=[{"id": index, "filename": name} for index, (name, _, _) in enumerate(files)])
    form.add_field("payload_json", json.dumps(payload), content_type="application/json")
    for index, (name, content, content_type) in enumerate(files):
        form.add_field(f"files[{index}]", content, filename=name, content_type=content_type)
    return {"data": form}


def without_unusable_addresses(body: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """A copy of a webhook body without the embed links and pictures Discord would refuse the whole message over, and
    the host names of the addresses it left out ("" for one without a host), so the message goes out without them."""
    body = copy.deepcopy(body)
    dropped: List[str] = []
    for embed in body.get("embeds") or []:
        if not isinstance(embed, dict):
            continue
        for part, key in EMBED_ADDRESSES:
            holder = embed if part is None else embed.get(part)
            if not isinstance(holder, dict) or holder.get(key) is None:
                continue
            host = unusable_host(holder[key])
            if host is None:
                continue
            dropped.append(host)
            if part in PICTURE_OBJECTS:
                del embed[part]
            else:
                del holder[key]
    return body, dropped


# The notifications.colors key whose color an upgrade takes, by the type of its change
UPGRADE_COLOR_KEYS = {
    "resolution": "resolution_upgrade",
    "video_codec": "codec_upgrade",
    "audio_codec": "audio_upgrade",
    "audio_channels": "audio_upgrade",
    "hdr_status": "hdr_upgrade",
    "provider_ids": "provider_update",
}


def template_cache_dir(data_dir: str) -> str:
    """The folder compiled templates are cached in, template_cache in the data directory; created when missing."""
    cache_dir = os.path.join(data_dir, 'template_cache')
    os.makedirs(cache_dir, exist_ok=True)
    return cache_dir


class ThumbnailManager:
    # Pre-compiled regex for UUID validation (10x faster than compiling each time)
    _UUID_PATTERN = re.compile(r'^[a-fA-F0-9]{32}$')
    """
    Manages thumbnail URL generation and verification for Discord notifications.

    This class handles the complex process of generating reliable thumbnail URLs
    for different types of media content. It provides intelligent fallback
    strategies when primary thumbnails are unavailable or broken.

    **Why Thumbnail Management is Complex:**
    Jellyfin generates thumbnails dynamically, but they may not always be available:
    - New content might not have processed thumbnails yet
    - Network issues can prevent thumbnail loading
    - Some media types don't have suitable thumbnail sources
    - Different media types need different thumbnail approaches

    This manager provides a robust system that tries multiple sources and
    fallback strategies to ensure Discord embeds always have appropriate images.

    **Thumbnail Sources (in order of preference):**
    1. Primary image from Jellyfin (highest quality)
    2. Backdrop image (good for movies/shows)
    3. Logo image (for branding)
    4. Generic fallback based on media type

    Attributes:
        base_url (str): Base URL for Jellyfin server thumbnail requests
        public_url (str): The address people open Jellyfin at, which handed-out thumbnail URLs use
        session (aiohttp.ClientSession): HTTP session for thumbnail verification
        cache (Dict): In-memory cache of verified thumbnail URLs
        logger (logging.Logger): Component-specific logger

    Example:
        ```python
        manager = ThumbnailManager("http://jellyfin:8096", "https://jellyfin.example.com")

        # Get thumbnail for a movie
        thumbnail = await manager.get_thumbnail_url(
            item_id="123",
            media_type="Movie",
            primary_image_tag="abc123"
        )

        # Verify thumbnail is accessible
        is_valid = await manager.verify_thumbnail(thumbnail)
        ```
    """

    def __init__(self, jellyfin_url: str, public_url: Optional[str] = None):
        """
        Initialize thumbnail manager with Jellyfin connection details.

        Args:
            jellyfin_url (str): Base URL of the Jellyfin server, which thumbnails are verified through
            public_url (Optional[str]): The address people open Jellyfin at, which the thumbnail URLs handed out
                use; jellyfin_url when not given
        """
        self.base_url = jellyfin_url.rstrip('/')
        self.public_url = (public_url or jellyfin_url).rstrip('/')
        self.session: Optional[aiohttp.ClientSession] = None
        # Use OrderedDict for LRU-style cache with TTL
        self.cache: OrderedDict[str, Tuple[Optional[str], float]] = OrderedDict()
        self.cache_ttl = 3600  # 1 hour TTL for thumbnail URLs
        self.cache_max_size = 500  # Maximum cache entries
        self.logger = get_logger("jellynouncer.discord.thumbnails")
        self._owns_session = False

    async def initialize(self) -> None:
        """
        Initialize HTTP session with connection pooling for thumbnail operations.

        This method sets up the aiohttp session with optimized connection pooling
        for better performance and resource usage. Connection pooling reuses TCP
        connections, reducing latency and improving throughput.
        """
        if self.session is None:
            # Configure connection pool for optimal performance
            connector = aiohttp.TCPConnector(
                limit=100,  # Total connection pool limit
                limit_per_host=30,  # Per-host connection limit
                ttl_dns_cache=300,  # DNS cache timeout in seconds
                enable_cleanup_closed=True  # Clean up closed connections
            )
            timeout = aiohttp.ClientTimeout(total=10)
            self.session = aiohttp.ClientSession(
                timeout=timeout,
                connector=connector
            )
            self._owns_session = True  # Track if we created the session
            self.logger.debug("Thumbnail manager HTTP session created with connection pooling")
        else:
            self._owns_session = False  # We're using a shared session
            self.logger.debug("Thumbnail manager using shared HTTP session")

    async def cleanup(self) -> None:
        """
        Clean up HTTP session and resources.

        This method should be called during application shutdown to properly
        close the HTTP session and prevent resource leaks.
        """
        if self.session and self._owns_session:
            await self.session.close()
            self.session = None
            self.logger.debug("Thumbnail manager HTTP session closed")

    def _format_uuid_for_jellyfin(self, item_id: str) -> str:
        """
        Format a UUID string to the proper Jellyfin URL format with hyphens.

        Jellyfin stores UUIDs without hyphens but requires them with hyphens in URLs.
        This method converts from the database format to the URL format.

        Args:
            item_id (str): UUID string either with or without hyphens

        Returns:
            str: UUID formatted with hyphens for use in Jellyfin URLs

        Example:
            >>> ThumbnailManager._format_uuid_for_jellyfin("f549ba7fe88b2cbd7ac1794c029d5518")
            "f549ba7f-e88b-2cbd-7ac1-794c029d5518"

            >>> ThumbnailManager._format_uuid_for_jellyfin("f549ba7f-e88b-2cbd-7ac1-794c029d5518")
            "f549ba7f-e88b-2cbd-7ac1-794c029d5518"
        """
        # Remove any existing hyphens
        clean_uuid = item_id.replace('-', '')

        # Validate that we have a 32-character hex string using pre-compiled pattern
        if len(clean_uuid) != 32 or not self._UUID_PATTERN.match(clean_uuid):
            # If it's not a valid UUID format, return as-is
            # This handles edge cases where item_id might not be a UUID
            return item_id

        # Format as UUID: 8-4-4-4-12
        formatted_uuid = f"{clean_uuid[:8]}-{clean_uuid[8:12]}-{clean_uuid[12:16]}-{clean_uuid[16:20]}-{clean_uuid[20:]}"

        return formatted_uuid

    async def get_thumbnail_url(
            self,
            item_id: str,
            media_type: str,
            primary_image_tag: Optional[str] = None,
            backdrop_image_tag: Optional[str] = None,
            logo_image_tag: Optional[str] = None
    ) -> Optional[str]:
        """
        Get the best available thumbnail URL for a media item.

        This method implements an intelligent fallback strategy to find the best
        available thumbnail for Discord embeds. It tries multiple image sources
        in order of preference and verifies that URLs are accessible.

        **Fallback Strategy:**
        1. Primary image (poster/cover art) - best quality and most appropriate
        2. Backdrop image - good for movies/shows, provides context
        3. Logo image - shows branding, better than no image
        4. Generic fallback - based on media type

        **Standardized Parameters:**
        - quality=90 (high quality for Discord)
        - maxWidth=500 (optimal for Discord embeds)
        - maxHeight=400 (prevents oversized images)

        Args:
            item_id (str): Jellyfin item ID
            media_type (str): Type of media (Movie, Series, Episode, Audio, etc.)
            primary_image_tag (Optional[str]): Primary image tag from Jellyfin
            backdrop_image_tag (Optional[str]): Backdrop image tag from Jellyfin
            logo_image_tag (Optional[str]): Logo image tag from Jellyfin

        Returns:
            Optional[str]: Best available thumbnail URL, or None if none available

        Example:
            ```python
            # Movie with all image types available
            url = await manager.get_thumbnail_url(
                item_id="123",
                media_type="Movie",
                primary_image_tag="abc123",
                backdrop_image_tag="def456",
                logo_image_tag="ghi789"
            )

            # Episode with only primary image
            url = await manager.get_thumbnail_url(
                item_id="456",
                media_type="Episode",
                primary_image_tag="jkl012"
            )
            ```
        """
        # Check cache first with TTL validation
        cache_key = f"{item_id}:{primary_image_tag}:{backdrop_image_tag}:{logo_image_tag}"
        current_time = time.time()
        
        if cache_key in self.cache:
            cached_url, cached_time = self.cache[cache_key]
            # Check if cache entry is still valid
            if current_time - cached_time < self.cache_ttl:
                # Move to end for LRU behavior
                self.cache.move_to_end(cache_key)
                if cached_url is not None:
                    self.logger.debug(f"Using cached thumbnail for item {item_id}")
                    return cached_url
                else:
                    self.logger.debug(f"Cached result shows no thumbnail available for item {item_id}")
                    return None
            else:
                # Cache expired, remove it
                del self.cache[cache_key]
                self.logger.debug(f"Cache expired for item {item_id}, fetching new thumbnail")

        # DEBUG: Log incoming parameters
        self.logger.debug(f"get_thumbnail_url called with:")
        self.logger.debug(f"  item_id: {item_id}")
        self.logger.debug(f"  media_type: {media_type}")
        self.logger.debug(f"  primary_image_tag: {primary_image_tag} (type: {type(primary_image_tag)})")
        self.logger.debug(f"  backdrop_image_tag: {backdrop_image_tag} (type: {type(backdrop_image_tag)})")
        self.logger.debug(f"  logo_image_tag: {logo_image_tag} (type: {type(logo_image_tag)})")

        # Format item_id for Jellyfin URL (convert from unhyphenated to hyphenated UUID)
        formatted_item_id = self._format_uuid_for_jellyfin(item_id)
        self.logger.debug(f"Formatted item ID for URL: {item_id} -> {formatted_item_id}")

        # Standardized image parameters for consistency with templates
        # API key removed - images must be publicly accessible in Jellyfin
        image_params = "quality=90&maxWidth=500&maxHeight=400"

        # Thumbnail sources in order of preference, as paths: each is verified through base_url and handed out
        # on public_url, the same path on the address people open
        thumbnail_candidates = []

        # Primary image (poster/cover) - highest priority
        if primary_image_tag:
            thumbnail_candidates.append(
                ("Primary", f"/Items/{formatted_item_id}/Images/Primary?{image_params}&tag={primary_image_tag}"))

        # Backdrop image - good fallback for movies/shows
        if backdrop_image_tag:
            thumbnail_candidates.append(
                ("Backdrop", f"/Items/{formatted_item_id}/Images/Backdrop?{image_params}&tag={backdrop_image_tag}"))

        # Logo image - branding fallback
        if logo_image_tag:
            thumbnail_candidates.append(
                ("Logo", f"/Items/{formatted_item_id}/Images/Logo?{image_params}&tag={logo_image_tag}"))

        self.logger.debug(f"Checking {len(thumbnail_candidates)} thumbnail candidates for item {formatted_item_id}")

        # Test each candidate URL
        for image_type, path in thumbnail_candidates:
            if await self.verify_thumbnail(self.base_url + path):
                self.logger.debug(f"Using {image_type} thumbnail for item {formatted_item_id}")
                url = self.public_url + path
                # Store with timestamp for TTL
                self._add_to_cache(cache_key, url)
                return url
            else:
                self.logger.debug(f"{image_type} thumbnail not accessible for item {formatted_item_id}")

        # If no thumbnails work, log and return None
        self.logger.warning(f"No accessible thumbnails found for item {formatted_item_id} ({media_type})")
        self._add_to_cache(cache_key, None)
        return None

    def _add_to_cache(self, key: str, value: Optional[str]) -> None:
        """
        Add item to cache with TTL and LRU eviction.
        
        Args:
            key: Cache key
            value: URL to cache (or None)
        """
        # Remove oldest item if cache is full
        if len(self.cache) >= self.cache_max_size:
            # Remove oldest item (first in OrderedDict)
            self.cache.popitem(last=False)
        
        # Add new item with timestamp
        self.cache[key] = (value, time.time())
        # Move to end for LRU
        self.cache.move_to_end(key)
    
    async def verify_thumbnail(self, url: str) -> bool:
        """
        Verify that a thumbnail URL is accessible and returns valid image data.

        This method performs a GET request with a Range header to check if the
        thumbnail is accessible. This is more compatible than HEAD requests
        and still efficient as it only downloads a small portion of the image.

        Args:
            url (str): Thumbnail URL to verify

        Returns:
            bool: True if thumbnail is accessible, False otherwise

        Example:
            ```python
            url = "http://jellyfin:8096/Items/123/Images/Primary?..."
            is_valid = await manager.verify_thumbnail(url)
            if is_valid:
                # Use the thumbnail in Discord embed
                pass
            else:
                # Try fallback thumbnail
                pass
            ```
        """
        if not self.session:
            self.logger.warning("HTTP session not initialized, cannot verify thumbnail")
            return False

        try:
            # Use GET with Range header for better compatibility
            # Some servers/proxies don't properly support HEAD requests for images
            headers = {
                'Range': 'bytes=0-1024',  # Only download first 1KB to verify
                'Accept': 'image/*'
            }

            self.logger.debug(f"Verifying thumbnail URL: {url}")

            async with self.session.get(url, headers=headers, allow_redirects=True) as response:
                # Accept 200 (OK) and 206 (Partial Content) as success
                is_accessible = response.status in [200, 206]

                if is_accessible:
                    # Additional validation: check if content type is an image
                    content_type = response.headers.get('Content-Type', '').lower()
                    if content_type and not content_type.startswith('image/'):
                        self.logger.warning(f"URL returned non-image content type: {content_type}")
                        is_accessible = False
                    else:
                        self.logger.debug(f"Thumbnail verified successfully: {url}")
                else:
                    self.logger.debug(f"Thumbnail not accessible (HTTP {response.status}): {url}")
                    # Log response headers for debugging
                    self.logger.debug(f"Response headers: {dict(response.headers)}")

                return is_accessible

        except asyncio.TimeoutError:
            self.logger.warning(f"Thumbnail verification timeout: {url}")
            return False
        except aiohttp.ClientError as e:
            self.logger.warning(f"Thumbnail verification failed: {url} - {e}")
            return False
        except Exception as e:
            self.logger.error(f"Unexpected error verifying thumbnail: {url} - {e}", exc_info=True)
            return False


class DiscordNotifier:
    """
    Discord webhook notifier with multi-webhook support and template rendering.

    This class handles all Discord notification functionality, including webhook
    management, template rendering, rate limiting, and error recovery. It supports
    multiple webhooks for different content types and provides rich embed formatting.

    **Multi-Webhook Strategy:**
    The notifier can route different types of content to different Discord channels:
    - Movies → Movies channel webhook
    - TV Shows → TV Shows channel webhook
    - Music → Music channel webhook
    - Fallback → General webhook for unmatched content

    This allows for organized notifications where users can subscribe to only
    the content types they're interested in.

    **Template System:**
    Uses Jinja2 templates to create rich Discord embeds with:
    - Dynamic content based on media type
    - Conditional fields (only show if data exists)
    - Custom formatting and styling
    - Fallback templates for different scenarios

    **Rate Limiting:**
    Implements intelligent rate limiting to respect Discord's API limits:
    - Tracks requests per webhook URL
    - Implements exponential backoff for failures
    - Queues notifications during rate limit periods

    Attributes:
        config (DiscordConfig): Discord configuration from application config
        thumbnail_manager (ThumbnailManager): Thumbnail URL management
        session (aiohttp.ClientSession): HTTP session for webhook requests
        rate_limits (Dict): Rate limiting state per webhook URL
        jinja_env (SandboxedEnvironment): Jinja2 template environment
        logger (logging.Logger): Component-specific logger

    Example:
        ```python
        notifier = DiscordNotifier(discord_config, templates_config, thumbnail_manager)
        await notifier.initialize()

        # Send notification for a movie
        result = await notifier.send_notification(movie_item, "added")
        if result["success"]:
            logger.info("Notification sent successfully")
        ```
    """

    def __init__(self, config: DiscordConfig):
        """
        Initialize Discord notifier with configuration.

        Args:
            config (DiscordConfig): Discord webhook and notification configuration
        """
        self.config = config
        self.session: Optional[aiohttp.ClientSession] = None
        self.notifications_config = None
        self.rate_limits: Dict[str, Dict[str, Any]] = {}
        # Webhooks Discord refused a plain message for because they post to a forum channel; each message to one is
        # sent as a post of its own
        self.forum_webhooks: set = set()
        # Host names whose links and pictures have been left out of a post, each warned about once
        self.reported_hosts: set = set()
        # The server's own icon for footers, at its public address, and when it was last read; None until read, and
        # when Discord cannot reach the server or its web client names no icon
        self.server_icon: Optional[str] = None
        self.server_icon_read_at = 0.0
        self.jinja_env: Optional[SandboxedEnvironment] = None

        # Create thumbnail manager internally (needs Jellyfin config from main config)
        # This will need to be set during initialize() when full config is available
        self.thumbnail_manager = None

        self.logger = get_logger("jellynouncer.discord")

        # Template directory will be set during initialize() when templates_config is available
        self.template_dir = None
        self.templates_config: Optional[TemplatesConfig] = None
        self.template_cache: Optional[str] = None  # Compiled-template cache folder, set by initialize()
        self.webhooks = {}  # Make sure this is initialized

        # Grouped notifications waiting for their webhook's delay: batch key -> {"entries": [...], "timer": task}
        self._batches: Dict[Tuple, Dict[str, Any]] = {}
        self._batch_timers: set = set()
        
        # Notification queue for handling rate limits and retries
        self.notification_queue: Optional[asyncio.Queue] = None
        self.queue_processor_task: Optional[asyncio.Task] = None
        self.max_queue_size = 1000  # Support large library updates
        self.max_retries = 3
        self.retry_delay = 60  # Base retry delay in seconds
        
        # Queue statistics
        self.queue_stats = {
            'total_queued': 0,
            'total_sent': 0,
            'total_failed': 0,
            'total_retried': 0,
            'current_queue_size': 0,
            'rate_limit_hits': 0
        }
        
        # Template performance tracking
        self.template_stats = {
            'render_count': 0,
            'total_render_time_ms': 0.0,  # Float for accumulated time
            'cache_hits': 0,
            'cache_misses': 0,
            'slowest_render_ms': 0.0,  # Float for time in ms
            'slowest_template': '',  # String for template name
            'avg_render_time_ms': 0.0,  # Float for average
            'cache_hit_rate': 0.0  # Float for percentage
        }

    async def initialize(self, session: aiohttp.ClientSession, jellyfin_config, templates_config, notifications_config=None,
                         data_dir: Optional[str] = None) -> None:
        """Initialize Discord notifier with shared session and configuration dependencies. Compiled templates are
        cached in data_dir's template_cache, and not cached without a data_dir."""
        self.session = session
        self.notifications_config = notifications_config
        self.template_cache = template_cache_dir(data_dir) if data_dir else None

        # Set template directory from templates_config
        self.template_dir = templates_config.directory
        self.templates_config = templates_config

        # Create thumbnail manager that will share the same session
        self.thumbnail_manager = ThumbnailManager(
            jellyfin_url=jellyfin_config.server_url, public_url=jellyfin_config.public_base_url
        )
        # Pass the shared session to thumbnail manager instead of letting it create its own
        self.thumbnail_manager.session = session
        # Don't call initialize() on thumbnail_manager since it would create another session

        if self.jinja_env is None:
            self.jinja_env = create_template_environment(self.template_dir, self.template_cache)
            self.logger.debug(f"Template environment initialized with directory: {self.template_dir}")

        # Initialize notification queue
        self.notification_queue = asyncio.Queue(maxsize=self.max_queue_size)
        
        # Start queue processor background task
        self.queue_processor_task = asyncio.create_task(self._process_notification_queue())
        self.logger.info(f"Notification queue initialized (max size: {self.max_queue_size})")

        self.logger.info("Discord notifier initialized successfully")

    def apply_settings(self, config: DiscordConfig, jellyfin_config, templates_config, notifications_config) -> None:
        """Takes new settings from the next notification on. The queue, the grouped notifications waiting for their
        delay and the rate-limit state carry over; a changed template directory gets a template environment of its
        own, and a changed Jellyfin URL or public address a thumbnail manager of its own and a new reading of the
        server's icon with the next notification."""
        self.config = config
        self.notifications_config = notifications_config
        self.templates_config = templates_config
        if templates_config.directory != self.template_dir:
            self.template_dir = templates_config.directory
            self.jinja_env = create_template_environment(self.template_dir, self.template_cache)
        addresses = (jellyfin_config.server_url.rstrip('/'), jellyfin_config.public_base_url.rstrip('/'))
        if self.thumbnail_manager is None or (self.thumbnail_manager.base_url,
                                              self.thumbnail_manager.public_url) != addresses:
            self.thumbnail_manager = ThumbnailManager(jellyfin_url=jellyfin_config.server_url,
                                                      public_url=jellyfin_config.public_base_url)
            self.thumbnail_manager.session = self.session
            self.server_icon_read_at = 0.0

    async def cleanup(self) -> None:
        """
        Clean up HTTP session and resources.

        This method should be called during application shutdown to properly
        close the HTTP session and prevent resource leaks.
        """
        # Send grouped notifications still waiting for their delay
        await self.flush_all_batches()

        # Stop queue processor task
        if self.queue_processor_task and not self.queue_processor_task.done():
            self.queue_processor_task.cancel()
            try:
                await self.queue_processor_task
            except asyncio.CancelledError:
                pass
            self.logger.debug("Notification queue processor stopped")
        
        # Process any remaining queued notifications
        if self.notification_queue and not self.notification_queue.empty():
            remaining = self.notification_queue.qsize()
            self.logger.warning(f"Shutting down with {remaining} notifications still in queue")
        
        if self.session:
            await self.session.close()
            self.session = None
            self.logger.debug("Discord notifier HTTP session closed")

    async def _process_notification_queue(self) -> None:
        """
        Background task to process queued notifications with rate limiting and retry logic.
        
        This task continuously processes the notification queue, handling:
        - Rate limiting with intelligent backoff
        - Retry logic with exponential backoff
        - Batch processing during high load
        - Queue statistics tracking
        """
        self.logger.info("Notification queue processor started")
        
        while True:
            try:
                notification = await self.notification_queue.get()
                self.queue_stats['current_queue_size'] = self.notification_queue.qsize()
                webhook_url = notification['webhook_url']
                item_name = notification.get('item_name', 'Unknown')
                retry_count = notification.get('retry_count', 0)

                # Not due yet (a retry's backoff, or a webhook that is rate limited): back in the queue, with a short
                # pause so waiting notifications do not spin while the others keep moving
                wait_time = notification.get('not_before', 0) - time.time()
                if wait_time > 0 or await self.is_rate_limited(webhook_url):
                    if wait_time <= 0:
                        self.queue_stats['rate_limit_hits'] += 1
                    self._requeue(notification)
                    await asyncio.sleep(min(wait_time, 1.0) if wait_time > 0 else 1.0)
                    continue

                outcome = await self.send_webhook(webhook_url, notification['data'], notification.get('uploads', ()))
                if outcome == SENT:
                    self.queue_stats['total_sent'] += 1
                    self.logger.debug(f"Successfully sent queued notification for {item_name}")
                elif outcome == RATE_LIMITED:
                    # Discord's wait is kept as the webhook's blocked_until; a rate limit is not a failed attempt
                    self._requeue(notification)
                elif outcome == RETRY and retry_count < self.max_retries:
                    retry_count += 1
                    retry_delay = self.retry_delay * (2 ** (retry_count - 1))  # Exponential backoff
                    self.logger.warning(f"Failed to send notification for {item_name}, "
                                        f"retry {retry_count}/{self.max_retries} in {retry_delay}s")
                    notification['retry_count'] = retry_count
                    notification['not_before'] = time.time() + retry_delay
                    self.queue_stats['total_retried'] += 1
                    self._requeue(notification)
                else:
                    # Refused for good (FAILED), or still failing after every retry
                    self.queue_stats['total_failed'] += 1
                    self.logger.error(f"Failed to send notification for {item_name} "
                                      f"({'after ' + str(self.max_retries) + ' retries' if outcome == RETRY else 'refused'})"
                                      f" - notification dropped")

                # Small delay between notifications to prevent overwhelming Discord
                await asyncio.sleep(0.5)
                
            except asyncio.CancelledError:
                self.logger.info("Notification queue processor shutting down")
                break
            except Exception as e:
                self.logger.error(f"Error in notification queue processor: {e}")
                await asyncio.sleep(1)  # Prevent tight error loop

    def get_webhook_url(self, media_type: str) -> Optional[str]:
        """
        Get appropriate webhook URL based on media type and configuration.

        This method implements the routing logic that directs different types
        of media notifications to different Discord channels/webhooks.

        **Routing Logic:**
        1. Check for media-type-specific webhook (movies, tv, music)
        2. Fall back to general webhook if specific webhook not configured
        3. Return None if no applicable webhook is configured

        **Webhook Configuration Structure:**
        The method accesses webhooks through the nested configuration structure:
        - config.webhooks["movies"] for movie content
        - config.webhooks["tv"] for TV shows and episodes
        - config.webhooks["music"] for audio content
        - config.webhooks["default"] for fallback/general content

        Only enabled webhooks with valid URLs are considered for routing.

        Args:
            media_type (str): Type of media content (Movie, Series, Episode, Audio, etc.)

        Returns:
            Optional[str]: Webhook URL to use, or None if no webhook configured

        Example:
            ```python
            # Route a movie to movies webhook
            webhook_url = notifier.get_webhook_url("Movie")

            # Route a TV episode to TV webhook
            webhook_url = notifier.get_webhook_url("Episode")

            # Route music to music webhook
            webhook_url = notifier.get_webhook_url("Audio")
            ```
        """

        webhook_key, webhook_url = self._route(media_type)
        if webhook_url is None:
            self.logger.warning(f"No webhook configured for media type: {media_type}")
        return webhook_url

    def _route(self, media_type: str, library_id: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
        """Returns (webhook key, URL) for an item: (NO_ANNOUNCEMENTS, None) when its library's route is none; the
        webhook its library's route names when that one is enabled; else its kind's own enabled webhook (movies, tv
        or music); else the default webhook; else (None, None)."""
        route = library_route(library_id, getattr(self.config, "library_routes", None) or {})
        if route == NO_ANNOUNCEMENTS:
            return NO_ANNOUNCEMENTS, None
        category = category_of(media_type)
        for webhook_key in ([route] if route else []) + ([category] if category != "other" else []) + ["default"]:
            webhook_config = self.config.webhooks.get(webhook_key)
            if webhook_config and webhook_config.enabled and webhook_config.url:
                return webhook_key, webhook_config.url
        return None, None

    def _grouping(self, webhook_key: Optional[str]) -> Tuple[str, float, int]:
        """The grouping of the webhook a notification goes to, as (mode, delay in seconds, items per message)."""
        webhook_config = self.config.webhooks.get(webhook_key) if webhook_key else None
        grouping = getattr(webhook_config, "grouping", None) or {}
        mode = normalize_mode(grouping.get("mode"))
        try:
            delay_seconds = max(float(grouping.get("delay_minutes", 5)), 0.0) * 60
            max_items = max(int(grouping.get("max_items", 25)), 1)
        except (TypeError, ValueError):
            self.logger.warning(f"Invalid grouping settings for webhook {webhook_key}: {grouping}; "
                                f"using a 5 minute delay and 25 items per message")
            delay_seconds, max_items = 300.0, 25
        return mode, delay_seconds, max_items

    def _template_name(self, mode: str, action: str) -> str:
        """The configured template file for a notification, or the shipped one when none is configured."""
        setting = template_setting(mode, action)
        configured = getattr(self.templates_config, setting, None) if self.templates_config else None
        return configured or shipped_template_name(setting)
    
    def get_queue_stats(self) -> Dict[str, Any]:
        """
        Get notification queue statistics.
        
        Returns current queue metrics including queue size, success/failure rates,
        and rate limit information.
        
        Returns:
            Dict[str, Any]: Queue statistics including:
                - current_queue_size: Number of notifications currently queued
                - total_queued: Total notifications added to queue
                - total_sent: Successfully sent notifications
                - total_failed: Permanently failed notifications
                - total_retried: Notifications that were retried
                - rate_limit_hits: Number of rate limit encounters
                - queue_utilization: Percentage of max queue size used
                - success_rate: Percentage of successfully sent notifications
        """
        stats = self.queue_stats.copy()
        
        # Calculate additional metrics
        stats['queue_utilization'] = (stats['current_queue_size'] / self.max_queue_size * 100) if self.max_queue_size > 0 else 0
        
        total_processed = stats['total_sent'] + stats['total_failed']
        if total_processed > 0:
            stats['success_rate'] = int(stats['total_sent'] / total_processed * 100)
        else:
            stats['success_rate'] = 100
        
        # Add configuration info
        stats['max_queue_size'] = self.max_queue_size
        stats['max_retries'] = self.max_retries
        
        return stats
    
    def get_template_performance_stats(self) -> Dict[str, Any]:
        """
        Get template rendering performance statistics.
        
        Returns performance metrics collected since service startup including
        average render time, cache effectiveness, and slowest templates.
        
        Returns:
            Dict[str, Any]: Performance statistics including:
                - render_count: Total number of template renders
                - avg_render_time_ms: Average template render time
                - cache_hit_rate: Percentage of renders served from cache
                - slowest_template: Name of slowest template
                - slowest_render_ms: Time of slowest render
        """
        stats = self.template_stats.copy()
        
        # Calculate average render time
        if stats['render_count'] > 0:
            stats['avg_render_time_ms'] = stats['total_render_time_ms'] / stats['render_count']
        else:
            stats['avg_render_time_ms'] = 0
        
        # Calculate cache hit rate
        total_requests = stats['cache_hits'] + stats['cache_misses']
        if total_requests > 0:
            stats['cache_hit_rate'] = (stats['cache_hits'] / total_requests) * 100
        else:
            stats['cache_hit_rate'] = 0
        
        # Remove internal tracking values from output
        del stats['total_render_time_ms']
        
        return stats

    async def send_notification(self, item: MediaItem, action: str, changes: Optional[List] = None, 
                                metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Send Discord notification for a media item.

        This is the main entry point for sending Discord notifications. It handles
        the entire notification pipeline: webhook routing, template rendering,
        rate limiting, and error handling.

        **Notification Pipeline:**
        1. Determine appropriate webhook URL based on media type
        2. Generate thumbnail URL for the media item
        3. Render Discord embed using Jinja2 templates
        4. Check rate limits for the target webhook
        5. Send webhook request with retry logic
        6. Update rate limiting state
        7. Return detailed result information

        Args:
            item (MediaItem): Media item to create notification for
            action (str): Action that triggered the notification (added, updated, etc.)
            changes (Optional[List]): List of changes for upgraded items
            metadata (Optional[Dict[str, Any]]): External metadata (OMDb, TMDb, TVDb) data

        Returns:
            Dict[str, Any]: Detailed result information including:
                - success (bool): Whether notification was sent successfully
                - webhook_url (str): Webhook URL used (for debugging)
                - message (str): Human-readable result message
                - error (str): Error details if notification failed

        Example:
            ```python
            # Send notification for newly added movie with metadata
            metadata = {"omdb": omdb_data, "tmdb": tmdb_data}
            result = await notifier.send_notification(movie_item, "added", metadata=metadata)

            if result["success"]:
                logger.info(f"Movie notification sent: {result['message']}")
            else:
                logger.error(f"Notification failed: {result['error']}")
            ```
        """
        webhook_key = webhook_url = None

        try:
            webhook_key, webhook_url = self._route(item.item_type, getattr(item, "library_id", None))
            if webhook_key == NO_ANNOUNCEMENTS:
                self.logger.info(f"Not announcing {item.name}: its library, {item.library_name}, is set to not announce")
                return {"success": False, "skipped": True, "error": "Its library is set to not announce",
                        "webhook_url": None, "webhook_name": None}
            if not webhook_url:
                self.logger.warning(f"No webhook configured for media type: {item.item_type}")
                return {
                    "success": False,
                    "error": f"No webhook configured for media type: {item.item_type}",
                    "webhook_url": None,
                    "webhook_name": None
                }

            await self.refresh_server_icon()
            thumbnail_url = await self._thumbnail_for(item)
            mode, delay_seconds, max_items = self._grouping(webhook_key)

            if mode != "none" and action in GROUPABLE_ACTIONS:
                pending = PendingNotification(action, item, list(changes or []), metadata, thumbnail_url)
                batch_size = await self._add_to_batch(webhook_url, mode, delay_seconds, max_items, pending)
                return {
                    "success": True,
                    "queued": True,
                    "batched": True,
                    "batch_size": batch_size,
                    "message": f"Notification for {item.name} added to its {mode} group",
                    "webhook_url": webhook_url,
                    "webhook_name": webhook_key
                }

            embed_data = await self.render_embed(item, action, thumbnail_url, changes, metadata)
            result = await self._deliver(webhook_url, embed_data, item.name)
            result["webhook_name"] = webhook_key
            return result

        except Exception as e:
            self.logger.error(f"Error sending Discord notification: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "webhook_url": webhook_url,
                "webhook_name": webhook_key
            }

    async def refresh_server_icon(self) -> None:
        """Reads the server's own icon for footers again once the last reading is SERVER_ICON_REFRESH_SECONDS old: the
        touch icon its web client's manifest.json names, read through the address Jellynouncer reaches the server at
        and handed out at the public address. With a public address Discord cannot reach, or a manifest naming no
        icon, footers show Jellyfin's icon; a manifest that cannot be read keeps the last reading and is read again
        for the next post, so the first post after the server comes back shows its icon."""
        manager = self.thumbnail_manager
        if manager is None or self.session is None or time.time() - self.server_icon_read_at < SERVER_ICON_REFRESH_SECONDS:
            return
        if not discord_can_reach(manager.public_url):
            self.server_icon, self.server_icon_read_at = None, time.time()
            return
        try:
            async with self.session.get(f"{manager.base_url}/web/manifest.json",
                                        timeout=aiohttp.ClientTimeout(total=10)) as response:
                if response.status != 200:
                    self.logger.debug(f"The server's web client manifest answered {response.status}")
                    return
                manifest = await response.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
            self.logger.debug(f"Could not read the server's web client manifest: {error}")
            return
        path = manifest_icon(manifest)
        self.server_icon = urljoin(f"{manager.public_url}/web/", path) if path else None
        self.server_icon_read_at = time.time()

    async def _thumbnail_for(self, item: MediaItem) -> Optional[str]:
        """The best available image URL for an item; an episode without its own images uses its series' images."""
        primary_tag = getattr(item, 'primary_image_tag', None)
        backdrop_tag = getattr(item, 'backdrop_image_tag', None)
        logo_tag = getattr(item, 'logo_image_tag', None)
        image_item_id = item.item_id
        if item.item_type == 'Episode':
            if not primary_tag and getattr(item, 'series_primary_image_tag', None):
                primary_tag = item.series_primary_image_tag
                image_item_id = getattr(item, 'series_id', None) or item.item_id
            backdrop_tag = backdrop_tag or getattr(item, 'parent_backdrop_image_tag', None)
            logo_tag = logo_tag or getattr(item, 'parent_logo_image_tag', None)
        return await self.thumbnail_manager.get_thumbnail_url(
            item_id=image_item_id,
            media_type=item.item_type,
            primary_image_tag=primary_tag,
            backdrop_image_tag=backdrop_tag,
            logo_image_tag=logo_tag
        )

    async def _deliver(self, webhook_url: str, embed_data: Dict[str, Any], label: str) -> Dict[str, Any]:
        """Sends a rendered notification, queueing it while the webhook is rate limited."""
        webhook_data = {
            "embeds": embed_data.get("embeds", [embed_data]) if isinstance(embed_data, dict) else [],
            "username": "Jellynouncer"
        }

        return await self._send_or_queue(webhook_url, webhook_data, label)

    async def _send_or_queue(self, webhook_url: str, body: Dict[str, Any], label: str) -> Dict[str, Any]:
        """Sends a webhook body, cut to Discord's size limits, with the pictures Discord cannot reach uploaded and
        without the links it refuses, now; or queues it, with its uploads, while the webhook is rate limited or after
        Discord asks to wait or fails for a reason that may pass; a request Discord refuses for good fails."""
        body, uploads = self._uploads_for(fit_discord_limits(body))
        body, dropped_hosts = without_unusable_addresses(body)
        self._report_unusable_hosts(dropped_hosts, label)
        if not await self.is_rate_limited(webhook_url):
            outcome = await self.send_webhook(webhook_url, body, uploads)
            if outcome == SENT:
                self.logger.info(f"Discord notification sent for {label}")
                return {"success": True, "message": f"Notification sent for {label}", "webhook_url": webhook_url}
            if outcome == FAILED:
                return {"success": False, "error": "Webhook request failed", "webhook_url": webhook_url}
            if outcome == RETRY:
                return self._enqueue(webhook_url, body, label, retry_count=1,
                                     not_before=time.time() + self.retry_delay, uploads=uploads)
        return self._enqueue(webhook_url, body, label, uploads=uploads)

    def _uploads_for(self, body: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
        """A copy of a webhook body whose pictures Discord cannot reach name uploads instead, and those uploads: for
        each, the name the body gives it and the address Jellynouncer fetches it from when the post is sent. Discord
        shows a picture only from an address it reaches itself, so one only the local network reaches goes with the
        post."""
        body = copy.deepcopy(body)
        uploads: List[Dict[str, str]] = []
        for index, embed in enumerate(body.get("embeds") or []):
            for part in PICTURE_PARTS:
                picture = embed.get(part) if isinstance(embed, dict) else None
                address = picture.get("url") if isinstance(picture, dict) else None
                scheme, _ = address_parts(address)
                if scheme not in ("http", "https") or discord_can_reach(address):
                    continue
                name = f"{part}-{index}"
                uploads.append({"name": name, "source": self._fetch_address(address)})
                picture["url"] = ATTACHMENT + name
        return body, uploads

    def _fetch_address(self, address: str) -> str:
        """Where Jellynouncer fetches a picture from: a picture on the public address from the same path on the
        server address, which Jellynouncer reaches; any other where it is."""
        manager = self.thumbnail_manager
        if manager and manager.public_url != manager.base_url and address.startswith(manager.public_url + "/"):
            return manager.base_url + address[len(manager.public_url):]
        return address

    async def _fetch_uploads(self, data: Dict[str, Any], uploads: Sequence[Dict[str, str]]
                             ) -> Tuple[Dict[str, Any], List[Tuple[str, bytes, str]]]:
        """A copy of a webhook body naming each fetched upload by its file name, and the files, each as (name, bytes,
        content type). A picture that cannot be fetched leaves the body, so the post goes out without it."""
        data = copy.deepcopy(data)
        files: List[Tuple[str, bytes, str]] = []
        for upload in uploads:
            picture = await self._fetch_picture(upload["source"])
            file_name = upload["name"] + PICTURE_EXTENSIONS.get(picture[1], ".jpg") if picture else None
            for embed in data.get("embeds") or []:
                for part in PICTURE_PARTS:
                    holder = embed.get(part) if isinstance(embed, dict) else None
                    if not isinstance(holder, dict) or holder.get("url") != ATTACHMENT + upload["name"]:
                        continue
                    if file_name:
                        holder["url"] = ATTACHMENT + file_name
                    else:
                        del embed[part]
            if picture:
                files.append((file_name, picture[0], picture[1]))
        return data, files

    async def _fetch_picture(self, address: str) -> Optional[Tuple[bytes, str]]:
        """A picture's bytes, read to the end of the answer as they arrive, and its content type, fetched for upload;
        None, with a warning, for an answer that is not a picture, a picture over MAX_UPLOAD_BYTES, whose reading
        stops there, or a request that fails."""
        try:
            async with self.session.get(address, timeout=aiohttp.ClientTimeout(total=20)) as response:
                content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
                if response.status != 200 or not content_type.startswith("image/"):
                    self.logger.warning(f"A picture for upload could not be fetched: its server answered "
                                        f"{response.status} with {content_type or 'no content type'}")
                    return None
                content = bytearray()
                async for piece in response.content.iter_any():
                    content += piece
                    if len(content) > MAX_UPLOAD_BYTES:
                        self.logger.warning(f"A picture for upload is over {MAX_UPLOAD_BYTES // 1048576} MB and is "
                                            "left out")
                        return None
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            self.logger.warning(f"A picture for upload could not be fetched: {error}")
            return None
        return bytes(content), content_type

    def _report_unusable_hosts(self, hosts: List[str], label: str) -> None:
        """Warns about each host name whose links and pictures a post went out without, the first time only."""
        for host in dict.fromkeys(hosts):
            if host in self.reported_hosts:
                continue
            self.reported_hosts.add(host)
            if host:
                self.logger.warning(
                    f"The post for {label} went out without its links at {host}: Discord refuses a post over a host "
                    f"name without a dot. Set jellyfin.public_url (JELLYFIN_PUBLIC_URL) to the address people open "
                    f"Jellyfin at to include them; later posts are not reported again")
            else:
                self.logger.warning(
                    f"The post for {label} went out without a link or picture that is not a full address, which "
                    f"Discord refuses a post over; check the template that gives it")

    def _enqueue(self, webhook_url: str, body: Dict[str, Any], label: str, retry_count: int = 0,
                 not_before: float = 0.0, uploads: Sequence[Dict[str, str]] = ()) -> Dict[str, Any]:
        """Queues a webhook body, with the pictures it uploads, for the queue processor, or drops it, counted, when
        the queue is full."""
        if self.notification_queue.full():
            self.logger.error(f"Notification queue is full ({self.max_queue_size} items), dropping notification for {label}")
            self.queue_stats['total_failed'] += 1
            return {"success": False, "error": "Queue full", "webhook_url": webhook_url}
        self.notification_queue.put_nowait({
            'webhook_url': webhook_url,
            'data': body,
            'uploads': list(uploads),
            'item_name': label,
            'retry_count': retry_count,
            'not_before': not_before,
            'queued_at': time.time()
        })
        self.queue_stats['total_queued'] += 1
        self.queue_stats['current_queue_size'] = self.notification_queue.qsize()
        self.logger.info(f"Queued notification for {label} until Discord takes it (queue size: {self.notification_queue.qsize()})")
        return {
            "success": True,
            "queued": True,
            "message": "Notification queued until Discord takes it",
            "queue_size": self.notification_queue.qsize(),
            "webhook_url": webhook_url
        }

    def _requeue(self, notification: Dict[str, Any]) -> None:
        """Puts a notification back for the queue processor without waiting: when producers have filled the queue
        it is dropped, counted, rather than blocking the processor on its own queue."""
        try:
            self.notification_queue.put_nowait(notification)
        except asyncio.QueueFull:
            self.queue_stats['total_failed'] += 1
            self.logger.error(f"Notification queue is full, dropped the notification for "
                              f"{notification.get('item_name', 'Unknown')}")

    async def _add_to_batch(self, webhook_url: str, mode: str, delay_seconds: float, max_items: int,
                            pending: PendingNotification) -> int:
        """Adds a notification to its batch, starting the batch's delay timer when it is the first one, and
        sends the batch at once when it reaches max_items. Returns the batch size after adding."""
        key = (webhook_url, mode) + batch_key(mode, pending.action, pending.item.item_type)
        batch = self._batches.get(key)
        if batch is None:
            batch = {"entries": [], "timer": None}
            self._batches[key] = batch
            timer = asyncio.create_task(self._flush_after(key, delay_seconds))
            self._batch_timers.add(timer)
            timer.add_done_callback(self._batch_timers.discard)
            batch["timer"] = timer
        batch["entries"].append(pending)
        size = len(batch["entries"])
        if size >= max_items:
            await self._flush_batch(key)
        return size

    async def _flush_after(self, key: Tuple, delay_seconds: float) -> None:
        await asyncio.sleep(delay_seconds)
        try:
            await self._flush_batch(key)
        except Exception as e:
            self.logger.error(f"Failed to send a grouped notification: {e}", exc_info=True)

    async def _flush_batch(self, key: Tuple) -> None:
        """Sends one batch: a single item with its individual template, several with the grouped template of
        the webhook's mode, in as many posts as Discord's limits need, and each item individually if the grouped
        template cannot render."""
        batch = self._batches.pop(key, None)
        if batch is None:
            return
        timer = batch["timer"]
        if timer is not None and timer is not asyncio.current_task():
            timer.cancel()
        webhook_url, mode = key[0], key[1]
        entries: List[PendingNotification] = batch["entries"]

        if len(entries) > 1:
            posts = self.grouped_posts(mode, entries)
            if posts is not None:
                for part, embed_data in enumerate(posts, 1):
                    await self._deliver(webhook_url, embed_data, f"{len(entries)} grouped items, post {part} of {len(posts)}")
                return
            self.logger.warning(f"Grouped template failed; sending {len(entries)} notifications individually")

        for entry in entries:
            embed_data = await self.render_embed(entry.item, entry.action, entry.thumbnail_url, entry.changes, entry.metadata)
            await self._deliver(webhook_url, embed_data, entry.item.name)

    async def flush_all_batches(self) -> None:
        """Sends every batch now, without waiting for its delay, and returns once every delay timer has ended."""
        for key in list(self._batches):
            await self._flush_batch(key)
        timers = [timer for timer in self._batch_timers if timer is not asyncio.current_task()]
        if timers:
            await asyncio.wait(timers)

    def pending_batch_counts(self) -> Dict[str, int]:
        """Numbers of new and upgraded items waiting in batches."""
        counts = {"new_items": 0, "upgraded_items": 0}
        for batch in self._batches.values():
            for entry in batch["entries"]:
                counts["new_items" if entry.action == "new_item" else "upgraded_items"] += 1
        return counts

    async def send_server_status(self, template_data: Dict[str, Any]) -> bool:
        """
        Send server status notification using the template.

        This method sends server online/offline status notifications to Discord
        using the server_status.j2 template. It reuses the existing notification
        infrastructure for consistency.

        Args:
            template_data: Data for the server_status.j2 template including:
                - is_online: Boolean for server connectivity
                - jellyfin_url: Server URL
                - timestamp: ISO timestamp
                - health_data: Optional health check data
                - server_info: Optional server details
                - error_details: Optional error information

        Returns:
            bool: True if notification sent successfully
        """
        try:
            # Check if template exists
            template_name = "server_status.j2"

            if not self.jinja_env:
                self.logger.error("Template environment not initialized")
                return False

            # Render the template
            try:
                await self.refresh_server_icon()
                template = self.jinja_env.get_template(template_name)
                rendered = template.render({"jellyfin_icon_url": JELLYFIN_ICON_URL,
                                            "server_icon_url": self.server_icon or JELLYFIN_ICON_URL, **template_data})
                embed_data = json.loads(rendered)
            except TemplateNotFound:
                self.logger.error(f"Server status template not found: {template_name}")
                return False
            except Exception as e:
                self.logger.error(f"Error rendering server status template: {e}")
                return False

            # Get the default webhook for server status notifications
            # Server status should always go to the default/general webhook
            webhook_url = None

            # Check for default webhook in the configuration
            default_webhook_config = self.config.webhooks.get("default")
            if (default_webhook_config and
                    default_webhook_config.enabled and
                    default_webhook_config.url):
                webhook_url = default_webhook_config.url

            if not webhook_url:
                self.logger.error("No default webhook configured for server status notification")
                return False

            # Sent now, or queued while the webhook is rate limited or Discord asks to wait
            status_type = "online" if template_data.get("is_online") else "offline"
            result = await self._send_or_queue(webhook_url, embed_data, f"server status ({status_type})")
            if not result["success"]:
                self.logger.error("Failed to send server status notification to Discord")
            return result["success"]

        except Exception as e:
            self.logger.error(f"Error sending server status notification: {e}", exc_info=True)
            return False

    def _get_notification_color(self, action: str, changes: Optional[List] = None) -> int:
        """The embed color of a notification: notifications.colors for its kind, a color the configuration leaves out
        taking its DEFAULT_COLORS value. An upgrade takes the color of its first change that has one of its own, and
        resolution_upgrade when none has; a deletion takes deleted_item; any other notification takes the default
        new_item green."""
        colors = {**DEFAULT_COLORS, **(getattr(self.notifications_config, "colors", None) or {})}
        if action == "new_item":
            return colors["new_item"]
        if action == "deleted_item":
            return colors["deleted_item"]
        if action == "upgraded_item":
            for change in changes or []:
                key = UPGRADE_COLOR_KEYS.get(change.get('type', ''))
                if key:
                    return colors[key]
            return colors["resolution_upgrade"]
        return DEFAULT_COLORS["new_item"]

    def _log_json_error_context(self, rendered: str, position: int, line_no: int, col_no: int) -> None:
        """
        Log detailed context around a JSON parsing error.
        
        Args:
            rendered: The rendered template string
            position: Character position of the error
            line_no: Line number of the error
            col_no: Column number of the error
        """
        lines = rendered.splitlines()
        
        self.logger.error("📍 JSON Error Context:")
        
        # Show 3 lines before and after the error
        start_line = max(0, line_no - 4)
        end_line = min(len(lines), line_no + 3)
        
        for i in range(start_line, end_line):
            line_num = i + 1
            if line_num == line_no:
                # This is the error line
                self.logger.error(f"  >>> Line {line_num:3d}: {lines[i]}")
                # Add a pointer to the error column
                pointer = " " * (col_no + 13) + "^" + " ERROR HERE"
                self.logger.error(pointer)
            else:
                self.logger.error(f"      Line {line_num:3d}: {lines[i]}")
        
        # Try to identify the specific issue
        if 0 < position < len(rendered):
            char_at_error = rendered[position]
            self.logger.error(f"  - Character at error position: {repr(char_at_error)}")
            
            # Common JSON issues
            if char_at_error == "'":
                self.logger.error("  ⚠️  Possible issue: Single quotes used instead of double quotes")
            elif char_at_error == "\n":
                self.logger.error("  ⚠️  Possible issue: Unescaped newline in string value")
            elif char_at_error == "\\":
                self.logger.error("  ⚠️  Possible issue: Incorrectly escaped backslash")
            elif char_at_error == ",":
                self.logger.error("  ⚠️  Possible issue: Trailing comma or missing value")
            elif char_at_error == "}":
                self.logger.error("  ⚠️  Possible issue: Missing comma before closing brace")
    
    def _log_template_rendering_debug(self, template_name: str,
                                      template_vars: Dict[str, Any], rendered_output: str) -> None:
        """
        Debug logging for template rendering process.
        """
        self.logger.debug("=" * 60)
        self.logger.debug(f"🎨 TEMPLATE RENDERING DEBUG - {template_name}")
        self.logger.debug("=" * 60)

        # Log template variables (excluding sensitive data)
        self.logger.debug("📋 TEMPLATE VARIABLES:")
        for key, value in template_vars.items():
            if key in ['api_key']:  # Mask sensitive values
                self.logger.debug(f"  {key}: ***MASKED***")
            else:
                value_str = repr(value)
                if len(value_str) > 200:
                    value_str = value_str[:200] + "...TRUNCATED"
                self.logger.debug(f"  {key}: {value_str}")

        # Log rendered output
        self.logger.debug("\n📄 RENDERED TEMPLATE OUTPUT:")
        self.logger.debug(rendered_output)

        # Validate JSON structure
        self.logger.debug("\n✅ JSON VALIDATION:")
        try:
            parsed = json.loads(rendered_output)
            self.logger.debug("✅ Template output is valid JSON")
            self.logger.debug(f"  - Type: {type(parsed).__name__}")
            if isinstance(parsed, dict):
                self.logger.debug(f"  - Keys: {list(parsed.keys())}")
        except json.JSONDecodeError as e:
            self.logger.error(f"❌ Template output is invalid JSON: {e}")
            self.logger.error(f"  - Error at position: {e.pos}")

            # Show context around the error
            if hasattr(e, 'pos') and e.pos:
                start = max(0, e.pos - 50)
                end = min(len(rendered_output), e.pos + 50)
                context = rendered_output[start:end]
                self.logger.error(f"  - Context: ...{context}...")

        self.logger.debug("=" * 60)

    async def render_embed(self, item: MediaItem, action: str, thumbnail_url: Optional[str],
                           changes: Optional[List] = None, metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Render Discord embed using Jinja2 templates.

        This method takes a media item and renders it into a rich Discord embed
        using the configured Jinja2 templates. It handles template selection based
        on the configured templates and grouping modes, variable preparation, and
        error recovery.

        **Template Selection Logic:**
        Templates are selected based on action type and grouping configuration:
        1. Check if grouping is enabled in webhook configuration
        2. Select appropriate template from TemplatesConfig based on:
           - Action type (new_item vs upgraded_item)
           - Grouping mode (individual, by_event, by_type, or grouped)
        3. Fall back to individual templates if grouping templates fail
        4. Use basic embed as final fallback

        **Supported Actions:**
        - "new_item": Uses new_item_template or grouped variants
        - "upgraded_item": Uses upgraded_item_template or grouped variants
        - "deleted_item": Uses deleted_item_template, with deleted_file: the removed file as
          notifications.deletion_file shows it

        **Grouping Mode Support:**
        - Individual: Uses new_item_template or upgraded_item_template
        - by_event: Uses new_items_by_event_template or upgraded_items_by_event_template
        - by_type: Uses new_items_by_type_template or upgraded_items_by_type_template
        - grouped: Uses new_items_grouped_template or upgraded_items_grouped_template

        Args:
            item (MediaItem): Media item to render
            action (str): Action that triggered the notification ("new_item", "upgraded_item" or "deleted_item")
            thumbnail_url (Optional[str]): Thumbnail URL for the embed image
            changes (Optional[List]): List of changes for upgraded items
            metadata (Optional[Dict[str, Any]]): External metadata (OMDb, TMDb, TVDb) data

        Returns:
            Dict[str, Any]: Discord embed data structure

        Raises:
            None: All exceptions are caught and logged, with fallback to basic embed

        Example:
            ```python
            metadata = {"omdb": omdb_data, "tmdb": tmdb_data}
            embed = await notifier.render_embed(movie_item, "new_item", thumbnail_url, metadata=metadata)
            # Returns Discord embed structure ready for webhook
            ```
        """
        shown = set()
        template_vars = self._common_template_variables(action, changes, thumbnail_url)
        template_vars["item"] = self._item_template_dict(item, metadata, shown)
        template_vars["credits"] = lambda: credit_line(shown)
        template_vars["tvdb_attribution_needed"] = bool(getattr(item, 'has_tvdb_metadata', False))
        if action == "deleted_item":
            shows = self.notifications_config.deletion_file if self.notifications_config else "name"
            template_vars["deleted_file"] = deleted_file(item.file_path, shows)

        setting = template_setting("none", action)
        for template_name in dict.fromkeys([self._template_name("none", action), shipped_template_name(setting)]):
            shown.clear()
            embed_data = self._render_template(template_name, template_vars)
            if embed_data is not None:
                return embed_data

        # Fallback to basic embed if all templates fail
        self.logger.warning(f"All templates failed, using basic embed for {item.name}")

        # Create appropriate title based on action and item type
        if action == "upgraded_item":
            title_prefix = "📈 Upgraded"
        elif action == "deleted_item":
            title_prefix = "🗑️ Removed"
        else:
            title_prefix = "✨ New"

        # Add emoji based on item type
        if item.item_type == "Episode":
            emoji = "📺"
            if hasattr(item, 'series_name') and item.series_name:
                title = f"{emoji} {title_prefix} Episode: {item.series_name}"
                description = f"S{item.season_number or 0:02d}E{item.episode_number or 0:02d} • {item.name}"
            else:
                title = f"{emoji} {title_prefix} Episode"
                description = item.name
        elif item.item_type == "Movie":
            emoji = "🎬"
            title = f"{emoji} {title_prefix} Movie"
            description = item.name
            if hasattr(item, 'year') and item.year:
                description += f" ({item.year})"
        elif item.item_type in ["Audio", "MusicAlbum"]:
            emoji = "🎵"
            title = f"{emoji} {title_prefix} Music"
            description = item.name
            if hasattr(item, 'album_artist') and item.album_artist:
                description += f" by {item.album_artist}"
        else:
            emoji = "📁"
            title = f"{emoji} {title_prefix} {item.item_type}"
            description = item.name

        embed = {
            "title": title,
            "description": description,
            "color": self._get_notification_color(action, changes),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "footer": {
                "text": f"{item.server_name or 'Jellyfin'} • {datetime.now(timezone.utc).strftime('%Y-%m-%d')}"
            }
        }
        if thumbnail_url:
            embed["image"] = {"url": thumbnail_url}
        return {"embeds": [embed]}

    def _item_template_dict(self, item: MediaItem, metadata: Optional[Dict[str, Any]],
                            shown: Optional[Set[str]] = None) -> Dict[str, Any]:
        """The item as templates see it: asdict(item), its resolution named per notifications.resolution_names, its
        rating_links (each rating with a link to its page, as every template shows them), and the omdb, tmdb, tvdb and
        ratings metadata. With shown, reading a service's value while the post renders adds the service to shown, for
        the footer's credits()."""
        item_dict = asdict(item)
        names = self.notifications_config.resolution_names if self.notifications_config else "jellyfin"
        item_dict["resolution"] = resolution_name(item.video_width, item.video_height, item.video_interlaced, names)
        item_dict["rating_links"] = rating_links(item, metadata)
        for key in ("omdb", "tmdb", "tvdb"):
            data = (metadata or {}).get(key)
            if data:
                item_dict[key] = data.to_dict() if hasattr(data, 'to_dict') else data
        if metadata and metadata.get("ratings"):
            item_dict["ratings"] = metadata["ratings"]
        return track_sources(item_dict, shown) if shown is not None else item_dict

    def _common_template_variables(self, action: str, changes: Optional[List], thumbnail_url: Optional[str]) -> Dict[str, Any]:
        """The variables every notification template receives besides the item or the batch. jellyfin_url and
        server_url are the address people open Jellyfin at, for the links and pictures a notification carries;
        server_icon_url is the server's own icon for footers (Jellyfin's when the server shows none Discord can
        reach), and jellyfin_icon_url is Jellyfin's."""
        base_url = self.thumbnail_manager.public_url if self.thumbnail_manager else ""
        return {
            "action": action,
            "thumbnail_url": thumbnail_url,
            "changes": changes or [],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "timestamp_unix": int(time.time()),
            "server_url": base_url,
            "jellyfin_url": base_url,
            "jellyfin_icon_url": JELLYFIN_ICON_URL,
            "server_icon_url": self.server_icon or JELLYFIN_ICON_URL,
            "color": self._get_notification_color(action, changes),
            "image_quality": 90,
            "image_max_width": 500,
            "image_max_height": 400,
            "tvdb_attribution_needed": False,
        }

    def render_group(self, mode: str, action: str, entries: List[PendingNotification], part: int = 1,
                     parts: int = 1) -> Optional[Dict[str, Any]]:
        """Renders a batch with the grouped template for the mode and action (configured, then shipped), as post part
        of parts (the template's post_number and post_count); None when neither renders."""
        first = entries[0]
        shown = set()
        variables = self._common_template_variables(action, first.changes, first.thumbnail_url)
        variables["item"] = self._item_template_dict(first.item, first.metadata, shown)
        variables.update(group_variables(
            (entry.action, self._item_template_dict(entry.item, entry.metadata, shown), entry.changes)
            for entry in entries
        ))
        variables.update(post_number=part, post_count=parts, credits=lambda: credit_line(shown))
        setting = template_setting(mode, action)
        for template_name in dict.fromkeys([self._template_name(mode, action), shipped_template_name(setting)]):
            shown.clear()
            embed_data = self._render_template(template_name, variables)
            if embed_data is not None:
                return embed_data
        return None

    def grouped_posts(self, mode: str, entries: List[PendingNotification]) -> Optional[List[Dict[str, Any]]]:
        """The batch as grouped posts that each fit Discord's limits, in order: each post takes as many of the
        remaining entries as fit, the rest go on to the next, and each post is numbered when there is more than one.
        An entry too large for a post of its own is sent with its text cut to the limits. None when the grouped
        template does not render."""
        action = entries[0].action
        chunks, start = [], 0
        while start < len(entries):
            count = 1
            while start + count < len(entries):
                trial = self.render_group(mode, action, entries[start:start + count + 1], 1, 2)
                if trial is None:
                    return None
                if fit_problems(trial):
                    break
                count += 1
            chunks.append(entries[start:start + count])
            start += count
        posts = []
        for part, chunk in enumerate(chunks, 1):
            post = self.render_group(mode, action, chunk, part, len(chunks))
            if post is None:
                return None
            problems = fit_problems(post)
            if problems:
                self.logger.warning(f"A grouped post is over Discord's limits on its own ({'; '.join(problems)}); "
                                    f"its text is cut to fit")
                post = clamped(post)
            posts.append(post)
        return posts

    def _render_template(self, template_name: str, template_vars: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Renders one template to the Discord payload it describes; None, with the reason logged, when the
        template is missing, does not compile, raises, or does not produce JSON."""
        rendered = None
        try:
            render_start = time.perf_counter()
            rendered = self.jinja_env.get_template(template_name).render(**template_vars)
            render_time_ms = (time.perf_counter() - render_start) * 1000

            self.template_stats['render_count'] += 1
            self.template_stats['total_render_time_ms'] += render_time_ms
            if render_time_ms > self.template_stats['slowest_render_ms']:
                self.template_stats['slowest_render_ms'] = render_time_ms
                self.template_stats['slowest_template'] = template_name
            self.logger.debug(f"Template {template_name} rendered in {render_time_ms:.2f}ms")

            self._log_template_rendering_debug(template_name, template_vars, rendered)
            return json.loads(rendered)

        except TemplateNotFound:
            self.logger.error(f"Template not found: {template_name}")
        except TemplateSyntaxError as e:
            self.logger.error(f"Template syntax error in {template_name} line {e.lineno}: {e.message}")
        except json.JSONDecodeError as e:
            self.logger.error(f"Template {template_name} produced invalid JSON: {e.msg} "
                              f"(line {e.lineno}, column {e.colno})")
            if rendered:
                self._log_json_error_context(rendered, e.pos, e.lineno, e.colno)
        except Exception as e:
            self.logger.error(f"Error rendering template {template_name}: {type(e).__name__}: {e}", exc_info=True)
        return None

    def _make_serializable(self, obj):
        """
        Convert objects to JSON-serializable format.
        
        Handles common non-serializable types like dataclasses, datetime objects, etc.
        """
        import dataclasses
        from datetime import datetime, date
        
        if dataclasses.is_dataclass(obj):
            return dataclasses.asdict(obj)
        elif isinstance(obj, (datetime, date)):
            return obj.isoformat()
        elif isinstance(obj, dict):
            return {k: self._make_serializable(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._make_serializable(item) for item in obj]
        elif isinstance(obj, tuple):
            return tuple(self._make_serializable(item) for item in obj)
        elif hasattr(obj, '__dict__'):
            return self._make_serializable(obj.__dict__)
        else:
            return obj
    
    def _log_discord_payload_debug(self, webhook_url: str, payload: Dict[str, Any],
                                   item_name: str = "Unknown") -> None:
        """
        Comprehensive debug logging for Discord webhook payloads.

        This function logs the complete webhook payload structure to help debug
        Discord API 400 errors by showing exactly what data is being sent.

        Args:
            webhook_url: Discord webhook URL (will be masked for security)
            payload: Complete webhook payload being sent to Discord
            item_name: Name of the media item for context
        """
        self.logger.debug("=" * 80)
        self.logger.debug(f"🚀 DISCORD WEBHOOK DEBUG - {item_name}")
        self.logger.debug("=" * 80)

        # Mask webhook URL for security
        masked_url = webhook_url[:50] + "***" if len(webhook_url) > 50 else webhook_url
        self.logger.debug(f"📡 Webhook URL: {masked_url}")
        self.logger.debug(f"⏰ Timestamp: {datetime.now(timezone.utc).isoformat()}")

        # Log payload structure overview
        self.logger.debug("\n📋 PAYLOAD STRUCTURE OVERVIEW:")
        self.logger.debug(f"  - Type: {type(payload).__name__}")
        self.logger.debug(f"  - Top-level keys: {list(payload.keys()) if isinstance(payload, dict) else 'Not a dict'}")

        if isinstance(payload, dict):
            self.logger.debug(f"  - Has 'embeds': {'embeds' in payload}")
            self.logger.debug(f"  - Has 'username': {'username' in payload}")
            self.logger.debug(f"  - Has 'content': {'content' in payload}")

            if 'embeds' in payload:
                embeds = payload['embeds']
                self.logger.debug(f"  - Embeds type: {type(embeds).__name__}")
                self.logger.debug(f"  - Embeds count: {len(embeds) if isinstance(embeds, list) else 'Not a list'}")

        # Log complete JSON payload with pretty formatting
        self.logger.debug("\n📦 COMPLETE JSON PAYLOAD:")
        try:
            # Create a serializable copy of the payload
            serializable_payload = self._make_serializable(payload)
            formatted_json = json.dumps(serializable_payload, indent=2, ensure_ascii=False)
            self.logger.debug(formatted_json)
        except Exception as e:
            self.logger.error(f"❌ Failed to serialize payload to JSON: {e}")
            self.logger.debug(f"Raw payload: {payload}")
            # Try to at least show the structure
            try:
                self.logger.debug(f"Payload structure: {repr(payload)[:1000]}")
            except (TypeError, ValueError, AttributeError):
                self.logger.debug("Could not even repr() the payload")

        # Detailed embed analysis if embeds exist
        if isinstance(payload, dict) and 'embeds' in payload and isinstance(payload['embeds'], list):
            self.logger.debug("\n🔍 DETAILED EMBED ANALYSIS:")

            for i, embed in enumerate(payload['embeds']):
                self.logger.debug(f"\n  📄 EMBED {i}:")
                self.logger.debug(f"    - Type: {type(embed).__name__}")

                if isinstance(embed, dict):
                    self.logger.debug(f"    - Keys: {list(embed.keys())}")

                    # Check required and important fields
                    important_fields = ['title', 'description', 'color', 'fields', 'footer', 'timestamp']
                    for field in important_fields:
                        if field in embed:
                            value = embed[field]
                            self.logger.debug(
                                f"    - {field}: {type(value).__name__} = {repr(value)[:100]}{'...' if len(repr(value)) > 100 else ''}")
                        else:
                            self.logger.debug(f"    - {field}: ❌ MISSING")

                    # Detailed fields analysis
                    if 'fields' in embed and isinstance(embed['fields'], list):
                        self.logger.debug(f"\n    🏷️  FIELDS ANALYSIS ({len(embed['fields'])} fields):")

                        for j, field in enumerate(embed['fields']):
                            self.logger.debug(f"      Field {j}:")
                            self.logger.debug(f"        - Type: {type(field).__name__}")

                            if isinstance(field, dict):
                                self.logger.debug(f"        - Keys: {list(field.keys())}")

                                # Check required field properties
                                if 'name' in field:
                                    name_value = field['name']
                                    self.logger.debug(
                                        f"        - name: {type(name_value).__name__} = {repr(name_value)}")
                                    if not isinstance(name_value, str) or not name_value.strip():
                                        self.logger.error(f"        - ❌ INVALID NAME: Must be non-empty string")
                                else:
                                    self.logger.error(f"        - ❌ MISSING 'name' property")

                                if 'value' in field:
                                    value_value = field['value']
                                    self.logger.debug(
                                        f"        - value: {type(value_value).__name__} = {repr(value_value)[:100]}{'...' if len(repr(value_value)) > 100 else ''}")
                                    if not isinstance(value_value, str) or not value_value.strip():
                                        self.logger.error(f"        - ❌ INVALID VALUE: Must be non-empty string")
                                else:
                                    self.logger.error(f"        - ❌ MISSING 'value' property")

                                if 'inline' in field:
                                    inline_value = field['inline']
                                    self.logger.debug(
                                        f"        - inline: {type(inline_value).__name__} = {repr(inline_value)}")
                                    if not isinstance(inline_value, bool):
                                        self.logger.error(f"        - ❌ INVALID INLINE: Must be boolean")
                            else:
                                self.logger.error(f"        - ❌ FIELD IS NOT A DICT: {type(field).__name__}")

                    # Check embed limits
                    if 'title' in embed and isinstance(embed['title'], str):
                        if len(embed['title']) > 256:
                            self.logger.error(f"    - ❌ TITLE TOO LONG: {len(embed['title'])} chars (max 256)")

                    if 'description' in embed and isinstance(embed['description'], str):
                        if len(embed['description']) > 4096:
                            self.logger.error(
                                f"    - ❌ DESCRIPTION TOO LONG: {len(embed['description'])} chars (max 4096)")

                    if 'color' in embed:
                        color_value = embed['color']
                        if not isinstance(color_value, int) or color_value < 0 or color_value > 16777215:
                            self.logger.error(f"    - ❌ INVALID COLOR: {color_value} (must be integer 0-16777215)")
                else:
                    self.logger.error(f"    - ❌ EMBED IS NOT A DICT: {type(embed).__name__}")

        # Final validation summary
        self.logger.debug("\n✅ VALIDATION SUMMARY:")
        validation_errors = []

        if 'embeds' not in payload and 'content' not in payload:
            validation_errors.append("Payload missing both 'embeds' and 'content'")

        if 'embeds' in payload:
            if not isinstance(payload['embeds'], list):
                validation_errors.append("'embeds' is not a list")
            elif len(payload['embeds']) == 0:
                validation_errors.append("'embeds' array is empty")
            elif len(payload['embeds']) > 10:
                validation_errors.append(f"Too many embeds: {len(payload['embeds'])} (max 10)")

        if validation_errors:
            self.logger.error("❌ VALIDATION ERRORS FOUND:")
            for error in validation_errors:
                self.logger.error(f"  - {error}")
        else:
            self.logger.debug("✅ Basic payload structure appears valid")

        self.logger.debug("=" * 80)

    async def is_rate_limited(self, webhook_url: str) -> bool:
        """
        Check if webhook URL is currently rate limited.

        Discord has rate limits for webhooks (typically 30 requests per minute).
        This method tracks request timing and implements intelligent rate limiting
        to prevent hitting Discord's limits.

        Args:
            webhook_url (str): Webhook URL to check

        Returns:
            bool: True if rate limited, False if safe to send

        Example:
            ```python
            if await notifier.is_rate_limited(webhook_url):
                # Wait or queue the notification
                await asyncio.sleep(60)
            else:
                # Safe to send notification
                await send_webhook(webhook_url, data)
            ```
        """
        now = time.time()

        # Initialize rate limit tracking for this webhook if needed
        if webhook_url not in self.rate_limits:
            self.rate_limits[webhook_url] = {
                "requests": [],
                "blocked_until": 0
            }

        rate_limit_info = self.rate_limits[webhook_url]

        # Check if we're in a rate limit cooldown period
        if now < rate_limit_info["blocked_until"]:
            return True

        # Clean old requests (older than 1 minute)
        rate_limit_info["requests"] = [
            req_time for req_time in rate_limit_info["requests"]
            if now - req_time < 60
        ]

        # Check if we've exceeded the rate limit (30 requests per minute)
        if len(rate_limit_info["requests"]) >= 30:
            self.logger.warning(f"Rate limit reached for {webhook_label(webhook_url)}")
            return True

        return False

    def _forum_tag_ids(self, webhook_url: str) -> List[str]:
        """The forum tag ids configured for the webhook with this URL."""
        for webhook in self.config.webhooks.values():
            if webhook.url == webhook_url:
                return [tag_id for tag_id in webhook.forum_tag_ids if tag_id]
        return []

    async def send_webhook(self, webhook_url: str, data: Dict[str, Any],
                           uploads: Sequence[Dict[str, str]] = ()) -> str:
        """Sends a webhook body to Discord, first fetching the pictures it uploads, which the body names by each
        upload's name; a picture that cannot be fetched leaves the post. Returns SENT, RATE_LIMITED (the webhook is
        blocked until Discord's Retry-After), RETRY or FAILED."""
        if not self.session:
            self.logger.error("HTTP session not initialized")
            return FAILED
        files: List[Tuple[str, bytes, str]] = []
        if uploads:
            data, files = await self._fetch_uploads(data, uploads)
        return await self._post_webhook(webhook_url, data, files)

    async def _post_webhook(self, webhook_url: str, data: Dict[str, Any], files: Sequence[Tuple[str, bytes, str]]) -> str:
        """
        Send webhook request to Discord with comprehensive debug logging and error handling.

        This method handles the actual HTTP request to Discord's webhook API,
        including error handling, rate limit detection, retry logic, and detailed
        debug logging to help troubleshoot webhook issues.

        Args:
            webhook_url (str): Discord webhook URL
            data (Dict[str, Any]): Webhook payload data
            files: The pictures uploaded with the post, each as (name, bytes, content type)

        Returns:
            str: SENT, RATE_LIMITED (the webhook is blocked until Discord's Retry-After), RETRY or FAILED
        """
        if webhook_url in self.forum_webhooks:
            data = forum_post(data, self._forum_tag_ids(webhook_url))

        item_name = "Unknown"

        try:
            # Extract item name for logging context
            if 'embeds' in data and isinstance(data['embeds'], list) and len(data['embeds']) > 0:
                embed = data['embeds'][0]
                if isinstance(embed, dict) and 'description' in embed:
                    # Try to extract item name from description
                    desc = embed['description']
                    if isinstance(desc, str) and '**' in desc:
                        # Extract text between ** markers
                        parts = desc.split('**')
                        if len(parts) >= 3:
                            item_name = parts[1][:50]  # Limit length for logging
                # A post whose description names nothing in bold, such as a grouped one, goes by its title
                if item_name == "Unknown" and isinstance(embed, dict) and isinstance(embed.get('title'), str):
                    item_name = embed['title'][:50]

            # Payload debugging
            self._log_discord_payload_debug(webhook_url, data, item_name)

            self.logger.debug(f"Sending to Discord {webhook_label(webhook_url)}")

            async with self.session.post(webhook_url, **webhook_request(data, files)) as response:
                # Track this request for rate limiting
                now = time.time()
                if webhook_url not in self.rate_limits:
                    self.rate_limits[webhook_url] = {"requests": [], "blocked_until": 0}

                self.rate_limits[webhook_url]["requests"].append(now)

                # Enhanced response logging
                self.logger.debug(f"📥 Discord API Response:")
                self.logger.debug(f"  - Status Code: {response.status}")
                self.logger.debug(f"  - Status Text: {response.reason}")
                self.logger.debug(f"  - Content Type: {response.headers.get('Content-Type', 'Unknown')}")

                # Log response headers (excluding sensitive ones)
                self.logger.debug("  - Response Headers:")
                for header_name, header_value in response.headers.items():
                    if header_name.lower() not in ['set-cookie', 'authorization']:
                        self.logger.debug(f"    {header_name}: {header_value}")

                if response.status == 200 or response.status == 204:
                    self.logger.info(f"✅ Discord webhook sent successfully for: {item_name}")
                    self.logger.debug("✅ Webhook sent successfully")
                    return SENT
                elif response.status == 429:  # Rate limited
                    retry_seconds = retry_after_seconds(response.headers.get('Retry-After'))
                    self.rate_limits[webhook_url]["blocked_until"] = now + retry_seconds
                    self.logger.warning(
                        f"⏳ Discord rate limit hit for {item_name}, blocked for {retry_seconds:.1f} seconds")
                    return RATE_LIMITED
                else:
                    # Enhanced error response handling
                    error_text = await response.text()
                    if (response.status == 400 and webhook_url not in self.forum_webhooks
                            and discord_error_code(error_text) == FORUM_THREAD_REQUIRED):
                        self.forum_webhooks.add(webhook_url)
                        self.logger.info(f"{webhook_label(webhook_url)} posts to a forum channel; each announcement "
                                         "is sent as a post of its own")
                        return await self._post_webhook(webhook_url, data, files)
                    self.logger.error(f"❌ Discord webhook failed for {item_name}:")
                    self.logger.error(f"  - Status: {response.status} {response.reason}")
                    self.logger.error(f"  - Error Response: {error_text}")

                    # Try to parse error as JSON for better analysis
                    try:
                        error_json = json.loads(error_text)
                        self.logger.error(f"  - Parsed Error: {json.dumps(error_json, indent=2)}")

                        # Specific analysis for 400 errors
                        if response.status == 400 and isinstance(error_json, dict):
                            if 'embeds' in error_json:
                                self.logger.error(f"  - 🎯 EMBED ERROR DETECTED: {error_json['embeds']}")
                                if isinstance(error_json['embeds'], list):
                                    for i, embed_error in enumerate(error_json['embeds']):
                                        self.logger.error(f"    - Embed {i} error: {embed_error}")

                    except Exception as parse_error:
                        self.logger.debug(f"  - Could not parse error as JSON: {parse_error}")

                    return RETRY if response.status >= 500 else FAILED

        except asyncio.TimeoutError:
            self.logger.error(f"⏰ Webhook request timed out for: {item_name}")
            return RETRY
        except aiohttp.ClientError as e:
            self.logger.error(f"🌐 Webhook request failed for {item_name}: {e}")
            return RETRY
        except Exception as e:
            self.logger.error(f"💥 Unexpected error sending webhook for {item_name}: {e}", exc_info=True)
            return FAILED

    async def validate_all_templates(self) -> Dict[str, Any]:
        """
        Renders every template in the template directory with sample variables for its kind
        (template_samples.sample_context) and checks that the output is valid JSON.

        Returns:
            Dict with validation results for each template
        """
        import os
        from .template_samples import sample_context

        results = {}

        # Get all template files
        template_dir = self.template_dir
        if os.path.exists(template_dir):
            for filename in os.listdir(template_dir):
                if filename.endswith('.j2'):
                    try:
                        template = self.jinja_env.get_template(filename)
                        rendered = template.render(**sample_context(filename))
                        
                        # Try to parse as JSON
                        json.loads(rendered)
                        results[filename] = {
                            "status": "✅ Valid",
                            "error": None
                        }
                        
                    except TemplateSyntaxError as e:
                        results[filename] = {
                            "status": "❌ Template Syntax Error",
                            "error": str(e),
                            "line": getattr(e, 'lineno', None)
                        }
                    except json.JSONDecodeError as e:
                        results[filename] = {
                            "status": "❌ JSON Invalid",
                            "error": e.msg,
                            "line": e.lineno,
                            "column": e.colno
                        }
                    except Exception as e:
                        results[filename] = {
                            "status": "❌ Render Error",
                            "error": str(e)
                        }
        
        # Log summary
        self.logger.info("=" * 60)
        self.logger.info("📋 TEMPLATE VALIDATION RESULTS")
        self.logger.info("=" * 60)
        
        valid_count = sum(1 for r in results.values() if r["status"].startswith("✅"))
        total_count = len(results)
        
        for template_name, result in sorted(results.items()):
            if result["status"].startswith("✅"):
                self.logger.info(f"  {result['status']} {template_name}")
            else:
                self.logger.error(f"  {result['status']} {template_name}")
                if result.get("line"):
                    self.logger.error(f"      Line: {result['line']}")
                if result.get("column"):
                    self.logger.error(f"      Column: {result['column']}")
                self.logger.error(f"      Error: {result['error']}")
        
        self.logger.info("=" * 60)
        self.logger.info(f"Summary: {valid_count}/{total_count} templates valid")
        
        return results
    
    def get_webhook_status(self) -> Dict[str, Any]:
        """
        Get current status of Discord webhook configuration and rate limiting.

        This method provides diagnostic information about the Discord notifier's
        current state, including configured webhooks and rate limiting status.

        **Status Information Provided:**
        - Total number of enabled webhooks with valid URLs
        - Breakdown by webhook type (default, movies, tv, music)
        - Current rate limiting state for active webhooks
        - Service initialization status

        Returns:
            Dict[str, Any]: Status information including:
                - configured_webhooks: Count of enabled webhooks with URLs
                - webhook_types: Dictionary showing which webhook types are configured
                - rate_limits: Current rate limiting state count
                - session_initialized: Whether HTTP session is ready
                - templates_initialized: Whether Jinja2 templates are loaded

        Example:
            ```python
            status = notifier.get_webhook_status()
            logger.info(f"Configured webhooks: {status['configured_webhooks']}")
            logger.info(f"Available webhook types: {list(status['webhook_types'].keys())}")
            ```
        """
        configured_webhooks = 0
        webhook_info = {}

        # Check each webhook type in the configuration
        webhook_types = ["default", "movies", "tv", "music"]

        for webhook_type in webhook_types:
            webhook_config = self.config.webhooks.get(webhook_type)
            if (webhook_config and
                    webhook_config.enabled and
                    webhook_config.url):
                configured_webhooks += 1
                webhook_info[webhook_type] = {
                    "enabled": True,
                    "name": webhook_config.name,
                    "has_url": bool(webhook_config.url)
                }
            else:
                webhook_info[webhook_type] = {
                    "enabled": False,
                    "name": webhook_config.name if webhook_config else f"{webhook_type.title()} Webhook",
                    "has_url": False
                }

        return {
            "configured_webhooks": configured_webhooks,
            "webhook_types": webhook_info,
            "rate_limits": len(self.rate_limits),
            "session_initialized": self.session is not None,
            "templates_initialized": self.jinja_env is not None,
            "template_performance": self.get_template_performance_stats()
        }