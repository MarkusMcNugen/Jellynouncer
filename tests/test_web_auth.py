"""Web API authentication checks."""
from types import SimpleNamespace

import pytest

from jellynouncer import web_api


def service_with_settings(settings=None, error=None, accounts=None):
    """A web service whose database gives these security settings (or raises error) and knows these accounts,
    {user id: username}."""
    async def get_security_settings():
        if error:
            raise error
        return settings

    async def get_active_username(user_id):
        return (accounts or {}).get(user_id)

    return SimpleNamespace(web_db=SimpleNamespace(get_security_settings=get_security_settings,
                                                  get_active_username=get_active_username))


async def test_an_unreadable_settings_table_refuses_instead_of_allowing(monkeypatch):
    monkeypatch.setattr(web_api, "web_service", service_with_settings(error=RuntimeError("database is locked")))

    with pytest.raises(web_api.HTTPException) as error:
        await web_api.check_auth_required(user=None)

    assert error.value.status_code == 503


async def test_a_missing_web_database_refuses(monkeypatch):
    monkeypatch.setattr(web_api, "web_service", SimpleNamespace(web_db=None))

    with pytest.raises(web_api.HTTPException) as error:
        await web_api.check_auth_required(user=None)

    assert error.value.status_code == 503


async def test_authentication_on_without_a_user_is_refused(monkeypatch):
    monkeypatch.setattr(web_api, "web_service", service_with_settings({"auth_enabled": True}))

    with pytest.raises(web_api.HTTPException) as error:
        await web_api.check_auth_required(user=None)

    assert error.value.status_code == 401


async def test_authentication_on_with_a_user_returns_the_user(monkeypatch):
    monkeypatch.setattr(web_api, "web_service", service_with_settings({"auth_enabled": True}, accounts={1: "admin"}))

    assert await web_api.check_auth_required(user={"user_id": 1, "username": "admin"}) == {"user_id": 1,
                                                                                          "username": "admin"}


async def test_a_token_of_an_account_that_is_gone_is_refused(monkeypatch):
    monkeypatch.setattr(web_api, "web_service", service_with_settings({"auth_enabled": True}, accounts={}))

    with pytest.raises(web_api.HTTPException) as error:
        await web_api.check_auth_required(user={"user_id": 1, "username": "admin"})

    assert error.value.status_code == 401


async def secured_service(web_db, *usernames):
    await web_db.update_security_settings(auth_enabled=True, require_webhook_auth=False)
    for username in usernames:
        await web_db.create_user(username, "long-enough-password")
    return SimpleNamespace(web_db=web_db)


async def test_webhook_key_setup_access_ends_once_any_user_exists(monkeypatch, web_db):
    monkeypatch.setattr(web_api, "web_service", await secured_service(web_db, "second-admin"))

    with pytest.raises(web_api.HTTPException) as error:
        await web_api.check_webhook_key_auth(user=None)

    assert error.value.status_code == 401


async def test_webhook_key_setup_access_is_open_only_without_users(monkeypatch, web_db):
    monkeypatch.setattr(web_api, "web_service", await secured_service(web_db))

    assert await web_api.check_webhook_key_auth(user=None) is None


async def test_authentication_off_allows_anonymous_access(monkeypatch):
    monkeypatch.setattr(web_api, "web_service", service_with_settings({"auth_enabled": False}))

    assert await web_api.check_auth_required(user=None) is None
