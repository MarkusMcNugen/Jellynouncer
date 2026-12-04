#!/usr/bin/env python3
"""
Backup Manager for Jellynouncer

Creates, lists, restores and deletes backups of:
- Configuration files (the config directory)
- Databases (the item database and the web interface database)
- Template files
- SSL certificates
- Log files

A backup is a .tar.gz archive, or a plain directory when compression is off, in the backup directory, named
jellynouncer_backup_<type>_<YYYYmmdd_HHMMSS>. A schedule creates them automatically, and old ones are pruned by
age and count.

Author: Mark Newton
Project: Jellynouncer
License: MIT
"""

import asyncio
import json
import re
import shutil
import sqlite3
import tarfile
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from jellynouncer.config_models import AppConfig, BackupConfig
from jellynouncer.utils import get_logger
from jellynouncer.web_database import web_database_path

logger = get_logger("jellynouncer.backup")

COMPONENTS = ("config", "database", "templates", "ssl", "logs")

# The file in server.data_dir that holds the version that last started
VERSION_RECORD = "version"

# A backup's file or directory name; the type is manual, auto, pre-restore, pre-upgrade or test
BACKUP_NAME = re.compile(r"jellynouncer_backup_([a-z-]+)_\d{8}_\d{6}(?:_\d+)?(?:\.tar\.gz)?")

# Backups never pruned however old they are, newest first
KEEP_NEWEST = 3


@dataclass(frozen=True)
class BackupPaths:
    """Where each backed-up component lives."""
    config_dir: Path
    database: Path
    web_database: Path
    templates_dir: Path
    ssl_dir: Path
    logs_dir: Path


def _metadata(path: Path) -> Dict[str, Any]:
    """The backup_metadata.json at the top of a backup, a directory or a .tar.gz archive, or {} when it has none.
    In an archive this code writes it is the first file, so only the start of the archive is read."""
    try:
        if path.is_dir():
            record = path / "backup_metadata.json"
            return json.loads(record.read_text(encoding="utf-8")) if record.is_file() else {}
        with tarfile.open(path, "r:gz") as archive:
            for member in archive:
                if member.isfile() and member.name.count("/") == 1 and member.name.endswith("/backup_metadata.json"):
                    return json.loads(archive.extractfile(member).read().decode("utf-8"))
        return {}
    except (OSError, tarfile.TarError, ValueError) as e:
        logger.warning(f"Could not read the description of the backup {path.name}: {e}")
        return {}


def _size(path: Path) -> int:
    """Bytes in a file, or in every file under a directory; 0 when the path does not exist."""
    if path.is_file():
        return path.stat().st_size
    if path.is_dir():
        return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())
    return 0


def _copy_database(source: Path, target: Path) -> None:
    """Copies a SQLite database with SQLite's backup API, which reads a consistent snapshot while other
    connections write, and writes into a live database without replacing its file."""
    with closing(sqlite3.connect(source)) as source_db, closing(sqlite3.connect(target)) as target_db:
        source_db.backup(target_db)


