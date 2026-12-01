"""Every place that states Jellynouncer's version states the one the changelog's newest entry names."""
import json
import re
from pathlib import Path

import yaml

import jellynouncer
from jellynouncer import web_api, webhook_api

ROOT = Path(__file__).resolve().parent.parent


def newest_changelog_version():
    """The version of the changelog's first entry, from a heading such as '## 2.0.0 - 2026-11-30'."""
    return re.search(r"^## (\d+\.\d+\.\d+)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M).group(1)


def test_every_stated_version_is_the_newest_changelog_entry():
    version = newest_changelog_version()
    labels = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]["jellynouncer"]["labels"]

    assert jellynouncer.__version__ == version
    assert json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"] == version
    assert json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))["version"] == version
    assert f"com.jellynouncer.version={version}" in labels
    assert webhook_api.app.version == web_api.app.version == version
