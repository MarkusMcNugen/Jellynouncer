"""Jellyfin's library events: the listener signs in as the configured user through Quick Connect, keeps the token,
replaces one Jellyfin refuses, sends the keep-alives Jellyfin asks for, and passes on the ids of added items. Books,
audiobooks and music videos, which the Webhook plugin never sends, are announced once each, whether a library event
or the sync finds them; the first full pass stores them silently."""
import asyncio
import json
import logging

import pytest
from aiohttp import web

from jellynouncer import live_events
from jellynouncer.config_models import JellyfinConfig
from jellynouncer.database_models import DatabaseItem
from jellynouncer.jellyfin_api import JellyfinAPI
from jellynouncer.live_events import TOKEN_FILE_NAME, LiveEvents
from jellynouncer.media_models import MediaItem

API_KEY = "0123456789abcdef0123456789abcdef"
USER_ID = "a763d3cafd2d46e8b5f745f632ec2afa"


class FakeJellyfinServer:
    """Jellyfin's Quick Connect and /socket over HTTP on 127.0.0.1. Records each request's Authorization header by
    path and each socket's token, refuses the tokens in refused, and on each socket sends ForceKeepAlive and one
    LibraryChanged, then counts the KeepAlive messages it receives."""

    def __init__(self):
        self.quick_connect_on = True
        self.refused = set()
        self.headers = {}
        self.socket_tokens = []
        self.issued = 0
        self.keep_alives = 0
        self.url = None

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_post("/QuickConnect/Initiate", self.initiate)
        app.router.add_post("/QuickConnect/Authorize", self.authorize)
        app.router.add_post("/Users/AuthenticateWithQuickConnect", self.authenticate)
        app.router.add_get("/socket", self.socket)
        return app

    def record(self, request):
        self.headers.setdefault(request.path, []).append(request.headers.get("Authorization", ""))

    async def initiate(self, request):
        self.record(request)
        if not self.quick_connect_on:
            return web.Response(status=401, text="Quick connect is disabled")
        return web.json_response({"Secret": "the-secret", "Code": "123456"})

    async def authorize(self, request):
        self.record(request)
        approved = (request.query.get("code") == "123456" and request.query.get("userId") == USER_ID
                    and f'Token="{API_KEY}"' in request.headers.get("Authorization", ""))
        return web.json_response(True) if approved else web.Response(status=403)

    async def authenticate(self, request):
        self.record(request)
        if (await request.json()).get("Secret") != "the-secret":
            return web.Response(status=404)
        self.issued += 1
        return web.json_response({"AccessToken": f"user-token-{self.issued}", "User": {"Name": "Markus"}})

    async def socket(self, request):
        header = request.headers.get("Authorization", "")
        token = header.split('Token="', 1)[1].rstrip('"') if 'Token="' in header else None
        self.socket_tokens.append(token)
        if token is None or token in self.refused:
            return web.Response(status=401)
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"MessageType": "ForceKeepAlive", "Data": 0.2})
        await ws.send_json({"MessageType": "LibraryChanged",
                            "Data": {"ItemsAdded": ["a1", "b2"], "ItemsUpdated": ["u1"], "ItemsRemoved": []}})
        async for message in ws:
            if json.loads(message.data).get("MessageType") == "KeepAlive":
                self.keep_alives += 1
        return ws


@pytest.fixture
async def jellyfin():
    fake = FakeJellyfinServer()
    runner = web.AppRunner(fake.app())
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    host, port = runner.addresses[0][:2]
    fake.url = f"http://{host}:{port}"
    yield fake
    await runner.cleanup()


async def listen(fake, data_dir, done):
    """Runs a listener against fake until done(seen) holds, seen being the id lists it passed on; returns seen."""
    seen = []

    async def on_items_added(item_ids):
        seen.append(item_ids)

    listener = LiveEvents(JellyfinConfig(server_url=fake.url, api_key=API_KEY, user_id=USER_ID), str(data_dir),
                          on_items_added)
    stop = asyncio.Event()
    task = asyncio.create_task(listener.run(stop))
    try:
        for _ in range(500):
            if done(seen):
                break
            await asyncio.sleep(0.01)
    finally:
        stop.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert done(seen)
    return seen


def kept_token(data_dir):
    return json.loads((data_dir / TOKEN_FILE_NAME).read_text())


async def test_it_signs_in_as_the_user_through_quick_connect_and_passes_on_the_added_items(jellyfin, tmp_path):
    seen = await listen(jellyfin, tmp_path, lambda seen: seen and jellyfin.keep_alives >= 1)

    [started] = jellyfin.headers["/QuickConnect/Initiate"]
    [approved] = jellyfin.headers["/QuickConnect/Authorize"]
    assert seen == [["a1", "b2"]]
    assert 'DeviceId="jellynouncer-live-events"' in started and "Token=" not in started
    assert f'Token="{API_KEY}"' in approved
    assert jellyfin.socket_tokens == ["user-token-1"]
    assert kept_token(tmp_path) == {"user_id": USER_ID, "token": "user-token-1"}


async def test_a_kept_token_is_used_without_signing_in(jellyfin, tmp_path):
    (tmp_path / TOKEN_FILE_NAME).write_text(json.dumps({"user_id": USER_ID, "token": "kept"}))

    await listen(jellyfin, tmp_path, bool)

    assert jellyfin.socket_tokens == ["kept"]
    assert "/QuickConnect/Initiate" not in jellyfin.headers


