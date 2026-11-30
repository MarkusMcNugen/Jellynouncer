"""DiscordNotifier routing, template choice and grouping, with webhook delivery recorded instead of sent."""
import asyncio
import shutil
from pathlib import Path

import pytest

from jellynouncer.config_models import DiscordConfig, TemplatesConfig, WebhookConfig
from jellynouncer.discord_services import DiscordNotifier, ThumbnailManager
from jellynouncer.media_models import MediaItem
from jellynouncer.template_files import create_template_environment

SHIPPED_TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
DEFAULT_URL = "https://discord.com/api/webhooks/1/default"
MOVIES_URL = "https://discord.com/api/webhooks/2/movies"
NOTIFIERS = []


@pytest.fixture(autouse=True)
async def flush_notifiers_after_each_test():
    """Sends what a test left waiting, so no batch timer outlives the test's event loop."""
    yield
    while NOTIFIERS:
        await NOTIFIERS.pop().flush_all_batches()


def make_notifier(grouping=None, webhooks=None, templates_dir=SHIPPED_TEMPLATES, templates_config=None):
    configured = webhooks or {
        "default": WebhookConfig(name="General", url=DEFAULT_URL, enabled=True, grouping=grouping or {}),
    }
    notifier = DiscordNotifier(DiscordConfig(webhooks=configured))
    notifier.thumbnail_manager = ThumbnailManager("http://jellyfin.local")
    notifier.template_dir = str(templates_dir)
    notifier.jinja_env = create_template_environment(templates_dir)
    notifier.templates_config = templates_config
    notifier.notification_queue = asyncio.Queue()
    notifier.sent = []

    async def no_thumbnail(**_):
        return None

    async def record(webhook_url, data):
        notifier.sent.append((webhook_url, data))
        return "sent"

    notifier.thumbnail_manager.get_thumbnail_url = no_thumbnail
    notifier.send_webhook = record
    NOTIFIERS.append(notifier)
    return notifier


def movie(name="Heat", item_id=None):
    return MediaItem(item_id=item_id or name, name=name, item_type="Movie", year=1995, video_height=2160)


def episode(name="Pilot"):
    return MediaItem(item_id=name, name=name, item_type="Episode", series_name="Severance",
                     season_number=1, episode_number=1)


def titles(notifier):
    return [data["embeds"][0]["title"] for _, data in notifier.sent]


async def test_without_grouping_each_item_is_sent_at_once():
    notifier = make_notifier()

    await notifier.send_notification(movie("Heat"), "new_item")
    await notifier.send_notification(movie("Ronin"), "new_item")

    assert len(notifier.sent) == 2
    assert "Heat" in titles(notifier)[0] and "Ronin" in titles(notifier)[1]


@pytest.mark.parametrize("mode", ["event", "type", "all", "by_event", "content_type", "grouped", "both", "smart"])
async def test_a_grouping_mode_sends_one_message_when_the_batch_is_full(mode):
    notifier = make_notifier(grouping={"mode": mode, "delay_minutes": 5, "max_items": 3})

    results = [await notifier.send_notification(movie(name), "new_item") for name in ("Heat", "Ronin", "Thief")]

    assert [r["batched"] for r in results] == [True, True, True]
    assert len(notifier.sent) == 1
    assert "3" in titles(notifier)[0]


async def test_a_single_waiting_item_is_sent_with_the_individual_template():
    notifier = make_notifier(grouping={"mode": "all", "delay_minutes": 5, "max_items": 25})

    await notifier.send_notification(movie("Heat"), "new_item")
    assert notifier.sent == []
    await notifier.flush_all_batches()

    assert len(notifier.sent) == 1
    assert titles(notifier)[0].startswith("🆕🎬") and "Heat" in titles(notifier)[0]


async def test_by_type_keeps_categories_apart():
    notifier = make_notifier(grouping={"mode": "type", "delay_minutes": 5, "max_items": 25})

    for item in (movie("Heat"), movie("Ronin"), episode("Pilot"), episode("Good News About Hell")):
        await notifier.send_notification(item, "new_item")
    assert notifier.pending_batch_counts() == {"new_items": 4, "upgraded_items": 0}
    await notifier.flush_all_batches()

    assert sorted(titles(notifier)) == ["🎬 New Movies Added (2)", "📺 New TV Content Added (2)"]


