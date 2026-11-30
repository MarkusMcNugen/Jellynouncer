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


async def test_authentication_off_allows_anonymous_access(monkeypatch):
    monkeypatch.setattr(web_api, "web_service", service_with_settings({"auth_enabled": False}))

    assert await web_api.check_auth_required(user=None) is None
