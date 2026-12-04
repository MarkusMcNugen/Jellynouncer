"""A grouped notification goes out in as many posts as Discord's limits need, each as full as fits and numbered when
there is more than one, with every item in exactly one post; the limits check measures what Discord measures, and a
post that cannot be split is cut to fit."""
import asyncio
import json
from pathlib import Path

import pytest

from jellynouncer.config_models import DiscordConfig, WebhookConfig
from jellynouncer.discord_limits import TOTAL, clamped, embed_characters, fit_problems
from jellynouncer.discord_services import DiscordNotifier, ThumbnailManager
from jellynouncer.media_models import MediaItem
from jellynouncer.template_files import create_template_environment

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
NOTIFIERS = []


@pytest.fixture(autouse=True)
async def flush_notifiers_after_each_test():
    """Sends what a test left waiting, so no batch timer outlives the test's event loop."""
    yield
    while NOTIFIERS:
        await NOTIFIERS.pop().flush_all_batches()


def grouping_notifier(mode):
    notifier = DiscordNotifier(DiscordConfig(webhooks={"default": WebhookConfig(
        name="General", url="https://discord.com/api/webhooks/1/default", enabled=True,
        grouping={"mode": mode, "delay_minutes": 60, "max_items": 500})}))
    notifier.thumbnail_manager = ThumbnailManager("http://jellyfin.local")
    notifier.template_dir = str(TEMPLATES)
    notifier.jinja_env = create_template_environment(TEMPLATES)
    notifier.notification_queue = asyncio.Queue()
    notifier.sent = []

    async def no_thumbnail(**_):
        return None

    async def record(webhook_url, data, uploads=()):
        notifier.sent.append(data)
        return "sent"

    notifier.thumbnail_manager.get_thumbnail_url = no_thumbnail
    notifier.send_webhook = record
    NOTIFIERS.append(notifier)
    return notifier


def film(number):
    return MediaItem(item_id=f"film{number}", name=f"Film #{number:02d} with a fairly long title", item_type="Movie",
                     year=2000 + number % 25, video_width=1920, video_height=800, critic_rating=50 + number % 50,
                     server_name="Home")


async def grouped_posts_for(mode, count):
    notifier = grouping_notifier(mode)
    for number in range(count):
        await notifier.send_notification(film(number), "new_item")
    await notifier.flush_all_batches()
    return notifier.sent


@pytest.mark.parametrize("mode", ["event", "type", "all"])
async def test_a_group_too_big_for_one_post_goes_out_in_numbered_posts_that_each_fit(mode):
    posts = await grouped_posts_for(mode, 60)
    text = "\n".join(json.dumps(post, ensure_ascii=False) for post in posts)

    assert len(posts) > 1
    assert [fit_problems(post) for post in posts] == [[] for _ in posts]
    assert [post["embeds"][0]["title"].endswith(f"({number} of {len(posts)})") for number, post in enumerate(posts, 1)]\
        == [True] * len(posts)
    assert [text.count(f"Film #{number:02d} with") for number in range(60)] == [1] * 60


async def test_a_group_that_fits_one_post_is_one_post_without_a_number():
    posts = await grouped_posts_for("event", 3)

    assert len(posts) == 1
    assert "of" not in posts[0]["embeds"][0]["title"]


def test_the_limits_check_names_each_limit_a_post_breaks():
    payload = {"embeds": [{"title": "t" * 257, "description": "d" * 10,
                           "fields": [{"name": "n", "value": "v" * 1025} for _ in range(26)]}]}

    problems = fit_problems(payload)

    assert "embed 1 title: 257, over 256" in problems
    assert "embed 1 fields: 26, over 25" in problems
    assert "embed 1 field 1 value: 1025, over 1024" in problems
    assert any(problem.endswith(f"in all, over {TOTAL}") for problem in problems)
    assert fit_problems({"embeds": [{"title": "Fine", "fields": [{"name": "a", "value": "b"}]}]}) == []


def test_a_post_that_cannot_be_split_is_cut_to_fit():
    payload = {"embeds": [{"title": "t" * 300, "description": "d" * 5000,
                           "fields": [{"name": "n" * 300, "value": "v" * 1100} for _ in range(30)]}]}

    cut = clamped(payload)

    assert fit_problems(cut) == []
    assert embed_characters(cut["embeds"][0]) <= TOTAL
    assert cut["embeds"][0]["title"].endswith("…")
