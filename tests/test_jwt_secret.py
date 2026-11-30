"""One JWT secret for the web interface and the webhook API, kept across restarts."""
import os
import stat

from jellynouncer.jwt_secret import jwt_secret


def test_the_environment_secret_is_used_when_set(tmp_path, monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "  configured-secret  ")

    assert jwt_secret(tmp_path) == "configured-secret"
    assert not (tmp_path / "jwt_secret").exists()


def test_an_empty_environment_secret_falls_back_to_the_stored_one(tmp_path, monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "")

    secret = jwt_secret(tmp_path)

    assert len(secret) >= 48
    assert (tmp_path / "jwt_secret").read_text(encoding="utf-8") == secret


def test_the_generated_secret_is_reused(tmp_path, monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    first = jwt_secret(tmp_path)

    assert jwt_secret(tmp_path) == first


def test_the_stored_secret_is_readable_only_by_its_owner(tmp_path, monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    jwt_secret(tmp_path)

    mode = stat.S_IMODE(os.stat(tmp_path / "jwt_secret").st_mode)

    assert mode & 0o077 == 0 or os.name == "nt"


def test_the_web_api_and_the_webhook_api_use_the_same_secret(monkeypatch):
    from jellynouncer import web_api

    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    assert web_api.JWT_SECRET_KEY == jwt_secret()
    assert web_api.JWT_SECRET_KEY != "your-secret-key-here"
