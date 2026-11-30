"""Logs name a Discord webhook by its id; the token in its URL never reaches a log."""
import re
from pathlib import Path

from jellynouncer import discord_services
from jellynouncer.discord_services import webhook_label


def test_a_webhook_is_logged_by_its_id():
    assert webhook_label("https://discord.com/api/webhooks/123456/secret-token") == "webhook 123456"
    assert webhook_label(None) == "webhook"


def test_no_log_call_formats_a_webhook_url():
    source = Path(discord_services.__file__).read_text(encoding="utf-8")

    assert not re.search(r"logger\.\w+\(f[\"'][^\"'\n]*\{webhook_url\}", source)
