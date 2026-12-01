"""
The secret the web interface signs its tokens with.
"""
import os
import secrets
from pathlib import Path
from typing import Union

SECRET_FILE_NAME = "jwt_secret"


def jwt_secret(data_dir: Union[str, Path]) -> str:
    """JWT_SECRET_KEY when it is set and not empty; otherwise a random secret generated once and kept in
    <data_dir>/jwt_secret, data_dir being server.data_dir, which DATA_DIR overrides. The file is readable only by
    its owner, and every restart uses the same secret. Creation is exclusive, so two processes starting together
    end up with the same file."""
    configured = os.environ.get("JWT_SECRET_KEY", "").strip()
    if configured:
        return configured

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
