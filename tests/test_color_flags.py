"""Logging setup reads its two color settings from the configuration file's server section and never runs the
full configuration validation."""
import inspect
import json

import pytest

from jellynouncer import config_models, utils


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the configuration validation ran")

    monkeypatch.setattr(config_models.ConfigurationValidator, "load_and_validate_config", refuse)
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / "config"
    directory.mkdir()
    return directory


@pytest.mark.parametrize("content, flags", [
    ({"server": {"force_color_output": True, "disable_color_output": False}}, (True, False)),
    ({"server": {"disable_color_output": True}}, (False, True)),
    ({"jellyfin": {}}, (False, False)),
    (["not", "an", "object"], (False, False)),
])
def test_the_color_flags_come_from_the_server_section(config_dir, content, flags):
    (config_dir / "config.json").write_text(json.dumps(content), encoding="utf-8")

    assert utils.configured_color_flags() == flags


def test_a_missing_or_unreadable_file_means_no_color_settings(config_dir):
    assert utils.configured_color_flags() == (False, False)

    (config_dir / "config.json").write_text("{not json", encoding="utf-8")

    assert utils.configured_color_flags() == (False, False)


def test_logging_setup_never_runs_the_configuration_validation():
    assert "load_and_validate_config" not in inspect.getsource(utils)
