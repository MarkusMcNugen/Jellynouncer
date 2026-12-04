"""Announcement footers show the server's own icon: the touch icon its web client's manifest.json names, read through
the address Jellynouncer reaches the server at and handed out at the public address, and read again once an hour and
when either address changes.
With a public address Discord cannot reach, or a manifest naming no icon, they show Jellyfin's; a manifest that
cannot be read keeps the last icon."""
import json
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import pytest
from aiohttp import web

from jellynouncer.config_models import DiscordConfig, WebhookConfig
from jellynouncer.discord_services import DiscordNotifier, ThumbnailManager, manifest_icon
from jellynouncer.template_files import JELLYFIN_ICON_URL, create_template_environment
from jellynouncer.template_samples import common_variables, group_context, sample_item, server_status_context

JELLYFIN_12_MANIFEST = {"icons": [
    {"sizes": "72x72", "src": "favicons/touchicon72.png", "type": "image/png"},
    {"sizes": "114x114", "src": "favicons/touchicon114.png", "type": "image/png"},
    {"sizes": "144x144", "src": "favicons/touchicon144.png", "type": "image/png"},
    {"sizes": "512x512", "src": "favicons/touchicon512.png", "type": "image/png"},
]}


def test_the_144_touch_icon_is_chosen_else_the_largest_up_to_512_else_the_first():
    assert manifest_icon(JELLYFIN_12_MANIFEST) == "favicons/touchicon144.png"
    assert manifest_icon({"icons": [{"sizes": "72x72", "src": "a.png"}, {"sizes": "1024x1024", "src": "b.png"},
                                    {"sizes": "512x512", "src": "c.png"}]}) == "c.png"
    assert manifest_icon({"icons": [{"src": "only.png"}]}) == "only.png"
    assert manifest_icon({"icons": []}) is None
    assert manifest_icon(None) is None


@pytest.fixture
async def jellyfin_web():
    """A server on 127.0.0.1 that answers /web/manifest.json with manifest and status, counting the reads; its
    address is url."""
    server = SimpleNamespace(manifest=JELLYFIN_12_MANIFEST, status=200, reads=0)

    async def manifest(request):
        server.reads += 1
        return web.Response(status=server.status, text=json.dumps(server.manifest), content_type="application/json")

    app = web.Application()
    app.router.add_get("/web/manifest.json", manifest)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    host, port = runner.addresses[0][:2]
    server.url = f"http://{host}:{port}"
    yield server
    await runner.cleanup()


def a_notifier(server_url, public_url, session):
    notifier = DiscordNotifier(DiscordConfig(webhooks={
        "default": WebhookConfig(name="General", url="https://discord.com/api/webhooks/1/a", enabled=True)}))
    notifier.session = session
    notifier.thumbnail_manager = ThumbnailManager(server_url, public_url)
    return notifier


async def test_footers_show_the_servers_own_icon_at_its_public_address_read_once_an_hour(jellyfin_web):
    async with aiohttp.ClientSession() as session:
        notifier = a_notifier(jellyfin_web.url, "https://jellyfin.example.com", session)
        await notifier.refresh_server_icon()
        await notifier.refresh_server_icon()

    assert notifier.server_icon == "https://jellyfin.example.com/web/favicons/touchicon144.png"
    assert notifier._common_template_variables("new_item", [], None)["server_icon_url"] == notifier.server_icon
    assert jellyfin_web.reads == 1


async def test_a_server_discord_cannot_reach_keeps_jellyfins_icon_without_reading_anything(jellyfin_web):
    async with aiohttp.ClientSession() as session:
        notifier = a_notifier(jellyfin_web.url, "http://jellyfin:8096", session)
        await notifier.refresh_server_icon()

    assert notifier.server_icon is None
    assert notifier._common_template_variables("new_item", [], None)["server_icon_url"] == JELLYFIN_ICON_URL
    assert jellyfin_web.reads == 0


async def test_an_unreadable_manifest_keeps_the_last_icon_and_one_naming_none_brings_back_jellyfins(jellyfin_web):
    async with aiohttp.ClientSession() as session:
        notifier = a_notifier(jellyfin_web.url, "https://jellyfin.example.com", session)
        await notifier.refresh_server_icon()
        first = notifier.server_icon
        jellyfin_web.status = 500
        notifier.server_icon_read_at = 0.0
        await notifier.refresh_server_icon()
        kept = notifier.server_icon
        jellyfin_web.status, jellyfin_web.manifest = 200, {"name": "Jellyfin"}
        notifier.server_icon_read_at = 0.0
        await notifier.refresh_server_icon()

    assert first is not None and kept == first
    assert notifier.server_icon is None


async def test_a_manifest_that_could_not_be_read_is_read_again_for_the_next_post(jellyfin_web):
    async with aiohttp.ClientSession() as session:
        notifier = a_notifier(jellyfin_web.url, "https://jellyfin.example.com", session)
        jellyfin_web.status = 502
        await notifier.refresh_server_icon()
        while_down = notifier.server_icon
        jellyfin_web.status = 200
        await notifier.refresh_server_icon()

    assert while_down is None
    assert notifier.server_icon == "https://jellyfin.example.com/web/favicons/touchicon144.png"
    assert jellyfin_web.reads == 2


async def test_a_changed_public_address_has_its_icon_read_with_the_next_notification(jellyfin_web):
    async with aiohttp.ClientSession() as session:
        notifier = a_notifier(jellyfin_web.url, "http://jellyfin:8096", session)
        await notifier.refresh_server_icon()
        jellyfin = SimpleNamespace(server_url=jellyfin_web.url, public_base_url="https://jellyfin.example.com")
        notifier.apply_settings(notifier.config, jellyfin, SimpleNamespace(directory=notifier.template_dir), None)
        await notifier.refresh_server_icon()

    assert notifier.server_icon == "https://jellyfin.example.com/web/favicons/touchicon144.png"
    assert jellyfin_web.reads == 1


SHIPPED =sorted((Path(__file__).resolve().parent.parent / "templates").glob("*.j2"))
ITEM_TEMPLATES = [path for path in SHIPPED if not path.name.startswith("server_status")]


def footer_icon(path, variables):
    rendered = create_template_environment(path.parent).get_template(path.name).render(**variables)
    return json.loads(rendered)["embeds"][0]["footer"]["icon_url"]


def test_no_shipped_item_template_shows_jellyfins_icon_in_place_of_the_servers():
    assert [path.name for path in ITEM_TEMPLATES if "jellyfin_icon_url" in path.read_text(encoding="utf-8")] == []


@pytest.mark.parametrize("path", [path for path in ITEM_TEMPLATES if "server_icon_url" in path.read_text(encoding="utf-8")],
                         ids=lambda path: path.name)
def test_a_shipped_footer_shows_the_servers_icon(path):
    action = ("upgraded_item" if path.name.startswith("upgraded") else
              "deleted_item" if path.name.startswith("deleted") else "new_item")
    item = sample_item("Movie")
    variables = (group_context(action, [item, sample_item("Movie")]) if "_items_" in path.name else
                 common_variables(action, item))

    assert footer_icon(path, variables) == variables["server_icon_url"] != variables["jellyfin_icon_url"]


def test_the_server_status_post_shows_the_servers_icon_while_online_and_jellyfins_while_offline():
    status = next(path for path in SHIPPED if path.name == "server_status.j2")
    online, offline = server_status_context(True), server_status_context(False)

    assert footer_icon(status, online) == online["server_icon_url"]
    assert footer_icon(status, offline) == offline["jellyfin_icon_url"]
