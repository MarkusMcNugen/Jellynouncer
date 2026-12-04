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

# Data and logs, which DATA_DIR and LOG_DIR place, go to temporary folders, the web logger's own setup at import
# among them.
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="jellynouncer-tests-")
os.environ["LOG_DIR"] = tempfile.mkdtemp(prefix="jellynouncer-test-logs-")
os.environ.pop("JWT_SECRET_KEY", None)

from jellynouncer.change_detector import ChangeDetector  # noqa: E402
from jellynouncer.config_models import DatabaseConfig, NotificationsConfig  # noqa: E402
from jellynouncer.database_manager import DatabaseManager  # noqa: E402
from jellynouncer.jellyfin_api import common_fields  # noqa: E402
from jellynouncer.media_models import MediaItem  # noqa: E402
from jellynouncer.web_database import WebDatabaseManager  # noqa: E402
from jellynouncer.webhook_service import WebhookService  # noqa: E402


class FakeJellyfin:
    """Returns from get_item and convert_to_media_item the MediaItems registered with add(), and records each item
    id get_item is asked for in requested; convert_to_media_item makes any other item from its data, with the whole
    item and its common fields as JellyfinAPI sets them. get_items_whole returns for each id not in gone (the items
    Jellyfin no longer has) the whole item held in whole, else the registered item's Id, Name and Type, else an item
    named by its id, and records the ids asked for in whole_reads; get_listed_ids leaves out the ids in gone and in
    unlisted (the items Jellyfin has but leaves out of its library listing). get_libraries returns libraries,
    get_ancestor_ids the ids ancestors holds for an item id, and get_items_of_kinds the registered items of the given
    kinds. last_connection_error is why the last connection check failed, and server_name the server's last given
    name, as JellyfinAPI keeps them."""

    def __init__(self):
        self.items = {}
        self.requested = []
        self.whole = {}
        self.whole_reads = []
        self.gone = set()
        self.unlisted = set()
        self.libraries = []
        self.ancestors = {}
        self.last_connection_error = None
        self.server_name = None

    def add(self, media_item):
        self.items[media_item.item_id] = media_item

    async def get_item(self, item_id):
        self.requested.append(item_id)
        return {"Id": item_id} if item_id in self.items else None

    async def convert_to_media_item(self, item_data):
        if item_data["Id"] in self.items:
            return self.items[item_data["Id"]]
        return MediaItem(item_id=item_data["Id"], name=item_data.get("Name", ""), item_type=item_data.get("Type", ""),
                         jellyfin=item_data, **common_fields(item_data))

    async def get_items_whole(self, item_ids):
        self.whole_reads.extend(item_ids)
        item_ids = [item_id for item_id in item_ids if item_id not in self.gone]

        def whole_of(item_id):
            if item_id in self.whole:
                return self.whole[item_id]
            item = self.items.get(item_id)
            return {"Id": item_id, "Name": item.name, "Type": item.item_type} if item else {"Id": item_id,
                                                                                         "Name": item_id}
        return [whole_of(item_id) for item_id in item_ids]

    async def get_listed_ids(self, item_ids):
        return {item_id for item_id in item_ids if item_id not in self.gone | self.unlisted}

    async def get_libraries(self):
        return self.libraries

    async def get_ancestor_ids(self, item_id):
        return self.ancestors.get(item_id, [])

    async def get_items_of_kinds(self, item_ids, kinds):
        return [{"Id": item_id, "Name": self.items[item_id].name, "Type": self.items[item_id].item_type}
                for item_id in item_ids if item_id in self.items and self.items[item_id].item_type in kinds]


class FakeDiscord:
    """Records each notification as (action, item name, changes) in sent and its item in items instead of sending
    it, and reports it sent through the webhook named by webhook_name."""

    def __init__(self):
        self.sent = []
        self.items = []
        self.webhook_name = "default"

    async def send_notification(self, item, action, changes=None, metadata=None):
        self.sent.append((action, item.name, changes))
        self.items.append(item)
        return {"success": True, "webhook_url": None, "webhook_name": self.webhook_name}


@pytest.fixture(autouse=True)
def fresh_configuration_reads():
    """Each test validates its configuration itself: a read an earlier test made of the same file with the same
    environment overrides would otherwise stand in for it."""
    from jellynouncer import config_models
    config_models.VALIDATED_READS.clear()


@pytest.fixture(autouse=True)
def signing_secret(monkeypatch):
    """The web interface signs sign-in tokens with a fixed secret, as it does once it has loaded its
    configuration; it is 48 bytes, above the 32 an HS256 key needs."""
    from jellynouncer import web_api
    monkeypatch.setattr(web_api.web_service, "jwt_secret_key", "test-signing-secret-" + "x" * 28)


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
    svc.config = SimpleNamespace(notifications=NotificationsConfig(), jellyfin=SimpleNamespace(live_events=False))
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
