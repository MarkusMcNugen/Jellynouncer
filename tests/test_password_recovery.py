"""An owner who forgot the web interface password gets back in: JELLYNOUNCER_RESET_SIGN_IN turns sign-in off at start,
with sign-in off the account can be given a new password, and python -m jellynouncer.reset_password sets one from
inside the container. Either way every session of the account ends; the webhook key setting stays."""
import asyncio
import io
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from jellynouncer import web_api
from jellynouncer.reset_password import main
from jellynouncer.web_database import WebDatabaseManager

OLD, NEW = "old-password-1", "new-password-1"


async def reset_command(arguments):
    """Runs the command as its own process would, with an event loop of its own."""
    return await asyncio.to_thread(main, arguments)


@pytest.fixture
async def account(tmp_path, monkeypatch):
    """A web database in tmp_path with one account, signed in once, sign-in on and webhook keys required."""
    db = WebDatabaseManager(tmp_path / "web_interface.db")
    await db.initialize()
    user_id = await db.create_first_user("owner", OLD)
    await db.update_security_settings(True, True)
    monkeypatch.setattr(web_api.web_service, "web_db", db)
    tokens = await web_api.issue_tokens(user_id, "owner")
    return SimpleNamespace(db=db, tokens=tokens)


async def test_the_variable_turns_sign_in_off_at_start_and_keeps_the_webhook_key_setting(account, tmp_path,
                                                                                          monkeypatch):
    monkeypatch.setattr(web_api.web_service, "config", SimpleNamespace(server=SimpleNamespace(data_dir=str(tmp_path))))
    monkeypatch.setenv("JELLYNOUNCER_RESET_SIGN_IN", "true")

    await web_api.web_service.open_data_files()

    settings = await web_api.web_service.web_db.get_security_settings()
    assert (settings["auth_enabled"], settings["require_webhook_auth"]) == (False, True)


async def test_without_the_variable_sign_in_stays_on(account, tmp_path, monkeypatch):
    monkeypatch.setattr(web_api.web_service, "config", SimpleNamespace(server=SimpleNamespace(data_dir=str(tmp_path))))
    monkeypatch.delenv("JELLYNOUNCER_RESET_SIGN_IN", raising=False)

    await web_api.web_service.open_data_files()

    assert (await web_api.web_service.web_db.get_security_settings())["auth_enabled"] is True


async def test_a_new_password_is_refused_while_sign_in_is_on(account):
    with pytest.raises(HTTPException) as refused:
        await web_api.reset_password(web_api.PasswordReset(new_password=NEW))

    assert refused.value.status_code == 403
    assert await account.db.verify_user("owner", OLD)


async def test_with_sign_in_off_a_new_password_is_set_and_every_session_ends(account):
    await account.db.update_security_settings(False, True)

    result = await web_api.reset_password(web_api.PasswordReset(new_password=NEW))

    assert result == {"username": "owner"}
    assert await account.db.verify_user("owner", NEW)
    assert not await account.db.verify_user("owner", OLD)
    assert await account.db.consume_refresh_token(account.tokens.refresh_token) is None


async def test_the_status_names_the_account_only_while_sign_in_is_off(account):
    assert "username" not in await web_api.get_auth_status(None)

    await account.db.update_security_settings(False, True)

    assert (await web_api.get_auth_status(None))["username"] == "owner"


async def test_the_command_sets_a_new_password_and_ends_every_session(account, tmp_path, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO(NEW + "\n"))

    assert await reset_command(["--data-dir", str(tmp_path), "--password-stdin"]) == 0
    assert await account.db.verify_user("owner", NEW)
    assert await account.db.consume_refresh_token(account.tokens.refresh_token) is None


async def test_the_command_refuses_an_unknown_account_a_short_password_and_a_missing_database(account, tmp_path,
                                                                                             monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO(NEW + "\n"))
    assert await reset_command(["nobody", "--data-dir", str(tmp_path), "--password-stdin"]) == 1

    monkeypatch.setattr("sys.stdin", io.StringIO("short\n"))
    assert await reset_command(["--data-dir", str(tmp_path), "--password-stdin"]) == 1

    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr("sys.stdin", io.StringIO(NEW + "\n"))
    assert await reset_command(["--data-dir", str(empty), "--password-stdin"]) == 1
    assert not (empty / "web_interface.db").exists()
    assert await account.db.verify_user("owner", OLD)
