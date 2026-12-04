"""Backups hold the configuration, both databases, templates and SSL files, restore into the live files without
replacing their directories, accept only backup names, follow the schedule settings, and take validated
settings."""
import json
import sqlite3
import tarfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from jellynouncer import web_api
from jellynouncer.backup_manager import BackupManager, BackupPaths
from jellynouncer.config_models import BackupConfig

ROOT = Path(__file__).resolve().parent.parent
ENV_OVERRIDES = ("JELLYFIN_SERVER_URL", "JELLYFIN_API_KEY", "JELLYFIN_USER_ID", "JELLYFIN_PUBLIC_URL",
                 "DISCORD_WEBHOOK_URL", "DATABASE_PATH", "LOG_LEVEL", "HOST", "PORT", "BACKUP_ENABLED", "BACKUP_DIR",
                 "BACKUP_SCHEDULE", "BACKUP_TIME", "BACKUP_RETENTION_DAYS", "BACKUP_MAX_COUNT")


def write_rows(path, value):
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS items (value TEXT)")
        conn.execute("DELETE FROM items")
        conn.execute("INSERT INTO items VALUES (?)", (value,))
        conn.commit()


def rows(connection):
    return [row[0] for row in connection.execute("SELECT value FROM items")]


@pytest.fixture
def layout(tmp_path):
    paths = BackupPaths(config_dir=tmp_path / "config", database=tmp_path / "data" / "jellyfin_items.db",
                        web_database=tmp_path / "data" / "web_interface.db", templates_dir=tmp_path / "templates",
                        ssl_dir=tmp_path / "data" / "ssl", logs_dir=tmp_path / "logs")
    for directory in (paths.config_dir, paths.database.parent, paths.templates_dir, paths.ssl_dir, paths.logs_dir):
        directory.mkdir(parents=True, exist_ok=True)
    (paths.config_dir / "config.json").write_text('{"version": "original"}', encoding="utf-8")
    write_rows(paths.database, "original item")
    write_rows(paths.web_database, "original user")
    (paths.templates_dir / "new_item.j2").write_text("original template", encoding="utf-8")
    (paths.ssl_dir / "cert.crt").write_text("certificate", encoding="utf-8")
    (paths.logs_dir / "jellynouncer.log").write_text("log line", encoding="utf-8")
    return paths


def manager_for(layout, tmp_path, **settings):
    values = {"backup_dir": str(tmp_path / "backups"), "backup_ssl": True, "backup_logs": False, **settings}
    return BackupManager(BackupConfig(**values), layout)


async def test_a_backup_holds_the_configuration_both_databases_templates_and_ssl(layout, tmp_path):
    manager = manager_for(layout, tmp_path)

    backup = await manager.create_backup()

    with tarfile.open(manager.backup_dir / backup["filename"]) as archive:
        names = {name.split("/", 1)[1] for name in archive.getnames() if "/" in name}
    assert {"config/config.json", "database/jellyfin_items.db", "database/web_interface.db",
            "templates/new_item.j2", "ssl/cert.crt", "backup_metadata.json"} <= names
    assert not any(name.startswith("logs") for name in names)
    assert [listed["filename"] for listed in await manager.list_backups()] == [backup["filename"]]
    assert backup["type"] == "manual" and backup["created_at"]


@pytest.mark.parametrize("compress", [True, False])
async def test_the_backup_list_gives_each_backups_kind_and_description(layout, tmp_path, compress):
    manager = manager_for(layout, tmp_path, compress=compress)
    await manager.create_backup(kind="pre-upgrade", description="Before the first start of 2.1.0")

    [listed] = await manager.list_backups()

    assert (listed["type"], listed["description"]) == ("pre-upgrade", "Before the first start of 2.1.0")


async def test_a_restore_writes_the_backup_over_the_live_files(layout, tmp_path):
    manager = manager_for(layout, tmp_path)
    backup = await manager.create_backup()
    (layout.config_dir / "config.json").write_text('{"version": "changed"}', encoding="utf-8")
    write_rows(layout.database, "changed item")
    write_rows(layout.web_database, "changed user")
    (layout.templates_dir / "new_item.j2").write_text("changed template", encoding="utf-8")
    (layout.templates_dir / "custom.j2").write_text("added after the backup", encoding="utf-8")

    with closing(sqlite3.connect(layout.database)) as running_service:
        result = await manager.restore_backup(backup["filename"], ["config", "database", "templates"])
        assert rows(running_service) == ["original item"]

    assert result == {"success": True, "restored": ["config", "database", "templates"], "errors": []}
    assert json.loads((layout.config_dir / "config.json").read_text(encoding="utf-8")) == {"version": "original"}
    with closing(sqlite3.connect(layout.web_database)) as web_database:
        assert rows(web_database) == ["original user"]
    assert (layout.templates_dir / "new_item.j2").read_text(encoding="utf-8") == "original template"
    assert (layout.templates_dir / "custom.j2").exists()


async def test_an_uncompressed_backup_restores_and_deletes(layout, tmp_path):
    manager = manager_for(layout, tmp_path, compress=False)
    backup = await manager.create_backup(components=["config"])
    (layout.config_dir / "config.json").write_text('{"version": "changed"}', encoding="utf-8")

    result = await manager.restore_backup(backup["filename"], ["config"])

    assert result["restored"] == ["config"]
    assert json.loads((layout.config_dir / "config.json").read_text(encoding="utf-8")) == {"version": "original"}
    assert await manager.delete_backup(backup["filename"])
    assert await manager.list_backups() == []


