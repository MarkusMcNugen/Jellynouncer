"""Shared fixtures: real SQLite databases in a temporary directory, and a WebhookService whose Jellyfin
and Discord clients are replaced by in-memory stand-ins."""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Modules that keep state under DATA_DIR at import (web_api's JWT secret) write to a temporary folder.
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="jellynouncer-tests-")
os.environ.pop("JWT_SECRET_KEY", None)

from jellynouncer.change_detector import ChangeDetector  # noqa: E402
from jellynouncer.config_models import DatabaseConfig, NotificationsConfig  # noqa: E402
from jellynouncer.database_manager import DatabaseManager  # noqa: E402
from jellynouncer.web_database import WebDatabaseManager  # noqa: E402
from jellynouncer.webhook_service import WebhookService  # noqa: E402


class FakeJellyfin:
    """Answers get_item and convert_to_media_item from MediaItems registered with add(), and records each item
    id get_item is asked for in requested."""

    def __init__(self):
        self.items = {}
        self.requested = []

    def add(self, media_item):
        self.items[media_item.item_id] = media_item

    async def get_item(self, item_id):
        self.requested.append(item_id)
        return {"Id": item_id} if item_id in self.items else None

    async def convert_to_media_item(self, item_data):
        return self.items[item_data["Id"]]

    async def enrich_media_item_for_notification(self, media_item, item_data, retry_on_failure=True):
        return media_item


class FakeDiscord:
    """Records each notification as (action, item name, changes) instead of sending it, and reports it sent
    through the webhook named by webhook_name."""

    def __init__(self):
        self.sent = []
        self.webhook_name = "default"

    async def send_notification(self, item, action, changes=None, metadata=None):
        self.sent.append((action, item.name, changes))
        return {"success": True, "webhook_url": None, "webhook_name": self.webhook_name}


@pytest.fixture
async def database(tmp_path):
    db = DatabaseManager(DatabaseConfig(path=str(tmp_path / "jellynouncer.db")))
    await db.initialize()
    return db


@pytest.fixture
async def web_db(tmp_path):
    web = WebDatabaseManager(tmp_path / "web_interface.db")
    await web.initialize()
    return web


@pytest.fixture
async def service(database, web_db, tmp_path):
    svc = WebhookService()
    svc.config_file = tmp_path / "config.json"
    svc.config = SimpleNamespace(notifications=NotificationsConfig())
    svc.db = database
    svc.web_db = web_db
    svc.jellyfin = FakeJellyfin()
    svc.discord = FakeDiscord()
    svc.change_detector = ChangeDetector(svc.config.notifications)
    svc.initial_sync_complete = True
    yield svc
    svc.shutdown_event.set()
    if svc.deletion_cleanup_task:
        svc.deletion_cleanup_task.cancel()