class BackupManager:
    """Creates, restores and prunes backups, and runs the backup schedule."""

    def __init__(self, settings: BackupConfig, paths: BackupPaths):
        self.paths = paths
        self.scheduler_task: Optional[asyncio.Task] = None
        self.apply_settings(settings)

    def apply_settings(self, settings: BackupConfig) -> None:
        """Takes new backup settings; start_scheduler then applies the schedule."""
        self.settings = settings
        self.backup_dir = Path(settings.backup_dir)
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    def enabled_components(self) -> List[str]:
        """The components the settings include in a backup."""
        included = {
            "config": self.settings.backup_config,
            "database": self.settings.backup_database,
            "templates": self.settings.backup_templates,
            "ssl": self.settings.backup_ssl,
            "logs": self.settings.backup_logs,
        }
        return [name for name in COMPONENTS if included[name]]

    def _component_sources(self, component: str) -> List[Path]:
        if component == "database":
            return [self.paths.database, self.paths.web_database]
        return [{"config": self.paths.config_dir, "templates": self.paths.templates_dir,
                 "ssl": self.paths.ssl_dir, "logs": self.paths.logs_dir}[component]]

    def estimated_size(self) -> int:
        """Bytes the enabled components occupy now."""
        return sum(_size(path) for component in self.enabled_components() for path in self._component_sources(component))

    # ==================== Schedule ====================

    def next_backup_time(self, now: Optional[datetime] = None) -> datetime:
        """When the schedule next runs, in local time: on the next hour for hourly, at backup_time for daily,
        and at backup_time on Sunday for weekly."""
        now = now or datetime.now()
        if self.settings.schedule == "hourly":
            return (now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)).astimezone()
        hour, minute = map(int, self.settings.backup_time.split(":"))
        candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if self.settings.schedule == "weekly":
            candidate += timedelta(days=(6 - now.weekday()) % 7)
            if candidate <= now:
                candidate += timedelta(days=7)
        elif candidate <= now:
            candidate += timedelta(days=1)
        return candidate.astimezone()

    def is_scheduled(self) -> bool:
        """Whether automatic backups run."""
        return self.settings.enabled and self.settings.schedule != "disabled"

    async def start_scheduler(self) -> None:
        """Starts automatic backups when they are scheduled, replacing any running schedule."""
        await self.stop_scheduler()
        if self.is_scheduled():
            self.scheduler_task = asyncio.create_task(self._backup_scheduler())
            logger.info(f"Backup scheduler started ({self.settings.schedule})")
        else:
            logger.info("Automatic backups are off")

    async def stop_scheduler(self) -> None:
        """Stops automatic backups."""
        if self.scheduler_task:
            self.scheduler_task.cancel()
            try:
                await self.scheduler_task
            except asyncio.CancelledError:
                pass
            self.scheduler_task = None

    async def _backup_scheduler(self) -> None:
        while True:
            next_run = self.next_backup_time()
            logger.info(f"Next backup scheduled for {next_run.isoformat()}")
            await asyncio.sleep(max((next_run - datetime.now().astimezone()).total_seconds(), 0))
            try:
                backup = await self.create_backup(kind="auto")
                logger.info(f"Scheduled backup completed: {backup['filename']}")
                await self.cleanup_old_backups()
            except Exception as e:
                logger.error(f"Scheduled backup failed: {e}", exc_info=True)
                await asyncio.sleep(3600)

    # ==================== Backups ====================

    def backup_path(self, filename: str) -> Path:
        """The backup with this name in the backup directory. Raises ValueError for any other kind of name and
        FileNotFoundError when there is no such backup."""
        if not BACKUP_NAME.fullmatch(filename):
            raise ValueError(f"Not a backup name: {filename}")
        path = self.backup_dir / filename
        if not path.exists():
            raise FileNotFoundError(filename)
        return path

    def _describe(self, path: Path) -> Dict[str, Any]:
        return {
            "filename": path.name,
            "size": _size(path),
            "created_at": datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(),
            "type": BACKUP_NAME.fullmatch(path.name).group(1),
            "compressed": path.is_file(),
            "description": _metadata(path).get("description") or "",
        }

    async def list_backups(self) -> List[Dict[str, Any]]:
        """Every backup in the backup directory, newest first."""
        backups = [self._describe(path) for path in self.backup_dir.iterdir() if BACKUP_NAME.fullmatch(path.name)]
        return sorted(backups, key=lambda backup: backup["created_at"], reverse=True)

    async def create_backup(self, kind: str = "manual", description: str = "",
                            components: Optional[Iterable[str]] = None) -> Dict[str, Any]:
        """Writes a backup of the given components, or of the enabled ones, and returns its listing."""
        wanted = set(self.enabled_components() if components is None else components)
        return await asyncio.to_thread(self._create_backup, kind, description,
                                       [name for name in COMPONENTS if name in wanted])

    def _create_backup(self, kind: str, description: str, components: List[str]) -> Dict[str, Any]:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        name = f"jellynouncer_backup_{kind}_{stamp}"
        counter = 1
        while (self.backup_dir / name).exists() or (self.backup_dir / f"{name}.tar.gz").exists():
            counter += 1
            name = f"jellynouncer_backup_{kind}_{stamp}_{counter}"

        with tempfile.TemporaryDirectory(dir=self.backup_dir) as work:
            staging = Path(work) / name
            staging.mkdir()
            for component in components:
                if component == "database":
                    (staging / "database").mkdir()
                    for database in self._component_sources("database"):
                        if database.exists():
                            _copy_database(database, staging / "database" / database.name)
                else:
                    source = self._component_sources(component)[0]
                    if source.exists():
                        shutil.copytree(source, staging / component)
            metadata = {"created_at": datetime.now().astimezone().isoformat(), "type": kind,
                        "description": description, "components": components}
            (staging / "backup_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

            if self.settings.compress:
                target = self.backup_dir / f"{name}.tar.gz"
                with tarfile.open(target, "w:gz") as archive:
                    archive.add(staging, arcname=name)
            else:
                target = self.backup_dir / name
                shutil.move(str(staging), str(target))

        logger.info(f"Backup created: {target.name}")
        return self._describe(target)

    async def restore_backup(self, filename: str, components: Iterable[str]) -> Dict[str, Any]:
        """
        Restores the given components from a backup in the backup directory.

        Databases are written into the live database files with SQLite's backup API; the config, template, SSL
        and log directories get the backup's files written over theirs, and keep files the backup lacks.

        Returns:
            {"success", "restored", "errors"}: the components restored and an error line for each that failed

        Raises:
            ValueError: for a name that is not a backup name, or an archive without a single top directory
            FileNotFoundError: when there is no such backup
        """
        path = self.backup_path(filename)
        wanted = set(components)
        return await asyncio.to_thread(self._restore_backup, path, [name for name in COMPONENTS if name in wanted])

    def _restore_backup(self, path: Path, components: List[str]) -> Dict[str, Any]:
        restored: List[str] = []
        errors: List[str] = []
        with tempfile.TemporaryDirectory(dir=self.backup_dir) as work:
            if path.is_dir():
                root = path
            else:
                with tarfile.open(path, "r:gz") as archive:
                    archive.extractall(work, filter="data")
                tops = [item for item in Path(work).iterdir() if item.is_dir()]
                if len(tops) != 1:
                    raise ValueError(f"{path.name} does not hold a single backup directory")
                root = tops[0]

            for component in components:
                source = root / component
                if not source.exists():
                    continue
                try:
                    if component == "database":
                        for live in self._component_sources("database"):
                            if (source / live.name).exists():
                                live.parent.mkdir(parents=True, exist_ok=True)
                                _copy_database(source / live.name, live)
                    else:
                        target = self._component_sources(component)[0]
                        target.mkdir(parents=True, exist_ok=True)
                        shutil.copytree(source, target, dirs_exist_ok=True)
                    restored.append(component)
                except (OSError, sqlite3.Error) as e:
                    errors.append(f"{component}: {e}")

        logger.info(f"Restore from {path.name}: restored {restored}, errors {errors}")
        return {"success": not errors, "restored": restored, "errors": errors}

    async def delete_backup(self, filename: str) -> bool:
        """Deletes a backup in the backup directory; False when there is none by that name. Raises ValueError
        for a name that is not a backup name."""
        try:
            path = self.backup_path(filename)
        except FileNotFoundError:
            return False
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        logger.info(f"Backup deleted: {filename}")
        return True

    async def cleanup_old_backups(self) -> List[str]:
        """Deletes the backups past max_backups and those older than retention_days, keeping the newest three
        regardless; returns the deleted names."""
        cutoff = datetime.now().astimezone() - timedelta(days=self.settings.retention_days)
        removed = []
        for position, backup in enumerate(await self.list_backups()):
            if position < KEEP_NEWEST:
                continue
            if position < self.settings.max_backups and datetime.fromisoformat(backup["created_at"]) > cutoff:
                continue
            if await self.delete_backup(backup["filename"]):
                removed.append(backup["filename"])
        if removed:
            logger.info(f"Cleaned up {len(removed)} old backups")
        return removed

    async def get_statistics(self) -> Dict[str, Any]:
        """Counts, sizes, the newest backup and the next scheduled run."""
        backups = await self.list_backups()
        return {
            "total_backups": len(backups),
            "total_size": sum(backup["size"] for backup in backups),
            "latest_backup": backups[0] if backups else None,
            "next_scheduled": self.next_backup_time().isoformat() if self.is_scheduled() else None,
            "retention_days": self.settings.retention_days,
            "max_backups": self.settings.max_backups,
            "backup_directory": str(self.backup_dir),
            "schedule": self.settings.schedule,
            "enabled": self.settings.enabled,
        }


def backup_paths(config: AppConfig) -> BackupPaths:
    """Where each backed-up component of a configuration lives."""
    data_dir = Path(config.server.data_dir)
    return BackupPaths(
        config_dir=Path("config"),
        database=Path(config.database.path),
        web_database=web_database_path(data_dir),
        templates_dir=Path(config.templates.directory),
        ssl_dir=data_dir / "ssl",
        logs_dir=Path(config.server.log_dir),
    )


async def back_up_before_upgrade(config: AppConfig, version: str) -> Optional[Dict[str, Any]]:
    """
    On the first start of a version other than the one server.data_dir/version records, and with
    backup.auto_backup_before_upgrade on, backs up the components the backup settings include, before either
    service opens a database. An install without a library or web database is new and gets no backup. The version
    is recorded either way, and a backup that fails is logged and the start goes on.

    Returns the backup's listing, or None when none was taken.
    """
    data_dir = Path(config.server.data_dir)
    record = data_dir / VERSION_RECORD
    previous = record.read_text(encoding="utf-8").strip() if record.is_file() else None
    if previous == version:
        return None

    paths = backup_paths(config)
    backup = None
    if config.backup.auto_backup_before_upgrade and (paths.database.exists() or paths.web_database.exists()):
        description = f"Before the first start of {version}" + (f", upgrading from {previous}" if previous else "")
        try:
            backup = await BackupManager(config.backup, paths).create_backup("pre-upgrade", description)
            logger.info(f"Backed up before the first start of {version}: {backup['filename']}")
        except (OSError, sqlite3.Error, tarfile.TarError) as error:
            logger.error(f"The backup before the first start of {version} failed ({error}); starting without it")

    data_dir.mkdir(parents=True, exist_ok=True)
    record.write_text(version, encoding="utf-8")
    return backup
