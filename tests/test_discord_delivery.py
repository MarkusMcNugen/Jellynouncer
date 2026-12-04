"""Delivery to Discord: a notification Discord rate limits is queued rather than dropped; the queue processor keeps
other notifications moving while one waits out its retry backoff, drops a notification Discord refuses for good
without retrying it, and never blocks on its own full queue; Retry-After may be decimal seconds. A picture Discord
cannot fetch goes with the post as an upload, fetched when the post is sent; a link Discord would refuse the post over
leaves it, with a warning once per host."""
import asyncio
import json
import logging
import time
from types import SimpleNamespace

import aiohttp
import pytest
from aiohttp import web

from jellynouncer import discord_services
from jellynouncer.config_models import DiscordConfig, WebhookConfig
from jellynouncer.discord_services import (
    DiscordNotifier, ThumbnailManager, discord_can_reach, embed_text_length, fit_discord_limits, retry_after_seconds,
    without_unusable_addresses,
)

URL_A = "https://discord.com/api/webhooks/1/a"
URL_B = "https://discord.com/api/webhooks/2/b"


def notifier_answering(outcomes, maxsize=0):
    """A notifier whose webhook requests are answered in order from outcomes, a dict of URL to a list of answers;
    each body it takes is recorded by title in notifier.sent."""
    notifier = DiscordNotifier(DiscordConfig(webhooks={
        "default": WebhookConfig(name="General", url=URL_A, enabled=True)}))
    notifier.notification_queue = asyncio.Queue(maxsize=maxsize)
    notifier.sent = []
    notifier.requests = 0

    async def answer(webhook_url, data, uploads=()):
        notifier.requests += 1
        outcome = outcomes[webhook_url].pop(0)
        if outcome == "sent":
            notifier.sent.append(data["title"])
        return outcome

    notifier.send_webhook = answer
    return notifier


def queued(url, title):
    return {"webhook_url": url, "data": {"title": title}, "item_name": title, "retry_count": 0,
            "queued_at": time.time()}


async def process_until(notifier, done, timeout=3.0):
    """Runs the queue processor until done() holds, failing after timeout seconds."""
    processor = asyncio.create_task(notifier._process_notification_queue())
    try:
        deadline = time.monotonic() + timeout
        while not done():
            assert time.monotonic() < deadline, "the queue processor did not get there in time"
            await asyncio.sleep(0.05)
    finally:
        processor.cancel()
        await asyncio.gather(processor, return_exceptions=True)


async def test_a_notification_discord_rate_limits_is_queued_not_dropped():
    notifier = notifier_answering({URL_A: ["rate_limited"]})

    result = await notifier._deliver(URL_A, {"embeds": [{"title": "Heat"}]}, "Heat")

    assert (result["success"], result.get("queued")) == (True, True)
    assert notifier.notification_queue.qsize() == 1


async def test_a_notification_waiting_out_its_retry_backoff_does_not_hold_up_the_others():
    notifier = notifier_answering({URL_A: ["retry", "sent"], URL_B: ["sent"]})
    notifier.notification_queue.put_nowait(queued(URL_A, "Heat"))
    notifier.notification_queue.put_nowait(queued(URL_B, "Ronin"))

    await process_until(notifier, lambda: "Ronin" in notifier.sent)

    assert notifier.queue_stats["total_retried"] == 1


async def test_a_notification_discord_refuses_for_good_is_dropped_without_retries():
    notifier = notifier_answering({URL_A: ["failed"]})
    notifier.notification_queue.put_nowait(queued(URL_A, "Heat"))

    await process_until(notifier, lambda: notifier.queue_stats["total_failed"] == 1)

    assert (notifier.requests, notifier.notification_queue.qsize()) == (1, 0)


