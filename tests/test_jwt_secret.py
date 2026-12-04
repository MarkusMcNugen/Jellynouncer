"""The sign-in token secret: JWT_SECRET_KEY when it is 32 bytes or more, or one generated once and kept in the data
directory across restarts."""
import logging
import os
import stat

from jellynouncer.jwt_secret import jwt_secret

LOGGER = logging.getLogger("test_jwt_secret")


def test_the_environment_secret_is_used_when_set(tmp_path, monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "  configured-secret-" + "y" * 20 + "  ")

    assert jwt_secret(tmp_path, LOGGER) == "configured-secret-" + "y" * 20
    assert not (tmp_path / "jwt_secret").exists()


def test_an_environment_secret_of_exactly_32_bytes_is_used(tmp_path, monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "z" * 32)

    assert jwt_secret(tmp_path, LOGGER) == "z" * 32


def test_a_short_environment_secret_is_not_used_and_says_why(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("JWT_SECRET_KEY", "changeme")
    caplog.set_level(logging.WARNING)

    secret = jwt_secret(tmp_path, LOGGER)

    assert secret != "changeme" and len(secret) >= 48
    assert (tmp_path / "jwt_secret").read_text(encoding="utf-8") == secret
    assert [record.getMessage() for record in caplog.records] == [
        "JWT_SECRET_KEY is 8 bytes, under the 32 a signing key needs, so sign-in tokens are signed with the secret kept "
        "in the data directory instead. Set JWT_SECRET_KEY to 32 bytes or more, such as the output of "
        "'openssl rand -base64 48', or remove it"]


def test_an_empty_environment_secret_falls_back_to_the_stored_one(tmp_path, monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "")

    secret = jwt_secret(tmp_path, LOGGER)

    assert len(secret) >= 48
    assert (tmp_path / "jwt_secret").read_text(encoding="utf-8") == secret


def test_the_generated_secret_is_reused(tmp_path, monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    first = jwt_secret(tmp_path, LOGGER)

    assert jwt_secret(tmp_path, LOGGER) == first


def test_the_stored_secret_is_readable_only_by_its_owner(tmp_path, monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    jwt_secret(tmp_path, LOGGER)

    mode = stat.S_IMODE(os.stat(tmp_path / "jwt_secret").st_mode)

    assert mode & 0o077 == 0 or os.name == "nt"
