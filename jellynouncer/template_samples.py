"""
Sample variables for each kind of notification template.

validate_all_templates (and so /validate-templates) renders every template with these to check that it
produces valid Discord JSON, and the tests render them with awkward text. Item dicts are built the way
DiscordNotifier.render_embed builds them: asdict(MediaItem) plus the omdb, tmdb, tvdb and ratings dicts.
"""
import time
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .media_models import MediaItem
from .metadata_omdb import OMDbMetadata, OMDbRating
from .metadata_tmdb import TMDbMetadata
from .metadata_tvdb import TVDBSeriesMetadata
from .notification_groups import group_variables
from .template_files import JELLYFIN_ICON_URL

SAMPLE_JELLYFIN_URL = "http://jellyfin.example.com"

ITEM_FIELDS = {
    "Movie": dict(name="Demon Slayer: Infinity Castle", year=2025, video_height=2160, video_width=3840,
                  video_codec="hevc", video_range="HDR10", audio_codec="truehd", audio_channels=8,
                  overview="The Demon Slayer Corps are drawn into the Infinity Castle.",
                  genres=["Animation", "Action"], studios=["ufotable"], library_name="Movies",
                  runtime_ticks=93000000000, file_size=48318382080, imdb_id="tt32820897", tmdb_id="1311031"),
    "Episode": dict(name="The Long Night", series_name="Game of Thrones", season_number=8, episode_number=3,
                    year=2019, video_height=1080, video_codec="h264", audio_codec="eac3", audio_channels=6,
                    overview="The Night King and his army have arrived at Winterfell.", library_name="Shows",
                    series_id="a1b2c3", tvdb_id="121361"),
    "Series": dict(name="Severance", year=2022, overview="Mark leads a team whose memories are split.",
                   genres=["Drama", "Mystery"], library_name="Shows", tvdb_id="371980"),
    "Season": dict(name="Season 2", series_name="Severance", season_number=2, year=2025, library_name="Shows"),
    "Audio": dict(name="Bohemian Rhapsody", album="A Night at the Opera", artists=["Queen"],
                  album_artist="Queen", audio_codec="flac", audio_channels=2, audio_bitrate=1411000,
                  runtime_ticks=3550000000, genres=["Rock"], library_name="Music"),
    "MusicAlbum": dict(name="A Night at the Opera", album_artist="Queen", artists=["Queen"], year=1975,
                       genres=["Rock"], library_name="Music"),
    "MusicArtist": dict(name="Queen", genres=["Rock"], library_name="Music"),
    "Photo": dict(name="Sunset", width=4032, height=3024, file_size=3145728, library_name="Photos"),
}

SAMPLE_CHANGES = [
    {"type": "resolution", "field": "video_height", "old_value": 1080, "new_value": 2160,
     "description": "Resolution changed from 1080p to 2160p"},
    {"type": "hdr_status", "field": "video_range", "old_value": "SDR", "new_value": "HDR10",
     "description": "HDR status changed from SDR to HDR10"},
]


def _omdb() -> Dict[str, Any]:
    return OMDbMetadata(
        imdb_id="tt32820897", type="movie", title="Demon Slayer: Infinity Castle", year="2025",
        released="12 Sep 2025", runtime="155 min", genre="Animation, Action, Adventure",
        director="Haruo Sotozaki", plot="The Demon Slayer Corps are drawn into the Infinity Castle.",
        language="Japanese", country="Japan", metascore="82", imdb_rating="9.0", imdb_votes="5,044",
        ratings=[OMDbRating(source="Internet Movie Database", value="9.0/10"),
                 OMDbRating(source="Rotten Tomatoes", value="98%"),
                 OMDbRating(source="Metacritic", value="82/100")],
        response=True,
    ).to_dict()


def _tmdb() -> Dict[str, Any]:
    return TMDbMetadata(
        tmdb_id=1311031, imdb_id="tt32820897", media_type="movie", title="Demon Slayer: Infinity Castle",
        tagline="It's time to have some fun.", overview="The Demon Slayer Corps are drawn into the Infinity Castle.",
        status="Released", release_date="2025-07-18", vote_average=7.2, vote_count=73, runtime=155,
        budget=68000000, revenue=148000000, genres_list=["Animation", "Action", "Fantasy"],
        production_companies_list=["ufotable", "Aniplex"],
        poster_url="https://image.tmdb.org/t/p/w500/aFRDH3P7TX61FVGpaLhKr6QiOC1.jpg",
    ).to_dict()


