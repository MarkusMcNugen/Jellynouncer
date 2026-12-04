"""An account without is_admin views but changes nothing: every route that changes something requires an admin, a
view-only account is refused there with 403, the auth status tells the interface whether the caller may change
things, and with sign-in off anyone may, as the interface says. register makes either kind of account."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute

from jellynouncer import web_api
from jellynouncer.web_database import WebDatabaseManager

PASSWORD = "password-1234"

# Routes that change something without requiring an admin, each for its reason
OPEN_CHANGES = {
    ("POST", "/api/auth/login"): "signs in",
    ("POST", "/api/auth/refresh"): "renews a session",
    ("POST", "/api/auth/logout"): "ends a session",
    ("POST", "/api/auth/setup"): "makes the first account, refused once one exists",
    ("POST", "/api/auth/reset-password"): "works only while sign-in is off, when anyone may change anything",
    ("PUT", "/api/auth/password"): "changes the signed-in account's own password",
    ("POST", "/api/logs"): "a query: reads log entries",
    ("POST", "/api/logs/raw"): "a query: reads log lines",
    ("POST", "/api/logs/client"): "records the browser's own log lines",
    ("POST", "/api/overview/refresh"): "reads Jellyfin's figures again",
}
ADMIN_CHECKS = {web_api.check_admin_required, web_api.check_webhook_key_change}


@pytest.fixture
async def accounts(tmp_path, monkeypatch):
    """A web database with the first account (an admin) and a view-only one, sign-in on."""
    db = WebDatabaseManager(tmp_path / "web_interface.db")
    await db.initialize()
    admin = await db.create_first_user("owner", PASSWORD)
    viewer = await db.create_user("viewer", PASSWORD)
    await db.update_security_settings(True, False)
    monkeypatch.setattr(web_api.web_service, "web_db", db)
    return SimpleNamespace(db=db, admin={"user_id": admin, "username": "owner"},
                           viewer={"user_id": viewer, "username": "viewer"})


def depends_on(dependant, wanted):
    return any(dependency.call in wanted or depends_on(dependency, wanted) for dependency in dependant.dependencies)


def test_every_route_that_changes_something_requires_an_admin():
    unguarded = []
    for route in web_api.app.routes:
        if not isinstance(route, APIRoute):
            continue
        for method in route.methods & {"POST", "PUT", "PATCH", "DELETE"}:
            if (method, route.path) not in OPEN_CHANGES and not depends_on(route.dependant, ADMIN_CHECKS):
                unguarded.append(f"{method} {route.path}")

    assert unguarded == []


def test_the_open_list_names_only_routes_that_exist():
    routes = {(method, route.path) for route in web_api.app.routes if isinstance(route, APIRoute)
              for method in route.methods}

    assert set(OPEN_CHANGES) - routes == set()


async def test_a_view_only_account_is_refused_where_things_change(accounts):
    for check in (web_api.check_admin_required, web_api.check_webhook_key_change):
        with pytest.raises(HTTPException) as refused:
            await check(accounts.viewer)
        assert refused.value.status_code == 403


async def test_an_admin_may_change_things(accounts):
    assert await web_api.check_admin_required(accounts.admin) == accounts.admin
    assert await web_api.check_webhook_key_change(accounts.admin) == accounts.admin


async def test_with_sign_in_off_anyone_may_change_things(accounts):
    await accounts.db.update_security_settings(False, False)

    assert await web_api.check_admin_required(accounts.viewer) == accounts.viewer
    assert await web_api.check_admin_required(None) is None


async def test_the_status_says_whether_the_caller_may_change_things(accounts):
    answers = [await web_api.get_auth_status(user) for user in (accounts.admin, accounts.viewer, None)]

    assert [answer["can_change"] for answer in answers] == [True, False, False]


async def test_register_makes_either_kind_of_account(accounts):
    viewer = await web_api.register(web_api.AccountCreate(username="second", password=PASSWORD),
                                    current_user=accounts.admin)
    admin = await web_api.register(web_api.AccountCreate(username="third", password=PASSWORD, is_admin=True),
                                   current_user=accounts.admin)

    assert (await accounts.db.is_admin_account(viewer["user_id"]),
            await accounts.db.is_admin_account(admin["user_id"])) == (False, True)
