"""A webhook of a Discord forum channel takes only posts: the first plain message it refuses (error code 220001) is
sent again as a post named after the embed title, with the webhook's configured tags, and every later message to it
goes out as a post at once. Other webhooks and other refusals are unchanged. The Configuration page's test message
does the same."""
import json
import logging
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from jellynouncer import web_api
from jellynouncer.discord_services import FAILED, SENT, DiscordNotifier, forum_post

FORUM = "https://discord.com/api/webhooks/111/forum-token"
CHANNEL = "https://discord.com/api/webhooks/222/channel-token"
MESSAGE = {"embeds": [{"title": "🎬 **Arrival** (2016)", "description": "New in Jellyfin"}]}
FORUM_REFUSAL = (400, {"message": "Webhooks posted to forum channels must have a thread_name or thread_id",
                       "code": 220001})


class Reply:
    def __init__(self, status, body):
        self.status, self.reason, self.headers, self.body = status, "", {}, body

    async def text(self):
        return json.dumps(self.body)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class Session:
    """Returns the scripted replies in turn and records the body of every post."""

    def __init__(self, *replies):
        self.replies, self.posts = list(replies), []

    def post(self, url, json):
        self.posts.append((url, json))
        status, body = self.replies.pop(0)
        return Reply(status, body)


def notifier(session, tags=()):
    discord = DiscordNotifier.__new__(DiscordNotifier)
    discord.session, discord.rate_limits, discord.forum_webhooks = session, {}, set()
    discord.logger = logging.getLogger("test.discord")
    discord.config = SimpleNamespace(webhooks={"movies": SimpleNamespace(url=FORUM, forum_tag_ids=list(tags)),
                                               "default": SimpleNamespace(url=CHANNEL, forum_tag_ids=[])})
    return discord


async def test_a_forum_webhook_gets_the_message_again_as_a_post_and_later_ones_at_once():
    session = Session(FORUM_REFUSAL, (204, {}), (204, {}))
    discord = notifier(session, tags=["987"])

    assert await discord.send_webhook(FORUM, MESSAGE) == SENT
    assert await discord.send_webhook(FORUM, MESSAGE) == SENT

    bodies = [body for _url, body in session.posts]
    assert "thread_name" not in bodies[0]
    assert bodies[1]["thread_name"] == bodies[2]["thread_name"] == "🎬 Arrival (2016)"
    assert bodies[1]["applied_tags"] == ["987"]
    assert len(bodies) == 3


async def test_other_refusals_and_other_webhooks_are_unchanged():
    session = Session((400, {"message": "Invalid Form Body", "code": 50035}), FORUM_REFUSAL)
    discord = notifier(session)

    assert await discord.send_webhook(CHANNEL, MESSAGE) == FAILED
    assert discord.forum_webhooks == set()
    assert len(session.posts) == 1


async def test_a_post_refused_again_is_not_sent_a_third_time():
    session = Session(FORUM_REFUSAL, FORUM_REFUSAL)
    discord = notifier(session)

    assert await discord.send_webhook(FORUM, MESSAGE) == FAILED
    assert len(session.posts) == 2


def test_a_post_name_is_at_most_100_characters_and_falls_back_without_a_title():
    assert len(forum_post({"embeds": [{"title": "x" * 150}]}, [])["thread_name"]) == 100
    assert forum_post({"content": "hello"}, [])["thread_name"] == "Jellynouncer"
    assert forum_post({"thread_id": "5", "embeds": []}, ["1"]) == {"thread_id": "5", "embeds": []}


def discord_replying(monkeypatch, *replies):
    """Replaces the web interface's Discord post with one that records each message and returns the replies in turn,
    each as (status, body)."""
    sent = []

    async def post(session, url, message):
        sent.append(message)
        status, body = replies[len(sent) - 1]
        return status, json.dumps(body) if body else ""

    monkeypatch.setattr(web_api, "post_to_discord", post)
    return sent


async def test_a_test_message_to_a_forum_webhook_is_sent_again_as_a_post(monkeypatch):
    sent = discord_replying(monkeypatch, FORUM_REFUSAL, (204, None))

    result = await web_api.test_discord_webhook("tv", {"url": FORUM, "name": "TV", "forum_tag_ids": ["42", ""]},
                                                current_user=None)

    assert result["message"] == "Discord accepted the test message as a forum post."
    assert "thread_name" not in sent[0]
    assert (sent[1]["thread_name"], sent[1]["applied_tags"]) == ("Webhook test", ["42"])


async def test_a_test_message_to_a_channel_webhook_is_sent_once(monkeypatch):
    sent = discord_replying(monkeypatch, (204, None))

    result = await web_api.test_discord_webhook("movies", {"url": CHANNEL, "name": "Movies"}, current_user=None)

    assert (result["message"], len(sent)) == ("Discord accepted the test message.", 1)
    assert sent[0]["embeds"][0]["title"] == "Webhook test"


async def test_a_test_message_discord_refuses_for_another_reason_fails_with_its_reply(monkeypatch):
    sent = discord_replying(monkeypatch, (404, {"message": "Unknown Webhook", "code": 10015}))

    with pytest.raises(HTTPException) as refused:
        await web_api.test_discord_webhook("movies", {"url": CHANNEL}, current_user=None)

    assert len(sent) == 1
    assert refused.value.detail.startswith("Webhook test failed: Discord returned 404")