async def test_a_retry_that_finds_the_queue_full_is_dropped_instead_of_blocking_the_processor():
    notifier = notifier_answering({URL_B: ["sent"]}, maxsize=1)

    async def fill_the_queue_then_fail(webhook_url, data, uploads=()):
        if webhook_url == URL_A:
            notifier.notification_queue.put_nowait(queued(URL_B, "Ronin"))
            return "retry"
        notifier.sent.append(data["title"])
        return "sent"

    notifier.send_webhook = fill_the_queue_then_fail
    notifier.notification_queue.put_nowait(queued(URL_A, "Heat"))

    await process_until(notifier, lambda: "Ronin" in notifier.sent)

    assert notifier.queue_stats["total_failed"] == 1


def test_retry_after_may_be_decimal_seconds():
    assert (retry_after_seconds("1.5"), retry_after_seconds("2"), retry_after_seconds(None)) == (1.5, 2.0, 60.0)


async def test_a_message_over_discords_limits_is_cut_to_fit_and_sent():
    notifier = DiscordNotifier(DiscordConfig(webhooks={
        "default": WebhookConfig(name="General", url=URL_A, enabled=True)}))
    sent = []

    async def send_webhook(webhook_url, data, uploads=()):
        sent.append(data)
        return "sent"

    notifier.send_webhook = send_webhook
    group = {"title": "T" * 300, "description": "x" * 5000,
             "fields": [{"name": f"Item {n}", "value": "y" * 1500} for n in range(30)]}

    result = await notifier._deliver(URL_A, {"embeds": [group]}, "a group of 30")

    [embed] = sent[0]["embeds"]
    assert result["success"]
    assert (len(embed["title"]), len(embed["description"])) <= (256, 4096)
    assert len(embed["fields"]) <= 25 and all(len(field["value"]) <= 1024 for field in embed["fields"])
    assert embed_text_length(embed) <= 6000


def test_a_message_within_discords_limits_is_sent_as_it_is():
    body = {"embeds": [{"title": "Heat", "description": "A heist film.", "fields": [{"name": "Year", "value": "1995"}]}],
            "username": "Jellynouncer"}

    assert fit_discord_limits(body) == body


def a_post_through_jellyfin():
    """An embed whose link and thumbnail are on Jellyfin's Docker host name, with an author icon on a public host and
    a footer icon on localhost."""
    return {"title": "Pride and Prejudice", "url": "http://jellyfin:8096/web/index.html#!/details?id=b1",
            "thumbnail": {"url": "http://jellyfin:8096/Items/b1/Images/Primary?tag=t1"},
            "author": {"name": "New book", "icon_url": "https://jellyfin.org/images/logo.png"},
            "footer": {"text": "Jellynouncer", "icon_url": "http://localhost/icon.png"}}


async def test_a_post_uploads_a_picture_discord_cannot_reach_and_leaves_out_such_a_link_saying_so_once():
    notifier = DiscordNotifier(DiscordConfig(webhooks={
        "default": WebhookConfig(name="General", url=URL_A, enabled=True)}))
    sent, warnings = [], []
    handler = logging.Handler(logging.WARNING)
    handler.emit = lambda record: warnings.append(record.getMessage())

    async def send_webhook(webhook_url, data, uploads=()):
        sent.append((data, list(uploads)))
        return "sent"

    notifier.send_webhook = send_webhook
    notifier.logger.addHandler(handler)
    try:
        for title in ("Pride and Prejudice", "Frankenstein"):
            result = await notifier._deliver(URL_A, {"embeds": [a_post_through_jellyfin()]}, title)
            assert result["success"]
    finally:
        notifier.logger.removeHandler(handler)

    data, uploads = sent[0]
    assert data["embeds"] == [{
        "title": "Pride and Prejudice", "thumbnail": {"url": "attachment://thumbnail-0"},
        "author": {"name": "New book", "icon_url": "https://jellyfin.org/images/logo.png"},
        "footer": {"text": "Jellynouncer"}}]
    assert uploads == [{"name": "thumbnail-0", "source": "http://jellyfin:8096/Items/b1/Images/Primary?tag=t1"}]
    assert len(warnings) == 2
    assert "jellyfin" in warnings[0] and "JELLYFIN_PUBLIC_URL" in warnings[0] and "localhost" in warnings[1]


