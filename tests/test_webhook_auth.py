"""When webhook authentication is on, only a stored webhook API key lets a webhook through; signed sign-in
tokens do not."""
import pytest
from starlette.requests import Request

from jellynouncer import web_api, webhook_api


def webhook_request(authorization=None):
    headers = [(b"authorization", authorization.encode())] if authorization else []
    return Request({"type": "http", "method": "POST", "path": "/webhook", "headers": headers,
                    "client": ("192.0.2.10", 40000)})


@pytest.fixture
async def api_key(web_db, monkeypatch):
    monkeypatch.setattr(webhook_api, "webhook_auth_db", web_db)
    await web_db.update_security_settings(auth_enabled=True, require_webhook_auth=True)
    return (await web_db.create_webhook_api_key("Jellyfin", "test"))["key"]


async def test_a_stored_api_key_passes(api_key):
    assert await webhook_api.authenticate_webhook(webhook_request(f"ApiKey {api_key}")) == "Jellyfin"


@pytest.mark.parametrize("credential", ["none", "unknown key", "access token", "refresh token"])
async def test_anything_but_a_stored_api_key_is_refused(api_key, credential):
    user = {"user_id": 1, "username": "admin"}
    authorization = {
        "none": None,
        "unknown key": "ApiKey wh_not-a-stored-key",
        "access token": f"Bearer {web_api.create_access_token(user)}",
        "refresh token": f"Bearer {web_api.create_refresh_token({'user_id': 1})}",
    }[credential]

    with pytest.raises(web_api.HTTPException) as refused:
        await webhook_api.authenticate_webhook(webhook_request(authorization))

    assert refused.value.status_code == 401


async def test_with_webhook_authentication_off_every_webhook_passes(web_db, monkeypatch):
    monkeypatch.setattr(webhook_api, "webhook_auth_db", web_db)

    assert await webhook_api.authenticate_webhook(webhook_request()) is None
