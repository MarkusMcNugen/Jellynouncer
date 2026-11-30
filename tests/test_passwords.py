"""Passwords are hashed so every character counts, whatever bcrypt does with input over 72 bytes, and a password
stored in the earlier scheme still signs in and is rehashed in the current one when it does."""
import bcrypt
import pytest

# Prefix of a password hash in the current scheme
CURRENT_SCHEME = "hmac-sha256-bcrypt$"


@pytest.fixture
def bcrypt_refusing_long_input(monkeypatch):
    """bcrypt as version 5 behaves: input over 72 bytes is refused rather than truncated."""
    for name in ("hashpw", "checkpw"):
        def refusing(password, *args, _original=getattr(bcrypt, name)):
            if len(password) > 72:
                raise ValueError("password cannot be longer than 72 bytes")
            return _original(password, *args)
        monkeypatch.setattr(bcrypt, name, refusing)


def stored_hash(web_db, username):
    with web_db._connect() as conn:
        return conn.execute("SELECT password_hash FROM users WHERE username = ?", (username,)).fetchone()[0]


async def test_every_character_of_a_long_password_counts(web_db):
    await web_db.create_user("admin", "x" * 80 + "first")

    assert await web_db.verify_user("admin", "x" * 80 + "first")
    assert not await web_db.verify_user("admin", "x" * 80 + "other")


async def test_passwords_work_with_a_bcrypt_that_refuses_input_over_72_bytes(web_db, bcrypt_refusing_long_input):
    await web_db.create_user("admin", "correct horse battery staple")

    assert await web_db.verify_user("admin", "correct horse battery staple")
    assert stored_hash(web_db, "admin").startswith(CURRENT_SCHEME)


async def test_an_earlier_scheme_password_signs_in_and_is_rehashed(web_db, bcrypt_refusing_long_input):
    salt = "ab" * 32
    earlier = bcrypt.hashpw(f"long-enough-password{salt}".encode()[:72], bcrypt.gensalt()).decode()
    with web_db._connect() as conn:
        conn.execute("INSERT INTO users (username, password_hash, salt, is_admin) VALUES ('admin', ?, ?, 1)",
                     (earlier, salt))

    assert await web_db.verify_user("admin", "long-enough-password")
    assert stored_hash(web_db, "admin").startswith(CURRENT_SCHEME)
    assert await web_db.verify_user("admin", "long-enough-password")
    assert not await web_db.verify_user("admin", "a-different-password")