@pytest.mark.parametrize("address,reachable", [
    ("http://jellyfin:8096/Items/1/Images/Primary", False), ("http://192.168.1.20:8096/Items/1/Images/Primary", False),
    ("http://10.0.0.5/cover.jpg", False), ("http://127.0.0.1/cover.jpg", False),
    ("http://100.101.102.103/cover.jpg", False), ("http://media.lan/cover.jpg", False),
    ("http://nas.local/cover.jpg", False), ("http://box.home.arpa/cover.jpg", False),
    ("https://jellyfin.example.com/Items/1/Images/Primary", True), ("http://8.8.8.8/cover.jpg", True),
])
def test_discord_reaches_public_names_and_addresses_only(address, reachable):
    assert discord_can_reach(address) is reachable


class FakeResponse:
    """An aiohttp response with a status, a content type and a body, whose content hands the body out a few bytes at
    a time, as aiohttp's stream does with a body still arriving."""

    def __init__(self, status, content_type, body):
        self.status, self.reason, self.headers, self.body = status, "", {"Content-Type": content_type}, body
        self.content = SimpleNamespace(iter_any=self.pieces, read=self.first_piece)

    async def pieces(self):
        for start in range(0, len(self.body), 3):
            yield self.body[start:start + 3]

    async def first_piece(self, limit=-1):
        return self.body[:3]

    async def read(self):
        return self.body

    async def text(self):
        return self.body.decode()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *failure):
        return False


class FakeSession:
    """Answers each GET from pictures, by address, or with 404, and records each POST's keyword arguments in posts,
    answering 204."""

    def __init__(self, pictures):
        self.pictures, self.posts = pictures, []

    def get(self, address, **options):
        picture = self.pictures.get(address)
        return FakeResponse(200, "image/jpeg", picture) if picture else FakeResponse(404, "text/plain", b"")

    def post(self, url, **request):
        self.posts.append(request)
        return FakeResponse(204, "", b"")


def a_notifier_with(session):
    notifier = DiscordNotifier(DiscordConfig(webhooks={
        "default": WebhookConfig(name="General", url=URL_A, enabled=True)}))
    notifier.session = session
    return notifier


@pytest.fixture
async def picture_server():
    """A server on 127.0.0.1 that sends each of its pictures, named in pictures, in 4 KB pieces with a pause after
    each, as a picture arrives over a network; its address is url."""
    server = SimpleNamespace(pictures={})

    async def picture(request):
        body = server.pictures[request.match_info["name"]]
        response = web.StreamResponse(headers={"Content-Type": "image/jpeg"})
        await response.prepare(request)
        try:
            for start in range(0, len(body), 4096):
                await response.write(body[start:start + 4096])
                await asyncio.sleep(0.005)
            await response.write_eof()
        except ConnectionResetError:
            # A client that stops reading, as one does past the upload limit, ends the answer
            return response
        return response

    app = web.Application()
    app.router.add_get("/{name}", picture)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    host, port = runner.addresses[0][:2]
    server.url = f"http://{host}:{port}"
    yield server
    await runner.cleanup()


async def test_a_picture_that_arrives_in_pieces_is_uploaded_whole(picture_server):
    cover = bytes(range(256)) * 400
    picture_server.pictures["cover.jpg"] = cover

    async with aiohttp.ClientSession() as session:
        fetched = await a_notifier_with(session)._fetch_picture(picture_server.url + "/cover.jpg")

    assert fetched == (cover, "image/jpeg")


async def test_a_picture_over_the_upload_limit_is_left_out(picture_server, monkeypatch, caplog):
    monkeypatch.setattr(discord_services, "MAX_UPLOAD_BYTES", 50000)
    picture_server.pictures["poster.jpg"] = bytes(range(256)) * 400

    async with aiohttp.ClientSession() as session:
        with caplog.at_level(logging.WARNING):
            fetched = await a_notifier_with(session)._fetch_picture(picture_server.url + "/poster.jpg")

    assert fetched is None
    assert "is left out" in caplog.text