async def test_new_and_upgraded_items_are_batched_separately():
    notifier = make_notifier(grouping={"mode": "all", "delay_minutes": 5, "max_items": 25})
    change = [{"type": "resolution", "field": "video_height", "old_value": 1080, "new_value": 2160,
               "description": "Resolution changed from 1080p to 2160p"}]

    for name in ("Heat", "Ronin"):
        await notifier.send_notification(movie(name), "new_item")
    for name in ("Thief", "Collateral"):
        await notifier.send_notification(movie(name), "upgraded_item", change)
    await notifier.flush_all_batches()

    assert sorted(titles(notifier)) == ["⬆️ 2 Items Upgraded in Jellyfin", "🆕 2 New Items Added to Jellyfin"]


async def test_flushing_every_batch_leaves_no_delay_timer_running():
    notifier = make_notifier(grouping={"mode": "type", "delay_minutes": 5, "max_items": 25})
    for item in (movie("Heat"), episode("Pilot")):
        await notifier.send_notification(item, "new_item")
    timers = set(notifier._batch_timers)

    await notifier.flush_all_batches()

    assert len(timers) == 2 and all(timer.done() for timer in timers)


async def test_a_batch_is_sent_when_its_delay_ends():
    notifier = make_notifier(grouping={"mode": "all", "delay_minutes": 0.001, "max_items": 25})

    await notifier.send_notification(movie("Heat"), "new_item")
    await notifier.send_notification(movie("Ronin"), "new_item")
    await asyncio.sleep(0.5)

    assert titles(notifier) == ["🆕 2 New Items Added to Jellyfin"]
    assert notifier.pending_batch_counts() == {"new_items": 0, "upgraded_items": 0}


async def test_deletions_use_the_deleted_template_and_are_never_grouped():
    notifier = make_notifier(grouping={"mode": "all", "delay_minutes": 5, "max_items": 25})

    result = await notifier.send_notification(movie("Heat"), "deleted_item")

    assert not result.get("batched")
    assert len(notifier.sent) == 1
    assert titles(notifier)[0].startswith("🗑️")


async def test_the_configured_template_is_used(tmp_path):
    (tmp_path / "custom.j2").write_text('{"embeds": [{"title": "custom {{ item.name }}"}]}', encoding="utf-8")
    config = TemplatesConfig(directory=str(tmp_path), new_item_template="custom.j2")
    notifier = make_notifier(templates_dir=tmp_path, templates_config=config)

    await notifier.send_notification(movie("Heat"), "new_item")

    assert titles(notifier) == ["custom Heat"]


async def test_a_broken_configured_template_falls_back_to_the_shipped_one(tmp_path):
    shutil.copy(SHIPPED_TEMPLATES / "new_item.j2", tmp_path / "new_item.j2")
    (tmp_path / "broken.j2").write_text('{"embeds": [{{ ( {% set x = 1 %} ) }}]}', encoding="utf-8")
    config = TemplatesConfig(directory=str(tmp_path), new_item_template="broken.j2")
    notifier = make_notifier(templates_dir=tmp_path, templates_config=config)

    await notifier.send_notification(movie("Heat"), "new_item")

    assert titles(notifier)[0].startswith("🆕🎬")


async def test_routing_prefers_the_type_webhook_then_the_default():
    webhooks = {
        "default": WebhookConfig(name="General", url=DEFAULT_URL, enabled=True),
        "movies": WebhookConfig(name="Movies", url=MOVIES_URL, enabled=True),
    }
    notifier = make_notifier(webhooks=webhooks)

    await notifier.send_notification(movie("Heat"), "new_item")
    await notifier.send_notification(episode("Pilot"), "new_item")

    assert [url for url, _ in notifier.sent] == [MOVIES_URL, DEFAULT_URL]


async def test_a_result_names_the_webhook_it_was_routed_to():
    webhooks = {
        "default": WebhookConfig(name="General", url=DEFAULT_URL, enabled=True),
        "movies": WebhookConfig(name="Movies", url=MOVIES_URL, enabled=True),
    }
    notifier = make_notifier(webhooks=webhooks)

    movie_result = await notifier.send_notification(movie("Heat"), "new_item")
    episode_result = await notifier.send_notification(episode("Pilot"), "new_item")

    assert (movie_result["webhook_name"], episode_result["webhook_name"]) == ("movies", "default")


async def test_grouping_follows_the_webhook_that_is_used():
    webhooks = {
        "default": WebhookConfig(name="General", url=DEFAULT_URL, enabled=True,
                                 grouping={"mode": "all", "delay_minutes": 5, "max_items": 25}),
        "movies": WebhookConfig(name="Movies", url=MOVIES_URL, enabled=False),
    }
    notifier = make_notifier(webhooks=webhooks)

    result = await notifier.send_notification(movie("Heat"), "new_item")

    assert result["batched"] and result["webhook_url"] == DEFAULT_URL
