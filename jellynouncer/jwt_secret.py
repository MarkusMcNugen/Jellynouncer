"""
The secret the web interface signs its tokens with.
"""
import logging
import os
import secrets
from pathlib import Path
from typing import Union

SECRET_FILE_NAME = "jwt_secret"
# The shortest key an HS256 signature is meant to have (RFC 7518, section 3.2)
MINIMUM_SECRET_BYTES = 32


def jwt_secret(data_dir: Union[str, Path], logger: logging.Logger) -> str:
    """JWT_SECRET_KEY when it is set and at least 32 bytes long in UTF-8; otherwise a random secret generated once and
    kept in <data_dir>/jwt_secret, data_dir being server.data_dir, which DATA_DIR overrides. A shorter JWT_SECRET_KEY
    is not used, and logger warns with its length. The file is readable only by its owner, and every restart uses the
    same secret. Creation is exclusive, so two processes starting together end up with the same file."""
    configured = os.environ.get("JWT_SECRET_KEY", "").strip()
    if configured:
        length = len(configured.encode("utf-8"))
        if length >= MINIMUM_SECRET_BYTES:
            return configured
        logger.warning(f"JWT_SECRET_KEY is {length} bytes, under the {MINIMUM_SECRET_BYTES} a signing key needs, so "
                       f"sign-in tokens are signed with the secret kept in the data directory instead. Set "
                       f"JWT_SECRET_KEY to {MINIMUM_SECRET_BYTES} bytes or more, such as the output of "
                       f"'openssl rand -base64 48', or remove it")

    path = Path(data_dir) / SECRET_FILE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        stored = path.read_text(encoding="utf-8").strip()
        if not stored:
            raise RuntimeError(f"{path} is empty; delete it to generate a new JWT secret")
        return stored
    generated = secrets.token_urlsafe(48)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(generated)
    return generated
