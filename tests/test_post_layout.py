"""The shipped posts' layout: every footer names the Jellyfin server, also when a webhook does not; an upgrade that
shows its resolution change shows no separate quality now; a grouped episode is headed by its series and number with
its title below; every "Label: value" line has a value after its colon, and status lists start each line with the
status mark."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from jellynouncer.config_models import DatabaseConfig, NotificationsConfig
from jellynouncer.media_models import MediaItem
from jellynouncer.notification_groups import group_variables
from jellynouncer.template_files import create_template_environment
from jellynouncer.template_samples import (SAMPLE_CHANGES, common_variables, group_context, sample_item,
                                           server_status_context)
from jellynouncer.webhook_models import WebhookPayload

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
ITEM_TEMPLATES = [path.name for path in sorted(TEMPLATES.glob("*.j2")) if path.name != "server_status.j2"]
GROUPED = ["new_items_by_event.j2", "new_items_by_type.j2", "new_items_grouped.j2",
           "upgraded_items_by_event.j2", "upgraded_items_by_type.j2", "upgraded_items_grouped.j2"]
ENVIRONMENT = create_template_environment(TEMPLATES)


def render(name, variables):
    return json.loads(ENVIRONMENT.get_template(name).render(**variables))["embeds"][0]


def text_of(post):
    return "\n".join([post.get("description") or ""] + [f"{field['name']}\n{field['value']}" for field in post["fields"]])


def action_of(name):
    return "upgraded_item" if name.startswith("upgraded") else "deleted_item" if name.startswith("deleted") else "new_item"


@pytest.mark.parametrize("name", ITEM_TEMPLATES)
def test_every_item_footer_starts_with_the_servers_name(name):
    action, item = action_of(name), sample_item("Movie")
    variables = (group_context(action, [item, sample_item("Movie", name="Dune: Part Two")]) if name in GROUPED else
                 common_variables(action, item, SAMPLE_CHANGES if action == "upgraded_item" else []))

    assert render(name, variables)["footer"]["text"].split(" • ")[0] == "Example Jellyfin Server"


def test_the_server_status_footer_names_the_server_online_and_offline():
    online = render("server_status.j2", {**server_status_context(True), "server_name": "Home"})
    offline = render("server_status.j2", {**server_status_context(False), "server_name": "Home", "next_check": 1796111000})

    assert online["footer"]["text"] == offline["footer"]["text"] == "Home"


def test_the_offline_post_gives_each_label_a_value():
    lines = render("server_status.j2", {**server_status_context(False), "next_check": 1796111000})["description"].split("\n")

    assert "⏰ **Next check**: <t:1796111000:t>" in lines
    assert "⏸️ **Notifications**: Paused" in lines
    assert not [line for line in lines if "resume when" in line or ": in " in line]


def test_the_parts_list_starts_each_line_with_its_status_and_counts_plainly():
    context = server_status_context(True)
    context["health_data"]["components"]["discord"]["enabled_webhooks"] = 1
    context["health_data"]["components"]["database"]["total_items"] = 101006
    parts = next(field["value"] for field in render("server_status.j2", context)["fields"] if field["name"] == "📊 Parts")

    assert parts.split("\n") == ["✅ **Jellyfin**: Healthy", "✅ **Database**: Healthy (101,006 items)",
                                 "✅ **Discord**: 1 webhook", "✅ **Metadata**: On"]


async def test_the_online_post_counts_the_webhooks_the_health_check_reports(service):
    async def connected():
        return True

    async def system_info():
        return {"ServerName": "Home", "Version": "10.11.0"}

    service.jellyfin.is_connected = connected
    service.jellyfin.get_system_info = system_info
    service.discord.get_webhook_status = lambda: {"configured_webhooks": 1}
    context = {**server_status_context(True), "health_data": await service.health_check()}

    parts = next(field["value"] for field in render("server_status.j2", context)["fields"] if field["name"] == "📊 Parts")

    assert "✅ **Discord**: 1 webhook" in parts.split("\n")


@pytest.mark.parametrize("name", ["upgraded_item.j2", "upgraded_item-full.j2", "upgraded_item-compact.j2"])
def test_an_upgrade_showing_its_resolution_change_shows_no_quality_now(name):
    def quality_now(changes):
        post = render(name, common_variables("upgraded_item", sample_item("Movie"), changes))
        return [field["name"] for field in post["fields"] if "Quality now" in field["name"] or "New quality" in field["name"]]

    assert quality_now(SAMPLE_CHANGES) == []
    assert quality_now(SAMPLE_CHANGES[1:]) != []


@pytest.mark.parametrize("name", [name for name in GROUPED if name.startswith("upgraded")])
def test_a_grouped_upgrade_shows_the_resolution_now_only_without_a_resolution_change(name):
    def post_text(changes):
        variables = common_variables("upgraded_item", sample_item("Movie"), changes)
        variables.update(group_variables([("upgraded_item", sample_item("Movie"), changes)]))
        return text_of(render(name, variables))

    assert "Now: " not in post_text(SAMPLE_CHANGES)
    assert "Now: 4K" in post_text(SAMPLE_CHANGES[1:])


@pytest.mark.parametrize("name", GROUPED)
def test_a_grouped_episode_is_headed_by_its_series_and_number_with_its_title_below(name):
    episodes = [sample_item("Episode"), sample_item("Episode", name="The Bells", episode_number=5)]
    text = text_of(render(name, group_context(action_of(name), episodes)))

    assert text.index("Game of Thrones S08E03") < text.index("The Long Night")
    assert "Episode: The Long Night" not in text


@pytest.fixture
def configured(service, tmp_path):
    service.config = SimpleNamespace(notifications=NotificationsConfig(deletion_wait_minutes=0),
                                     database=DatabaseConfig(path=str(tmp_path / "items.db")))
    return service


async def test_an_item_keeps_the_server_name_jellyfin_gave_when_its_webhook_carries_none(configured):
    configured.jellyfin.add(MediaItem(item_id="up", name="Up", item_type="Movie", year=2009, video_height=1080,
                                      server_name="Home"))

    await configured.process_webhook(WebhookPayload(ItemId="up", Name="Up", ItemType="Movie", Year=2009,
                                                    NotificationType="ItemAdded"))

    assert configured.discord.items[-1].server_name == "Home"


async def test_a_deletion_names_the_server_jellyfin_last_gave_when_its_webhook_carries_none(configured):
    configured.jellyfin.server_name = "Home"

    await configured.record_lasting_deletion(WebhookPayload(ItemId="gone", Name="Gravity", ItemType="Episode",
                                                            NotificationType="ItemDeleted"))

    assert configured.discord.items[-1].server_name == "Home"
