"""The overview lists each notification as the history stores it, and an item's details come from Jellyfin in the
form the detail windows show."""
from types import SimpleNamespace

from jellynouncer import web_api
from jellynouncer.config_models import JellyfinConfig

JELLYFIN = JellyfinConfig(server_url="http://jellyfin:8096", api_key="0123456789abcdef" * 2,
                          user_id="fedcba9876543210" * 2)


async def test_the_overview_lists_a_notification_as_the_history_stores_it(web_db):
    await web_db.add_notification_to_history(
        item_id="item-1", item_name="Gravity", item_type="Episode", event_type="upgraded", status="failed",
        discord_webhook="tv", error_message="Discord refused the message", processing_time_ms=250,
        metadata={"series_name": "The Universe", "season_number": 2, "episode_number": 17,
                  "changes": [{"type": "resolution", "description": "Resolution changed from 1080p to 2160p"}]})
    [row] = await web_db.get_recent_notifications(limit=10, hours=1)

    [listed] = web_api.OverviewStats(recent_notifications=[row]).model_dump()["recent_notifications"]

    assert listed == row


class FakeJellyfin:
    """Returns one item in the form Jellyfin's API sends it"""

    def __init__(self, item):
        self.item = item
        self.config = JELLYFIN

    async def get_item(self, item_id):
        return self.item


def serving(monkeypatch, item):
    """The web interface as it runs: holding its settings, and a Jellyfin client built from them that returns item."""
    monkeypatch.setattr(web_api.web_service, "config", SimpleNamespace(jellyfin=JELLYFIN))
    monkeypatch.setattr(web_api.web_service, "jellyfin", FakeJellyfin(item))


async def test_an_item_lists_its_studios_by_name_and_its_first_tagline(monkeypatch):
    serving(monkeypatch, {
        "Id": "movie-1", "Name": "Arrival", "Type": "Movie",
        "Studios": [{"Name": "FilmNation Entertainment", "Id": "s1"}, {"Name": "Lava Bear Films", "Id": "s2"}],
        "Taglines": ["Why are they here?", "A second tagline"],
    })

    details = await web_api.get_jellyfin_item_metadata("movie-1", current_user=None)

    assert details["studios"] == ["FilmNation Entertainment", "Lava Bear Films"]
    assert details["tagline"] == "Why are they here?"


async def test_an_item_without_studios_or_taglines_lists_none(monkeypatch):
    serving(monkeypatch, {"Id": "movie-2", "Name": "Primer", "Type": "Movie"})

    details = await web_api.get_jellyfin_item_metadata("movie-2", current_user=None)

    assert (details["studios"], details["tagline"]) == ([], None)