def _tvdb() -> Dict[str, Any]:
    return asdict(TVDBSeriesMetadata(
        tvdb_id=121361, name="Game of Thrones", overview="Nine noble families fight for control of Westeros.",
        status="Ended", rating=9.2, average_runtime=60, genres=["Drama", "Fantasy"],
    ))


def sample_item(item_type: str = "Movie", **overrides) -> Dict[str, Any]:
    """An item dict as render_embed builds it, with metadata matching the item type."""
    fields = {**ITEM_FIELDS.get(item_type, {"name": f"Sample {item_type}"}), **overrides}
    item = asdict(MediaItem(item_id="fd94413771cbe2b735da55e82d613f26", item_type=item_type,
                            server_name="Example Jellyfin Server", server_url=SAMPLE_JELLYFIN_URL,
                            timestamp="2026-01-01T12:00:00+00:00", primary_image_tag="ef43347430d5",
                            **fields))
    if item_type == "Movie":
        item["omdb"], item["tmdb"] = _omdb(), _tmdb()
        item["ratings"] = {"imdb": {"value": "9.0/10", "normalized": 9.0, "source": "Internet Movie Database"}}
    elif item_type in ("Episode", "Series", "Season"):
        item["tvdb"] = _tvdb()
    return item


def common_variables(action: str = "new_item", item: Optional[Dict[str, Any]] = None,
                     changes: Optional[List[dict]] = None) -> Dict[str, Any]:
    """The variables render_embed passes every template."""
    return {
        "item": item if item is not None else sample_item(),
        "action": action,
        "changes": changes or [],
        "thumbnail_url": f"{SAMPLE_JELLYFIN_URL}/Items/fd94413771cbe2b735da55e82d613f26/Images/Primary?quality=90",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "timestamp_unix": int(time.time()),
        "server_url": SAMPLE_JELLYFIN_URL,
        "jellyfin_url": SAMPLE_JELLYFIN_URL,
        "jellyfin_icon_url": JELLYFIN_ICON_URL,
        "color": 65280 if action == "new_item" else 16766720,
        "image_quality": 90,
        "image_max_width": 500,
        "image_max_height": 400,
        "tvdb_attribution_needed": False,
    }


def group_context(action: str, items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Variables for a grouped template: the common ones plus the batch's, for one action."""
    changes = SAMPLE_CHANGES if action == "upgraded_item" else []
    variables = common_variables(action, items[0], changes)
    variables.update(group_variables((action, item, changes) for item in items))
    return variables


def server_status_context(is_online: bool = True, **overrides) -> Dict[str, Any]:
    """Variables WebhookService.send_server_status_notification passes server_status.j2."""
    variables = {
        "is_online": is_online,
        "jellyfin_url": SAMPLE_JELLYFIN_URL,
        "jellyfin_icon_url": JELLYFIN_ICON_URL,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "server_info": {"ServerName": "Example Jellyfin Server", "Version": "10.11.0"} if is_online else None,
        "health_data": {
            "status": "healthy",
            "components": {
                "jellyfin": {"status": "healthy"},
                "database": {"status": "healthy", "total_items": 106266},
                "discord": {"webhooks_configured": 3},
                "metadata_services": {"enabled": True},
            },
            "service_status": {"uptime_seconds": 7200, "initial_sync_complete": True, "sync_in_progress": False},
        } if is_online else None,
        "downtime_duration": None,
        "error_details": None if is_online else "Connection refused",
        "error_type": None if is_online else "ConnectionError",
        "queue_status": {"new_items": 0, "upgraded_items": 0, "total": 0},
    }
    variables.update(overrides)
    return variables


def sample_context(template_name: str) -> Dict[str, Any]:
    """Representative variables for a template file, chosen by its name."""
    action = "upgraded_item" if template_name.startswith("upgraded") else (
        "deleted_item" if template_name.startswith("deleted") else "new_item")
    if template_name.startswith("server_status"):
        return server_status_context()
    if "_items_by_type" in template_name:
        return group_context(action, [sample_item("Movie"), sample_item("Movie", name="Dune: Part Two", year=2024)])
    if "_items_by_event" in template_name or "_items_grouped" in template_name:
        return group_context(action, [sample_item("Movie"), sample_item("Episode"), sample_item("Audio")])
    changes = SAMPLE_CHANGES if action == "upgraded_item" else []
    return common_variables(action, sample_item("Movie"), changes)
