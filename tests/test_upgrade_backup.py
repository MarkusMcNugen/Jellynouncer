"""The first start of a new version backs up before anything migrates: an install with data gets a pre-upgrade backup
and the version is recorded; the version already recorded, a new install, or the setting off take none; and a backup
that fails is logged while the start goes on."""
import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from jellynouncer import backup_manager
from jellynouncer.backup_manager import BackupManager, back_up_before_upgrade
from jellynouncer.config_models import BackupConfig


@pytest.fixture
def install(tmp_path, monkeypatch):
    """The settings of an install in a temporary working directory that holds its config folder; with_data() gives
    it a library database."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "config.json").write_text("{}", encoding="utf-8")
    data = tmp_path / "data"
    return SimpleNamespace(
        server=SimpleNamespace(data_dir=str(data), log_dir=str(tmp_path / "logs")),
        database=SimpleNamespace(path=str(data / "jellyfin_items.db")),
        templates=SimpleNamespace(directory=str(tmp_path / "templates")),
        backup=BackupConfig(backup_dir=str(tmp_path / "backups")),
    )


def with_data(config) -> None:
    path = Path(config.database.path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE items (id TEXT)")
        db.commit()


def backups(config) -> list:
    directory = Path(config.backup.backup_dir)
    return sorted(path.name for path in directory.iterdir()) if directory.is_dir() else []


def recorded(config) -> str:
    return (Path(config.server.data_dir) / "version").read_text(encoding="utf-8")


@pytest.mark.parametrize("previous", [None, "1.9.0"])
async def test_an_upgrade_backs_up_and_records_the_new_version(install, previous):
    with_data(install)
    if previous:
        (Path(install.server.data_dir) / "version").write_text(previous, encoding="utf-8")

    backup = await back_up_before_upgrade(install, "2.0.0")

    assert backup["type"] == "pre-upgrade"
    assert backups(install) == [backup["filename"]]
    assert recorded(install) == "2.0.0"


async def test_the_version_already_recorded_takes_no_backup(install):
    with_data(install)
    await back_up_before_upgrade(install, "2.0.0")
    first = backups(install)

    assert await back_up_before_upgrade(install, "2.0.0") is None
    assert backups(install) == first


async def test_a_new_install_records_the_version_without_a_backup(install):
    assert await back_up_before_upgrade(install, "2.0.0") is None

    assert (backups(install), recorded(install)) == ([], "2.0.0")


async def test_with_the_setting_off_no_backup_is_taken(install):
    with_data(install)
    install.backup = BackupConfig(backup_dir=install.backup.backup_dir, auto_backup_before_upgrade=False)

    assert await back_up_before_upgrade(install, "2.0.0") is None

    assert (backups(install), recorded(install)) == ([], "2.0.0")


async def test_a_backup_that_fails_is_logged_and_the_start_goes_on(install, monkeypatch):
    with_data(install)

    async def full_disk(self, kind="manual", description="", components=None):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(BackupManager, "create_backup", full_disk)
    messages = []
    handler = logging.Handler(logging.ERROR)
    handler.emit = lambda record: messages.append(record.getMessage())
    backup_manager.logger.addHandler(handler)
    try:
        result = await back_up_before_upgrade(install, "2.0.0")
    finally:
        backup_manager.logger.removeHandler(handler)

    assert result is None
    assert recorded(install) == "2.0.0"
    assert any("No space left on device" in message for message in messages)