async def test_a_token_jellyfin_refuses_is_replaced(jellyfin, tmp_path, monkeypatch):
    monkeypatch.setattr(live_events, "RETRY_SECONDS", (0.01, 0.05))
    (tmp_path / TOKEN_FILE_NAME).write_text(json.dumps({"user_id": USER_ID, "token": "revoked"}))
    jellyfin.refused.add("revoked")

    await listen(jellyfin, tmp_path, bool)

    assert jellyfin.socket_tokens == ["revoked", "user-token-1"]
    assert kept_token(tmp_path)["token"] == "user-token-1"


async def test_a_token_kept_for_another_user_is_not_used(jellyfin, tmp_path):
    (tmp_path / TOKEN_FILE_NAME).write_text(json.dumps({"user_id": "someone-else", "token": "theirs"}))

    await listen(jellyfin, tmp_path, bool)

    assert jellyfin.socket_tokens == ["user-token-1"]


async def test_quick_connect_turned_off_is_reported_and_tried_again_later(jellyfin, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(live_events, "QUICK_CONNECT_OFF_RETRY_SECONDS", 0.05)
    jellyfin.quick_connect_on = False

    def turned_on_after_two_refusals(seen):
        if len(jellyfin.headers.get("/QuickConnect/Initiate", [])) >= 2:
            jellyfin.quick_connect_on = True
        return bool(seen)

    with caplog.at_level(logging.WARNING):
        await listen(jellyfin, tmp_path, turned_on_after_two_refusals)

    assert "Quick Connect turned off" in caplog.text
    assert jellyfin.socket_tokens == ["user-token-1"]


async def test_a_book_a_library_event_reports_is_announced_once_and_other_kinds_are_left_to_webhooks(service):
    service.jellyfin.add(MediaItem(item_id="b1", name="Dune", item_type="Book"))
    service.jellyfin.add(MediaItem(item_id="m1", name="Heat", item_type="Movie"))

    await service._library_items_added(["b1", "m1"])
    await service._library_items_added(["b1"])

    assert service.discord.sent == [("new_item", "Dune", None)]


async def test_an_item_one_source_is_announcing_is_left_to_it_by_the_other(service):
    processed, release = [], asyncio.Event()

    async def process(payload):
        processed.append(payload.ItemId)
        await release.wait()

    service.process_webhook = process
    first = asyncio.create_task(service._announce_found("b1", "Dune", "Book"))
    await asyncio.sleep(0)
    try:
        await asyncio.wait_for(service._announce_found("b1", "Dune", "Book"), timeout=1)
    finally:
        release.set()
    await first
    await service._announce_found("b1", "Dune", "Book")

    assert processed == ["b1", "b1"]


async def test_a_books_authors_are_the_people_jellyfin_lists_as_author():
    api = JellyfinAPI(JellyfinConfig(server_url="http://jellyfin:8096", api_key=API_KEY, user_id=USER_ID))

    item = await api.convert_to_media_item({"Id": "b1", "Name": "Good Omens", "Type": "Book", "People": [
        {"Name": "Terry Pratchett", "Type": "Author"}, {"Name": "Neil Gaiman", "Type": "Author"},
        {"Name": "Stephen Briggs", "Type": "Narrator"}]})

    assert item.authors == ["Terry Pratchett", "Neil Gaiman"]


@pytest.fixture
def library(service):
    """Gives the service a Jellyfin whose sync stream yields the given (id, name, kind) items, each also registered
    for the announcing path to read."""
    def serve(items):
        async def stream(changed_since=None):
            yield [{"Id": item_id, "Name": name, "Type": kind} for item_id, name, kind in items], len(items)

        async def connected():
            return True

        async def convert(item_data):
            return DatabaseItem(item_id=item_data["Id"], name=item_data["Name"], item_type=item_data["Type"])

        service.jellyfin.get_items_stream = stream
        service.jellyfin.is_connected = connected
        service._convert_item_safe = convert
        for item_id, name, kind in items:
            service.jellyfin.add(MediaItem(item_id=item_id, name=name, item_type=kind))

    return serve


async def test_the_first_full_pass_stores_books_without_announcing_them(service, library):
    library([("b1", "Dune", "Book"), ("m1", "Heat", "Movie")])

    await service.sync_jellyfin_library(background=True)

    assert service.discord.sent == []
    assert await service.db.get_item("b1") is not None


async def test_a_later_pass_announces_each_new_book_audiobook_and_music_video_once(service, library):
    library([("m1", "Heat", "Movie")])
    await service.sync_jellyfin_library(background=True)
    library([("b1", "Dune", "Book"), ("a1", "Project Hail Mary", "AudioBook"), ("v1", "Thriller", "MusicVideo"),
             ("m2", "Ronin", "Movie")])

    for _ in range(2):
        await service.sync_jellyfin_library(background=True, changed_since=(await service.db.sync_marks())[0])

    assert service.discord.sent == [("new_item", "Dune", None), ("new_item", "Project Hail Mary", None),
                                    ("new_item", "Thriller", None)]
    assert all([await service.db.get_item(item_id) for item_id in ("b1", "a1", "v1", "m2")])
