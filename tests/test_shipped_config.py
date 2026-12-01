"""The shipped config.json gives a new install the defaults the models and the configuration guide document: each
setting it holds equals its model's default, apart from the Jellyfin connection it leaves for the user to fill in
and the four webhooks it names."""
import json
from pathlib import Path

from jellynouncer.config_models import AppConfig, ConfigurationValidator

ROOT = Path(__file__).resolve().parent.parent

# Settings the shipped file sets on purpose to something other than the model's default
SHIPPED_ON_PURPOSE = ("jellyfin.server_url", "jellyfin.api_key", "jellyfin.user_id", "discord.webhooks")


def differences(shipped: dict, defaults: dict, prefix: str = ""):
    """(dotted name, shipped value, default) for every setting the shipped file holds that differs from the
    default, or that no model defines."""
    for key, value in shipped.items():
        name = prefix + key
        if name in SHIPPED_ON_PURPOSE:
            continue
        if key not in defaults:
            yield name, value, "no such setting"
        elif isinstance(value, dict) and isinstance(defaults[key], dict):
            yield from differences(value, defaults[key], name + ".")
        elif value != defaults[key]:
            yield name, value, defaults[key]


def test_the_shipped_configuration_holds_the_model_defaults():
    shipped = json.loads((ROOT / "config" / "config.json").read_text(encoding="utf-8"))
    # The models' defaults, with the watched properties the validator fills in when a configuration leaves them out
    minimal = {"jellyfin": {"server_url": "http://jellyfin:8096", "api_key": "key", "user_id": "user"}, "discord": {}}
    ConfigurationValidator()._ensure_watch_changes_defaults(minimal)
    defaults = AppConfig(**minimal).model_dump()

    assert list(differences(shipped, defaults)) == []