async def test_a_picture_discord_cannot_reach_goes_with_the_post_and_one_it_can_stays_a_link():
    cover = b"\xff\xd8 the cover"
    notifier = a_notifier_with(FakeSession({"http://jellyfin:8096/Items/b1/Images/Primary?tag=t1": cover}))
    notifier.thumbnail_manager = ThumbnailManager("http://jellyfin:8096", "http://192.168.1.20:8096")
    local = {"title": "Dune", "thumbnail": {"url": "http://192.168.1.20:8096/Items/b1/Images/Primary?tag=t1"}}
    public = {"title": "Heat", "thumbnail": {"url": "https://jellyfin.example.com/Items/h1/Images/Primary"}}

    assert (await notifier._deliver(URL_A, {"embeds": [local]}, "Dune"))["success"]
    assert (await notifier._deliver(URL_A, {"embeds": [public]}, "Heat"))["success"]

    uploaded, linked = notifier.session.posts
    # aiohttp's FormData keeps each field as (its options, its headers, its value)
    form = {options["name"]: (options.get("filename"), value) for options, _, value in uploaded["data"]._fields}
    payload = json.loads(form["payload_json"][1])
    assert payload["embeds"][0]["thumbnail"] == {"url": "attachment://thumbnail-0.jpg"}
    assert payload["attachments"] == [{"id": 0, "filename": "thumbnail-0.jpg"}]
    assert form["files[0]"] == ("thumbnail-0.jpg", cover)
    assert linked["json"]["embeds"][0]["thumbnail"] == {"url": "https://jellyfin.example.com/Items/h1/Images/Primary"}


async def test_a_picture_that_cannot_be_fetched_leaves_the_post_and_the_post_goes_out():
    notifier = a_notifier_with(FakeSession({}))

    result = await notifier._deliver(URL_A, {"embeds": [
        {"title": "Dune", "thumbnail": {"url": "http://jellyfin:8096/Items/b1/Images/Primary"}}]}, "Dune")

    [sent] = notifier.session.posts
    assert result["success"] and sent["json"]["embeds"] == [{"title": "Dune"}]


async def test_a_queued_post_keeps_its_upload_until_it_is_sent():
    notifier = a_notifier_with(None)
    notifier.notification_queue = asyncio.Queue()
    answers, received = ["rate_limited", "sent"], []

    async def send_webhook(webhook_url, data, uploads=()):
        received.append(list(uploads))
        return answers.pop(0)

    notifier.send_webhook = send_webhook
    await notifier._deliver(URL_A, {"embeds": [
        {"title": "Dune", "thumbnail": {"url": "http://jellyfin:8096/Items/b1/Images/Primary"}}]}, "Dune")
    await process_until(notifier, lambda: len(received) == 2)

    assert received[0] == received[1] == [{"name": "thumbnail-0",
                                           "source": "http://jellyfin:8096/Items/b1/Images/Primary"}]


def test_a_picture_to_upload_is_kept_by_the_address_guard():
    body = {"embeds": [{"title": "Dune", "thumbnail": {"url": "attachment://thumbnail-0"}}]}

    assert without_unusable_addresses(body) == (body, [])


def test_links_and_pictures_on_a_public_host_are_kept():
    body = {"embeds": [{"title": "Heat", "url": "https://jellyfin.example.com/web/index.html#!/details?id=h1",
                        "image": {"url": "https://jellyfin.example.com/Items/h1/Images/Backdrop"},
                        "author": {"name": "Jellyfin", "url": "https://jellyfin.org"}}],
            "username": "Jellynouncer"}

    assert without_unusable_addresses(body) == (body, [])


def test_an_address_without_a_host_is_left_out_without_changing_the_body_given():
    body = {"embeds": [{"title": "Heat", "url": "", "image": {"url": "/Items/h1/Images/Primary"}}]}

    assert without_unusable_addresses(body) == ({"embeds": [{"title": "Heat"}]}, ["", ""])
    assert body["embeds"][0]["url"] == ""
