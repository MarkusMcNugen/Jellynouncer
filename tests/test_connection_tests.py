"""The configuration page's connection tests post only to Discord webhooks, resolve a masked webhook URL to the
stored one, and send the stored Jellyfin key only to the stored Jellyfin server."""
from types import SimpleNamespace

import pytest

from jellynouncer import web_api

STORED_WEBHOOK = "https://discord.com/api/webhooks/1/stored-token"


class FakeResponse:
    status = 204

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def text(self):
        return ""


class FakeSession:
    posted = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def post(self, url, json=None):
        FakeSession.posted.append(url)
        return FakeResponse()


class FakeJellyfin:
    keys = []

    def __init__(self, config):
        FakeJellyfin.keys.append(config.api_key)

    async def get_system_info(self):
        return {"ServerName": "Home", "Version": "10.10"}


@pytest.fixture(autouse=True)
def stored(monkeypatch):
    FakeSession.posted = []
    FakeJellyfin.keys = []
    monkeypatch.setattr(web_api.aiohttp, "ClientSession", FakeSession)
    monkeypatch.setattr("jellynouncer.jellyfin_api.JellyfinAPI", FakeJellyfin)
    monkeypatch.setattr(web_api.web_service, "config", SimpleNamespace(
        discord=SimpleNamespace(webhooks={"movies": SimpleNamespace(url=STORED_WEBHOOK)}),
        jellyfin=SimpleNamespace(server_url="http://jellyfin:8096", api_key="stored-key"),
    ))


@pytest.mark.parametrize("url", ["http://169.254.169.254/latest/meta-data/", "http://localhost:1985/api/config",
                                 "https://example.com/webhook", None])
async def test_a_webhook_test_posts_only_to_discord(url):
    with pytest.raises(web_api.HTTPException) as refused:
        await web_api.test_discord_webhook("movies", {"url": url}, current_user=None)

    assert refused.value.status_code == 400
    assert FakeSession.posted == []


async def test_a_masked_webhook_url_is_tested_against_the_stored_one():
    result = await web_api.test_discord_webhook("movies", {"url": web_api.HIDDEN}, current_user=None)

    assert result["success"] and FakeSession.posted == [STORED_WEBHOOK]


async def test_the_stored_jellyfin_key_goes_only_to_the_stored_server():
    other = {"server_url": "http://attacker.example", "api_key": web_api.HIDDEN, "user_id": "user-1"}
    with pytest.raises(web_api.HTTPException) as refused:
        await web_api.test_jellyfin_connection(other, current_user=None)
    assert refused.value.status_code == 400 and FakeJellyfin.keys == []

    same = {"server_url": "http://jellyfin:8096/", "api_key": web_api.HIDDEN, "user_id": "user-1"}
    result = await web_api.test_jellyfin_connection(same, current_user=None)

    assert result["server_name"] == "Home" and FakeJellyfin.keys == ["stored-key"]
