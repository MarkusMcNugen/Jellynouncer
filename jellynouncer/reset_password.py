"""Sets a new password for a web interface account from inside the container, for an owner who has forgotten it:

    docker exec -it jellynouncer python -m jellynouncer.reset_password [USERNAME]

It asks for the new password twice, or reads one line from standard input with --password-stdin, and ends every
session of the account. Sign-in, the other settings and the webhook keys stay as they are. USERNAME may be left out
when there is one account.
"""
import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path
from typing import List, Optional

from .web_database import WebDatabaseManager, web_database_path


async def set_new_password(data_dir: Path, username: Optional[str], password: str) -> str:
    """Gives the named account, or the only account when username is None, the new password and ends its sessions.
    Returns the account's username; raises LookupError when there is no such account or the name is needed."""
    path = web_database_path(data_dir)
    if not path.exists():
        raise LookupError(f"There is no web database at {path}. Give the data folder with --data-dir.")
    db = WebDatabaseManager(path)
    accounts = await db.accounts()
    if not accounts:
        raise LookupError("There is no account yet. Create one with Turn on sign-in in the web interface.")
    if username is None and len(accounts) > 1:
        raise LookupError("Name the account: " + ", ".join(name for _id, name in accounts))
    matches = [account for account in accounts if username is None or account[1] == username]
    if not matches:
        raise LookupError(f"There is no account named {username}.")
    user_id, name = matches[0]
    await db.reset_password(user_id, password)
    return name


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jellynouncer.reset_password",
                                     description="Sets a new password for a web interface account.")
    parser.add_argument("username", nargs="?", help="the account; may be left out when there is one")
    parser.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "/app/data"),
                        help="the folder that holds web_interface.db; DATA_DIR, or /app/data, by default")
    parser.add_argument("--password-stdin", action="store_true",
                        help="read the new password from standard input instead of asking for it")
    args = parser.parse_args(argv)

    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("New password: ")
        if getpass.getpass("The new password again: ") != password:
            print("The passwords do not match.", file=sys.stderr)
            return 1
    if len(password) < 8:
        print("The password needs at least 8 characters.", file=sys.stderr)
        return 1

    try:
        name = asyncio.run(set_new_password(Path(args.data_dir), args.username, password))
    except LookupError as error:
        print(error, file=sys.stderr)
        return 1
    print(f"The password of {name} is set, and every browser signed in to it is signed out.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
