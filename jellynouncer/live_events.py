"""Jellyfin's library events over /socket, which Jellyfin sends only to a connection signed in as a user. The
connection signs in as jellyfin.user_id through Quick Connect: it starts a request as the device
jellynouncer-live-events, approves it with the API key, and keeps the returned user access token in the data folder
(Jellyfin lists it under Dashboard, Devices). A token Jellyfin refuses is requested again."""
import asyncio
import json
import logging
from pathlib import Path
from typing import Awaitable, Callable, List, Optional

import aiohttp

from . import __version__
from .config_models import JellyfinConfig
from .ssl_manager import write_private

# The item kinds the Jellyfin Webhook plugin never sends; library events and the library sync announce them
UNSENT_KINDS = ("Book", "AudioBook", "MusicVideo")

DEVICE_ID = "jellynouncer-live-events"
TOKEN_FILE_NAME = "jellyfin_live_events_token.json"

# Seconds before connecting again after a failure: the first wait, doubled after each failure up to the last
RETRY_SECONDS = (5, 300)
# Seconds before trying to sign in again while Jellyfin has Quick Connect turned off
QUICK_CONNECT_OFF_RETRY_SECONDS = 30 * 60


class QuickConnectOff(Exception):
    """Jellyfin has Quick Connect turned off, so the connection cannot sign in."""


class LiveEvents:
    """Listens to Jellyfin's library events and passes the ids of the items each event adds to on_items_added."""

    def __init__(self, config: JellyfinConfig, data_dir: str,
                 on_items_added: Callable[[List[str]], Awaitable[None]], logger: Optional[logging.Logger] = None):
        self.config = config
        self.token_path = Path(data_dir) / TOKEN_FILE_NAME
        self.on_items_added = on_items_added
        self.logger = logger or logging.getLogger(__name__)
        self.connected = False
        # Seconds between the keep-alive messages sent, half the timeout Jellyfin's ForceKeepAlive gives
        self.keep_alive_seconds = 30.0

    @property
    def base_url(self) -> str:
        return self.config.server_url.rstrip("/")

    def _client(self) -> str:
        return (f'MediaBrowser Client="Jellynouncer", Device="Jellynouncer", DeviceId="{DEVICE_ID}", '
                f'Version="{__version__}"')

    def _stored_token(self) -> Optional[str]:
        """The token kept for the configured user; None when none is kept or it was kept for another user."""
        try:
            stored = json.loads(self.token_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            self.logger.warning(f"Ignoring {self.token_path}: {error}")
            return None
        if not isinstance(stored, dict) or stored.get("user_id") != self.config.user_id:
            return None
        return stored.get("token") or None

    def _forget_token(self) -> None:
        self.token_path.unlink(missing_ok=True)

    async def _sign_in(self, session: aiohttp.ClientSession) -> str:
        """A user access token for jellyfin.user_id from a Quick Connect request this device starts and the API key
        approves; kept in the data folder. Raises QuickConnectOff while Jellyfin has Quick Connect turned off."""
        client = self._client()
        async with session.post(f"{self.base_url}/QuickConnect/Initiate",
                                headers={"Authorization": client}) as response:
            if response.status == 401:
                raise QuickConnectOff()
            response.raise_for_status()
            started = await response.json()
        async with session.post(f"{self.base_url}/QuickConnect/Authorize",
                                params={"code": started["Code"], "userId": self.config.user_id},
                                headers={"Authorization": f'{client}, Token="{self.config.api_key}"'}) as response:
            response.raise_for_status()
        async with session.post(f"{self.base_url}/Users/AuthenticateWithQuickConnect",
                                json={"Secret": started["Secret"]}, headers={"Authorization": client}) as response:
            response.raise_for_status()
            result = await response.json()
        token = result["AccessToken"]
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        write_private(self.token_path, json.dumps({"user_id": self.config.user_id, "token": token}).encode())
        self.logger.info(f"Signed in to Jellyfin's library events as {(result.get('User') or {}).get('Name')}")
        return token

    async def _keep_alive(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        while not ws.closed:
            await asyncio.sleep(self.keep_alive_seconds)
            await ws.send_json({"MessageType": "KeepAlive"})

    async def _handle(self, message: dict) -> None:
        kind = message.get("MessageType")
        if kind == "ForceKeepAlive":
            self.keep_alive_seconds = float(message.get("Data") or 60) / 2
        elif kind == "LibraryChanged":
            added = (message.get("Data") or {}).get("ItemsAdded") or []
            if added:
                try:
                    await self.on_items_added(list(added))
                except Exception as error:
                    self.logger.error(f"Could not handle the {len(added)} items Jellyfin reported added: {error}",
                                      exc_info=True)

    async def _listen(self, session: aiohttp.ClientSession) -> None:
        """Signs in when no token is kept, then reads events until Jellyfin closes the connection."""
        token = self._stored_token() or await self._sign_in(session)
        url = self.base_url.replace("http", "ws", 1) + "/socket"
        async with session.ws_connect(url, headers={"Authorization": f'{self._client()}, Token="{token}"'}) as ws:
            self.connected = True
            self.logger.info("Listening to Jellyfin's library events")
            keep_alive = asyncio.create_task(self._keep_alive(ws))
            try:
                async for message in ws:
                    if message.type == aiohttp.WSMsgType.TEXT:
                        await self._handle(json.loads(message.data))
                    elif message.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        break
            finally:
                self.connected = False
                keep_alive.cancel()
        self.logger.warning("Jellyfin closed the library events connection")

    async def run(self, stop: asyncio.Event) -> None:
        """Listens until stop is set or the task is canceled, connecting again after each failure and signing in
        again when Jellyfin refuses the kept token."""
        delay = RETRY_SECONDS[0]
        async with aiohttp.ClientSession() as session:
            while not stop.is_set():
                try:
                    await self._listen(session)
                    delay = RETRY_SECONDS[0]
                    wait = delay
                except QuickConnectOff:
                    self.logger.warning(
                        "Jellyfin has Quick Connect turned off (Dashboard, General), and library events need it to "
                        "sign in; until it is on, the library sync finds new books, audiobooks and music videos")
                    wait = QUICK_CONNECT_OFF_RETRY_SECONDS
                except aiohttp.WSServerHandshakeError as error:
                    if error.status == 401:
                        self._forget_token()
                    self.logger.warning(f"Jellyfin refused the library events connection: HTTP {error.status}")
                    wait, delay = delay, min(delay * 2, RETRY_SECONDS[1])
                except (aiohttp.ClientError, OSError, asyncio.TimeoutError, KeyError, ValueError) as error:
                    self.logger.warning(f"The library events connection failed: {error!r}")
                    wait, delay = delay, min(delay * 2, RETRY_SECONDS[1])
                try:
                    await asyncio.wait_for(stop.wait(), timeout=wait)
                except asyncio.TimeoutError:
                    continue
