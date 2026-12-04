"""The Accounts section's routes: any signed-in account lists the accounts with their kinds; an admin removes one,
which ends its sessions and stops its token at once; the last admin stays."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from jellynouncer import web_api
from jellynouncer.web_database import WebDatabaseManager

PASSWORD = "password-1234"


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


async def test_any_signed_in_account_lists_the_accounts_with_their_kinds(accounts):
    listed = await web_api.list_accounts(current_user=accounts.viewer)

    assert listed == {"accounts": [{"id": accounts.admin["user_id"], "username": "owner", "is_admin": True},
                                   {"id": accounts.viewer["user_id"], "username": "viewer", "is_admin": False}]}


async def test_a_removed_account_loses_its_sessions_and_its_token_at_once(accounts):
    tokens = await web_api.issue_tokens(accounts.viewer["user_id"], "viewer")

    removed = await web_api.remove_account(accounts.viewer["user_id"], current_user=accounts.admin)

    assert removed == {"removed": accounts.viewer["user_id"], "self": False}
    assert [a["username"] for a in (await web_api.list_accounts(current_user=accounts.admin))["accounts"]] == ["owner"]
    for attempt in (web_api.check_auth_required(accounts.viewer),
                    web_api.refresh_token(web_api.RefreshRequest(refresh_token=tokens.refresh_token))):
        with pytest.raises(HTTPException) as refused:
            await attempt
        assert refused.value.status_code == 401


async def test_the_last_admin_stays(accounts):
    with pytest.raises(HTTPException) as refused:
        await web_api.remove_account(accounts.admin["user_id"], current_user=accounts.admin)

    assert refused.value.status_code == 409
    assert await accounts.db.is_admin_account(accounts.admin["user_id"])


async def test_removing_an_account_that_is_not_there_is_not_found(accounts):
    with pytest.raises(HTTPException) as refused:
        await web_api.remove_account(9999, current_user=accounts.admin)

    assert refused.value.status_code == 404
