"""The webhook service's health check counts the Discord webhooks that are enabled and have a URL."""
from jellynouncer.config_models import DiscordConfig, WebhookConfig
from jellynouncer.discord_services import DiscordNotifier


async def test_health_counts_the_enabled_discord_webhooks(service):
    service.discord = DiscordNotifier(DiscordConfig(webhooks={
        "default": WebhookConfig(name="General", url="https://discord.com/api/webhooks/1/a", enabled=True),
        "movies": WebhookConfig(name="Movies", url="https://discord.com/api/webhooks/2/b", enabled=True),
        "tv": WebhookConfig(name="TV Shows", url="https://discord.com/api/webhooks/3/c", enabled=False),
    }))

    health = await service.health_check()

    assert health["components"]["discord"] == {"status": "healthy", "enabled_webhooks": 2}
