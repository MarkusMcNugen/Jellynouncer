"""Delivery to Discord: a notification Discord rate limits is queued rather than dropped; the queue processor keeps
other notifications moving while one waits out its retry backoff, drops a notification Discord refuses for good
without retrying it, and never blocks on its own full queue; Retry-After may be decimal seconds."""
import asyncio
import time

from jellynouncer.config_models import DiscordConfig, WebhookConfig
from jellynouncer.discord_services import DiscordNotifier, embed_text_length, fit_discord_limits, retry_after_seconds

URL_A = "https://discord.com/api/webhooks/1/a"
URL_B = "https://discord.com/api/webhooks/2/b"


def notifier_answering(outcomes, maxsize=0):
    """A notifier whose webhook requests are answered in order from outcomes, a dict of URL to a list of answers;
    each body it takes is recorded by title in notifier.sent."""
    notifier = DiscordNotifier(DiscordConfig(webhooks={
        "default": WebhookConfig(name="General", url=URL_A, enabled=True)}))
    notifier.notification_queue = asyncio.Queue(maxsize=maxsize)
    notifier.sent = []
    notifier.requests = 0

    async def answer(webhook_url, data):
        notifier.requests += 1
        outcome = outcomes[webhook_url].pop(0)
        if outcome == "sent":
            notifier.sent.append(data["title"])
        return outcome

    notifier.send_webhook = answer
    return notifier


def queued(url, title):
    return {"webhook_url": url, "data": {"title": title}, "item_name": title, "retry_count": 0,
            "queued_at": time.time()}


async def process_until(notifier, done, timeout=3.0):
    """Runs the queue processor until done() holds, failing after timeout seconds."""
    processor = asyncio.create_task(notifier._process_notification_queue())
    try:
        deadline = time.monotonic() + timeout
        while not done():
            assert time.monotonic() < deadline, "the queue processor did not get there in time"
            await asyncio.sleep(0.05)
    finally:
        processor.cancel()
        await asyncio.gather(processor, return_exceptions=True)


async def test_a_notification_discord_rate_limits_is_queued_not_dropped():
    notifier = notifier_answering({URL_A: ["rate_limited"]})

    result = await notifier._deliver(URL_A, {"embeds": [{"title": "Heat"}]}, "Heat")

    assert (result["success"], result.get("queued")) == (True, True)
    assert notifier.notification_queue.qsize() == 1


async def test_a_notification_waiting_out_its_retry_backoff_does_not_hold_up_the_others():
    notifier = notifier_answering({URL_A: ["retry", "sent"], URL_B: ["sent"]})
    notifier.notification_queue.put_nowait(queued(URL_A, "Heat"))
    notifier.notification_queue.put_nowait(queued(URL_B, "Ronin"))

    await process_until(notifier, lambda: "Ronin" in notifier.sent)

    assert notifier.queue_stats["total_retried"] == 1


async def test_a_notification_discord_refuses_for_good_is_dropped_without_retries():
    notifier = notifier_answering({URL_A: ["failed"]})
    notifier.notification_queue.put_nowait(queued(URL_A, "Heat"))

    await process_until(notifier, lambda: notifier.queue_stats["total_failed"] == 1)

    assert (notifier.requests, notifier.notification_queue.qsize()) == (1, 0)


async def test_a_retry_that_finds_the_queue_full_is_dropped_instead_of_blocking_the_processor():
    notifier = notifier_answering({URL_B: ["sent"]}, maxsize=1)

    async def fill_the_queue_then_fail(webhook_url, data):
        if webhook_url == URL_A:
            notifier.notification_queue.put_nowait(queued(URL_B, "Ronin"))
            return "retry"
        notifier.sent.append(data["title"])
        return "sent"

    notifier.send_webhook = fill_the_queue_then_fail
    notifier.notification_queue.put_nowait(queued(URL_A, "Heat"))

    await process_until(notifier, lambda: "Ronin" in notifier.sent)

    assert notifier.queue_stats["total_failed"] == 1


def test_retry_after_may_be_decimal_seconds():
    assert (retry_after_seconds("1.5"), retry_after_seconds("2"), retry_after_seconds(None)) == (1.5, 2.0, 60.0)


async def test_a_message_over_discords_limits_is_cut_to_fit_and_sent():
    notifier = DiscordNotifier(DiscordConfig(webhooks={
        "default": WebhookConfig(name="General", url=URL_A, enabled=True)}))
    sent = []

    async def send_webhook(webhook_url, data):
        sent.append(data)
        return "sent"

    notifier.send_webhook = send_webhook
    group = {"title": "T" * 300, "description": "x" * 5000,
             "fields": [{"name": f"Item {n}", "value": "y" * 1500} for n in range(30)]}

    result = await notifier._deliver(URL_A, {"embeds": [group]}, "a group of 30")

    [embed] = sent[0]["embeds"]
    assert result["success"]
    assert (len(embed["title"]), len(embed["description"])) <= (256, 4096)
    assert len(embed["fields"]) <= 25 and all(len(field["value"]) <= 1024 for field in embed["fields"])
    assert embed_text_length(embed) <= 6000


def test_a_message_within_discords_limits_is_sent_as_it_is():
    body = {"embeds": [{"title": "Heat", "description": "A heist film.", "fields": [{"name": "Year", "value": "1995"}]}],
            "username": "Jellynouncer"}

    assert fit_discord_limits(body) == body
