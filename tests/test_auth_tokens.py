"""Web interface sessions: refresh tokens arrive in the request body, are stored only as digests, work once, and
end with signing out or a password change; first-run setup creates exactly one account."""
import asyncio
import socket
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from aiohttp import web
from starlette.requests import Request

from jellynouncer import web_api
from jellynouncer.web_database import WebDatabaseManager

PASSWORD = "correct-horse"


def login_request():
    return Request({"type": "http", "method": "POST", "path": "/api/auth/login", "headers": [],
                    "client": ("127.0.0.1", 50000)})


@pytest.fixture
async def admin(web_db, monkeypatch):
    monkeypatch.setattr(web_api.web_service, "web_db", web_db)
    user_id = await web_db.create_first_user("admin", PASSWORD)
    return SimpleNamespace(db=web_db, user={"user_id": user_id, "username": "admin"})


async def sign_in():
    return await web_api.login(web_api.UserLogin(username="admin", password=PASSWORD), login_request())


async def renew(refresh_token):
    return await web_api.refresh_token(web_api.RefreshRequest(refresh_token=refresh_token))


def stored_tokens(db):
    with db._connect() as conn:
        return [row[0] for row in conn.execute("SELECT refresh_token FROM sessions")]


async def test_a_refresh_token_works_once_and_is_replaced(admin):
    first = await sign_in()

    renewed = await renew(first.refresh_token)

    assert renewed.refresh_token != first.refresh_token
    with pytest.raises(web_api.HTTPException) as reused:
        await renew(first.refresh_token)
    assert reused.value.status_code == 401
    assert (await renew(renewed.refresh_token)).access_token


async def test_refresh_tokens_are_stored_only_as_digests(admin):
    tokens = await sign_in()

    assert stored_tokens(admin.db) == [admin.db._token_digest(tokens.refresh_token)]


async def test_signing_out_ends_the_session(admin):
    tokens = await sign_in()

    await web_api.logout(web_api.RefreshRequest(refresh_token=tokens.refresh_token))

    assert stored_tokens(admin.db) == []
    with pytest.raises(web_api.HTTPException):
        await renew(tokens.refresh_token)


async def test_a_password_change_ends_every_session_and_returns_new_tokens(admin):
    other_device = await sign_in()
    this_device = await sign_in()

    renewed = await web_api.change_password(
        web_api.PasswordChange(current_password=PASSWORD, new_password="battery-staple"), current_user=admin.user)

    for old in (other_device, this_device):
        with pytest.raises(web_api.HTTPException):
            await renew(old.refresh_token)
    assert (await renew(renewed.refresh_token)).access_token
    assert await admin.db.verify_user("admin", "battery-staple")


async def test_a_wrong_current_password_changes_nothing(admin):
    tokens = await sign_in()

    with pytest.raises(web_api.HTTPException) as refused:
        await web_api.change_password(
            web_api.PasswordChange(current_password="wrong-guess", new_password="battery-staple"),
            current_user=admin.user)

    assert refused.value.status_code == 400
    assert await admin.db.verify_user("admin", PASSWORD)
    assert stored_tokens(admin.db) == [admin.db._token_digest(tokens.refresh_token)]


async def test_setup_is_refused_once_an_account_exists(admin):
    with pytest.raises(web_api.HTTPException) as refused:
        await web_api.setup_authentication(web_api.UserCreate(username="intruder", password="long-enough"))

    assert refused.value.status_code == 400
    assert await admin.db.count_users() == 1


async def test_simultaneous_first_run_setups_create_one_account(tmp_path):
    path = tmp_path / "web.db"
    await WebDatabaseManager(path).initialize()
    start = threading.Barrier(2)

    def set_up(username):
        manager = WebDatabaseManager(path)
        asyncio.run(manager.initialize())
        start.wait()
        return asyncio.run(manager.create_first_user(username, PASSWORD))

    created = await asyncio.gather(*(asyncio.to_thread(set_up, name) for name in ("first", "second")))

    assert sum(user_id is not None for user_id in created) == 1
    assert await WebDatabaseManager(path).count_users() == 1


async def test_a_token_stored_in_plain_text_is_converted_and_still_works(tmp_path):
    path = tmp_path / "web.db"
    earlier = WebDatabaseManager(path)
    user_id = await earlier.create_first_user("admin", PASSWORD)
    expires = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    with earlier._connect() as conn:
        conn.execute("INSERT INTO sessions (user_id, refresh_token, expires_at) VALUES (?, ?, ?)",
                     (user_id, "plain-text-token", expires))

    reopened = WebDatabaseManager(path)
    await reopened.initialize()

    assert stored_tokens(reopened) == [reopened._token_digest("plain-text-token")]
    assert await reopened.consume_refresh_token("plain-text-token") == user_id


async def test_health_reports_the_webhook_service(monkeypatch):
    async def health(_request):
        return web.json_response({"status": "healthy"})

    app = web.Application()
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    await web.SockSite(runner, listener).start()
    monkeypatch.setattr(web_api.web_service, "config", SimpleNamespace(server=SimpleNamespace(port=port)))
    try:
        assert (await web_api.health_check())["webhook_service"] == "online"
    finally:
        await runner.cleanup()

    assert (await web_api.health_check())["webhook_service"] == "offline"
    monkeypatch.setattr(web_api.web_service, "config", None)
    assert (await web_api.health_check())["webhook_service"] == "unknown"


@pytest.mark.parametrize("body, reported", [
    ({"status": "unhealthy", "components": {"jellyfin": {"status": "unhealthy", "connected": False}}}, "unhealthy"),
    ({"detail": "Service not ready - still initializing"}, "starting"),
])
async def test_health_tells_a_failing_webhook_service_from_an_unreachable_one(monkeypatch, body, reported):
    async def health(_request):
        return web.json_response(body, status=503)

    app = web.Application()
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    await web.SockSite(runner, listener).start()
    monkeypatch.setattr(web_api.web_service, "config", SimpleNamespace(server=SimpleNamespace(port=port)))
    try:
        assert (await web_api.health_check())["webhook_service"] == reported
    finally:
        await runner.cleanup()


async def test_no_account_is_created_without_signing_in_while_sign_in_is_off(web_db, monkeypatch):
    monkeypatch.setattr(web_api.web_service, "web_db", web_db)
    assert (await web_db.get_security_settings())["auth_enabled"] is False

    with pytest.raises(web_api.HTTPException) as refused:
        await web_api.register(web_api.UserCreate(username="intruder", password=PASSWORD), current_user=None)

    assert refused.value.status_code == 401
    assert await web_db.count_users() == 0


async def test_a_signed_in_user_creates_another_account(admin):
    created = await web_api.register(web_api.AccountCreate(username="second", password=PASSWORD),
                                     current_user=admin.user)

    assert created["user_id"] != admin.user["user_id"]
    assert await admin.db.count_users() == 2
