"""The public address, jellyfin.public_url or JELLYFIN_PUBLIC_URL, is where the links and pictures people open point:
Discord posts and the web interface's detail windows. Jellynouncer still reaches Jellyfin, and checks its pictures,
at server_url, which stands in for the public address when none is set, and a change to the public address alone
keeps the connection to Jellyfin."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from jellynouncer import web_api
from jellynouncer.config_models import ENVIRONMENT_SETTINGS, ConfigurationValidator, JellyfinConfig, apply_environment
from jellynouncer.discord_services import DiscordNotifier, ThumbnailManager
from jellynouncer.media_models import MediaItem

ROOT = Path(__file__).resolve().parent.parent
SERVER = "http://jellyfin:8096"
PUBLIC = "https://jellyfin.example.com"
KEY, USER = "0123456789abcdef" * 2, "fedcba9876543210" * 2
ITEM_ID = "0123456789abcdef0123456789abcdef"
PICTURE = "/Items/01234567-89ab-cdef-0123-456789abcdef/Images/Primary?quality=90&maxWidth=500&maxHeight=400&tag=t1"


@pytest.fixture(autouse=True)
def no_overrides(monkeypatch):
    for name in ENVIRONMENT_SETTINGS:
        monkeypatch.delenv(name, raising=False)


def jellyfin(**settings):
    return JellyfinConfig(server_url=SERVER, api_key=KEY, user_id=USER, **settings)


def test_the_public_address_is_normalized_and_server_url_stands_in_without_one():
    assert jellyfin(public_url=PUBLIC + "/").public_base_url == PUBLIC
    assert jellyfin(public_url="").public_url is None
    assert jellyfin().public_base_url == SERVER
    with pytest.raises(ValidationError):
        jellyfin(public_url="jellyfin.example.com")


def test_jellyfin_public_url_sets_the_public_address(monkeypatch):
    monkeypatch.setenv("JELLYFIN_PUBLIC_URL", PUBLIC)
    settings = {"jellyfin": {"server_url": SERVER}}

    apply_environment(settings)

    assert settings["jellyfin"] == {"server_url": SERVER, "public_url": PUBLIC}


def test_the_public_address_is_not_a_connection_setting():
    assert jellyfin(public_url=PUBLIC).connection_settings() == jellyfin().connection_settings()
    assert jellyfin(device_name="other").connection_settings() != jellyfin().connection_settings()


async def thumbnail(public_url):
    """The thumbnail URL a manager for SERVER and public_url hands out for a poster, and the URLs it checked."""
    manager = ThumbnailManager(SERVER, public_url)
    checked = []

    async def verify(url):
        checked.append(url)
        return True

    manager.verify_thumbnail = verify
    return await manager.get_thumbnail_url(ITEM_ID, "Movie", primary_image_tag="t1"), checked


async def test_a_thumbnail_is_checked_through_the_server_and_handed_out_on_the_public_address():
    assert await thumbnail(PUBLIC) == (PUBLIC + PICTURE, [SERVER + PICTURE])
    assert await thumbnail(None) == (SERVER + PICTURE, [SERVER + PICTURE])


async def test_a_post_links_to_the_public_address():
    config = ConfigurationValidator().validate_config_data({
        "jellyfin": {"server_url": SERVER, "api_key": KEY, "user_id": USER, "public_url": PUBLIC},
        "discord": {}, "templates": {"directory": str(ROOT / "templates")}})
    notifier = DiscordNotifier(config.discord)
    await notifier.initialize(None, config.jellyfin, config.templates, config.notifications)
    try:
        checked_through = notifier.thumbnail_manager.base_url
        variables = notifier._common_template_variables("new_item", None, None)
        rendered = await notifier.render_embed(MediaItem(item_id=ITEM_ID, name="Heat", item_type="Movie"),
                                               "new_item", PUBLIC + PICTURE)
    finally:
        await notifier.cleanup()

    [embed] = rendered.get("embeds", [rendered])
    assert (variables["jellyfin_url"], variables["server_url"], checked_through) == (PUBLIC, PUBLIC, SERVER)
    assert embed["url"] == f"{PUBLIC}/web/index.html#!/details?id={ITEM_ID}"


class ItemJellyfin:
    """Returns a film with a poster and a backdrop as JellyfinAPI.get_item does"""

    async def get_item(self, item_id):
        return {"Id": item_id, "Name": "Heat", "Type": "Movie", "ImageTags": {"Primary": "t1"},
                "BackdropImageTags": ["b1"]}


async def test_the_detail_windows_load_their_pictures_from_the_public_address(monkeypatch):
    monkeypatch.setattr(web_api.web_service, "jellyfin", ItemJellyfin())
    for public_url, base in ((PUBLIC, PUBLIC), (None, SERVER)):
        monkeypatch.setattr(web_api.web_service, "config", SimpleNamespace(jellyfin=jellyfin(public_url=public_url)))

        item = await web_api.get_jellyfin_item_metadata(ITEM_ID, current_user=None)

        assert (item["thumbnail_url"], item["backdrop_url"]) == (f"{base}/Items/{ITEM_ID}/Images/Primary",
                                                                 f"{base}/Items/{ITEM_ID}/Images/Backdrop/0")
