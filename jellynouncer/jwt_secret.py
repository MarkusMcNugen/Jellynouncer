"""
The secret the web interface signs its tokens with and the webhook API verifies them with.
"""
import os
import secrets
from pathlib import Path
from typing import Optional, Union

SECRET_FILE_NAME = "jwt_secret"


def jwt_secret(data_dir: Optional[Union[str, Path]] = None) -> str:
    """JWT_SECRET_KEY when it is set and not empty; otherwise a random secret generated once and kept in
    <data dir>/jwt_secret (DATA_DIR, default /app/data), readable only by its owner, so both processes and
    every restart use the same secret. Creation is exclusive, so two processes starting together end up
    with the same file."""
    configured = os.environ.get("JWT_SECRET_KEY", "").strip()
    if configured:
        return configured

    path = Path(data_dir or os.environ.get("DATA_DIR", "/app/data")) / SECRET_FILE_NAME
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
