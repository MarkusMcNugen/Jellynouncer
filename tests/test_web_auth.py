"""Web API authentication checks."""
from types import SimpleNamespace

import pytest

from jellynouncer import web_api


def service_with_settings(settings=None, error=None):
    async def get_security_settings():
        if error:
            raise error
        return settings

    return SimpleNamespace(web_db=SimpleNamespace(get_security_settings=get_security_settings))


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
    monkeypatch.setattr(web_api, "web_service", service_with_settings({"auth_enabled": True}))

    assert await web_api.check_auth_required(user={"username": "admin"}) == {"username": "admin"}


async def users_table(path, ids):
    import aiosqlite
    async with aiosqlite.connect(path) as db:
        await db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT)")
        for user_id in ids:
            await db.execute("INSERT INTO users (id, username) VALUES (?, ?)", (user_id, f"user{user_id}"))
        await db.commit()


async def test_webhook_key_setup_access_ends_once_any_user_exists(monkeypatch, tmp_path):
    database = tmp_path / "web.db"
    await users_table(database, [2])
    monkeypatch.setattr(web_api, "WEB_DB_PATH", str(database))
    monkeypatch.setattr(web_api, "web_service", service_with_settings({"auth_enabled": True}))

    with pytest.raises(web_api.HTTPException) as error:
        await web_api.check_webhook_key_auth(user=None)

    assert error.value.status_code == 401


async def test_webhook_key_setup_access_is_open_only_without_users(monkeypatch, tmp_path):
    database = tmp_path / "web.db"
    await users_table(database, [])
    monkeypatch.setattr(web_api, "WEB_DB_PATH", str(database))
    monkeypatch.setattr(web_api, "web_service", service_with_settings({"auth_enabled": True}))

    assert await web_api.check_webhook_key_auth(user=None) is None


async def test_authentication_off_allows_anonymous_access(monkeypatch):
    monkeypatch.setattr(web_api, "web_service", service_with_settings({"auth_enabled": False}))

    assert await web_api.check_auth_required(user=None) is None
