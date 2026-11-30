"""Configuration validation."""
import pytest
from pydantic import ValidationError

from jellynouncer.config_models import WebhookConfig, is_discord_webhook_url


@pytest.mark.parametrize("url", [
    "https://discord.com/api/webhooks/123456789/abcDEF_-123",
    "https://canary.discord.com/api/webhooks/123456789/abcDEF_-123",
    "https://ptb.discord.com/api/webhooks/123456789/abcDEF_-123",
    "https://discordapp.com/api/webhooks/123456789/abcDEF_-123",
    "https://discord.com/api/v10/webhooks/123456789/abcDEF_-123",
    "https://discord.com/api/webhooks/123456789/abcDEF_-123?thread_id=987654321",
    "https://discord.com/api/webhooks/123456789/abcDEF_-123/",
    "https://discord.com/api/webhooks/123456789/abcDEF_-123/slack",
])
def test_discord_webhook_urls_are_accepted(url):
    assert WebhookConfig(name="Movies", url=url, enabled=True).url == url


@pytest.mark.parametrize("url", [
    "http://discord.com/api/webhooks/123456789/abcDEF",
    "https://discord.com.evil.example/api/webhooks/123456789/abcDEF",
    "https://evil.example/https://discord.com/api/webhooks/123456789/abcDEF",
    "https://example.com/api/webhooks/123456789/abcDEF",
    "https://discord.com/api/webhooks/123456789/",
    "https://discord.com/api/webhooks/not-a-number/abcDEF",
    "http://169.254.169.254/latest/meta-data/",
])
def test_other_urls_are_rejected(url):
    assert not is_discord_webhook_url(url)
    with pytest.raises(ValidationError):
        WebhookConfig(name="Movies", url=url, enabled=True)


def test_the_logged_validation_message_does_not_repeat_the_url():
    url = "https://example.com/api/webhooks/123/secret-token"

    with pytest.raises(ValidationError) as error:
        WebhookConfig(name="Movies", url=url, enabled=True)

    messages = [detail["msg"] for detail in error.value.errors()]
    assert messages and all("secret-token" not in message for message in messages)


@pytest.mark.parametrize("url", [None, "", "   "])
def test_an_empty_url_means_no_webhook(url):
    assert WebhookConfig(name="Movies", url=url).url is None