@pytest.mark.parametrize("name", ["../config/config.json", "config.json", "",
                                  "jellynouncer_backup_manual_20261130_120000.tar.gz/../../config"])
async def test_only_backup_names_are_accepted(layout, tmp_path, name):
    manager = manager_for(layout, tmp_path)

    with pytest.raises(ValueError):
        await manager.restore_backup(name, ["config"])
    with pytest.raises(ValueError):
        await manager.delete_backup(name)


async def test_a_missing_backup_is_reported(layout, tmp_path):
    manager = manager_for(layout, tmp_path)

    assert not await manager.delete_backup("jellynouncer_backup_manual_20261130_120000.tar.gz")
    with pytest.raises(FileNotFoundError):
        await manager.restore_backup("jellynouncer_backup_manual_20261130_120000.tar.gz", ["config"])


async def test_pruning_keeps_the_newest_backups(layout, tmp_path):
    manager = manager_for(layout, tmp_path, max_backups=3)
    created = [(await manager.create_backup(components=["config"]))["filename"] for _ in range(5)]

    removed = await manager.cleanup_old_backups()

    assert sorted(removed) == sorted(created[:2])
    assert sorted(listed["filename"] for listed in await manager.list_backups()) == sorted(created[2:])


async def test_the_schedule_runs_only_while_backups_are_enabled_and_scheduled(layout, tmp_path):
    manager = manager_for(layout, tmp_path, enabled=False)
    await manager.start_scheduler()
    assert manager.scheduler_task is None

    manager.apply_settings(BackupConfig(backup_dir=str(tmp_path / "backups"), enabled=True, schedule="daily"))
    await manager.start_scheduler()
    assert manager.scheduler_task is not None and not manager.scheduler_task.done()

    manager.apply_settings(BackupConfig(backup_dir=str(tmp_path / "backups"), enabled=True, schedule="disabled"))
    await manager.start_scheduler()
    assert manager.scheduler_task is None


def test_the_next_backup_is_at_the_configured_local_time(layout, tmp_path):
    early = datetime.now().replace(hour=1, minute=0, second=0, microsecond=0)
    late = early.replace(hour=3)
    manager = manager_for(layout, tmp_path, schedule="daily", backup_time="02:00")

    assert manager.next_backup_time(early).replace(tzinfo=None) == early.replace(hour=2)
    assert manager.next_backup_time(late).replace(tzinfo=None) == early.replace(hour=2) + timedelta(days=1)

    manager.apply_settings(BackupConfig(backup_dir=str(tmp_path / "backups"), schedule="weekly", backup_time="02:00"))
    weekly = manager.next_backup_time(late).replace(tzinfo=None)
    assert weekly.weekday() == 6 and weekly.hour == 2 and timedelta(0) < weekly - late <= timedelta(days=7)

    manager.apply_settings(BackupConfig(backup_dir=str(tmp_path / "backups"), schedule="hourly"))
    assert manager.next_backup_time(late.replace(minute=25)).replace(tzinfo=None) == late.replace(hour=4)


async def test_the_backup_endpoints_create_list_restore_and_delete(layout, tmp_path, monkeypatch):
    manager = manager_for(layout, tmp_path)
    monkeypatch.setattr(web_api.web_service, "backup_manager", manager)

    created = await web_api.create_backup(description="before an upgrade", current_user=None)
    name = created["backup"]["filename"]
    assert [listed["filename"] for listed in (await web_api.list_backups(current_user=None))["backups"]] == [name]

    restored = await web_api.restore_backup(name, components=["config"], current_user=None)
    assert restored["restored_components"] == ["config"] and restored["pre_restore_backup"] != name

    with pytest.raises(web_api.HTTPException) as refused:
        await web_api.delete_backup("../config", current_user=None)
    assert refused.value.status_code == 400
    assert (await web_api.delete_backup(name, current_user=None))["success"]
    with pytest.raises(web_api.HTTPException) as missing:
        await web_api.delete_backup(name, current_user=None)
    assert missing.value.status_code == 404

    tested = await web_api.test_backup(current_user=None)
    assert tested["success"] and len(await manager.list_backups()) == 1


@pytest.fixture
def config_file(tmp_path, monkeypatch, layout):
    for name in ENV_OVERRIDES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(web_api.web_service, "config", None)
    config = json.loads((ROOT / "config" / "config.json").read_text(encoding="utf-8"))
    config["jellyfin"].update(server_url="http://jellyfin:8096", api_key="jf-key", user_id="user-1")
    config["database"]["path"] = str(tmp_path / "data" / "jellyfin_items.db")
    config["templates"]["directory"] = str(ROOT / "templates")
    config["backup"]["backup_dir"] = str(tmp_path / "backups")
    path = tmp_path / "config" / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


async def test_backup_settings_are_validated_saved_and_applied(config_file, layout, tmp_path, monkeypatch):
    stored = json.loads(config_file.read_text(encoding="utf-8"))
    manager = manager_for(layout, tmp_path)
    monkeypatch.setattr(web_api.web_service, "backup_manager", manager)
    await manager.start_scheduler()

    with pytest.raises(web_api.HTTPException) as rejected:
        await web_api.update_backup_config(config={"schedule": "daily", "surprise": True}, current_user=None)
    assert rejected.value.status_code == 422
    assert json.loads(config_file.read_text(encoding="utf-8")) == stored

    saved = await web_api.update_backup_config(config={"schedule": "disabled"}, current_user=None)

    assert saved["config"]["schedule"] == "disabled"
    assert json.loads(config_file.read_text(encoding="utf-8"))["backup"]["schedule"] == "disabled"
    assert manager.settings.schedule == "disabled" and manager.scheduler_task is None
