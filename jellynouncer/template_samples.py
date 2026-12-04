"""
Sample variables for each kind of notification template.

validate_all_templates (and so /validate-templates) renders every template with these to check that it
produces valid Discord JSON, and the tests render them with awkward text. Item dicts are built the way
DiscordNotifier.render_embed builds them: asdict(MediaItem), its resolution named as Jellyfin names it, and the
omdb, tmdb, tvdb and ratings dicts.
"""
import time
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from .config_models import DEFAULT_COLORS
from .jellyfin_api import common_fields
from .media_models import MediaItem, deleted_file, resolution_name
from .ratings import rating_links
from .source_credits import credit_line, track_sources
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
                  runtime_ticks=93000000000, file_size=48318382080, imdb_id="tt32820897", tmdb_id="1311031",
                  file_path="/media/Movies/Demon Slayer Infinity Castle (2025)/"
                            "Demon Slayer Infinity Castle (2025) [Bluray-2160p].mkv"),
    "Episode": dict(name="The Long Night", series_name="Game of Thrones", season_number=8, episode_number=3,
                    year=2019, video_height=1080, video_width=1920, video_codec="h264", audio_codec="eac3",
                    audio_channels=6,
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
    # Jellyfin gives every book a running time of one second
    "Book": dict(name="Dune", year=1965, authors=["Frank Herbert"], genres=["Science Fiction"],
                 studios=["Chilton Books"], runtime_ticks=10000000,
                 overview="A noble family takes charge of the desert planet Arrakis.", library_name="Books"),
    "AudioBook": dict(name="Project Hail Mary", year=2021, authors=["Andy Weir"], artists=["Ray Porter"],
                      album_artist="Andy Weir", studios=["Audible Studios"], runtime_ticks=583200000000,
                      audio_codec="aac", audio_channels=2,
                      overview="A lone astronaut wakes up on a ship with no memory of how he got there.",
                      library_name="Audiobooks"),
    "MusicVideo": dict(name="Thriller", year=1983, artists=["Michael Jackson"], album="Thriller",
                       video_height=1080, video_width=1440, video_codec="h264", audio_codec="aac", audio_channels=2,
                       runtime_ticks=8270000000, genres=["Pop"], library_name="Music Videos"),
}

# The sample film's Rotten Tomatoes and Metacritic pages, as Wikidata names them
SAMPLE_RATING_PAGES = {"rotten_tomatoes": "m/demon_slayer_kimetsu_no_yaiba_the_movie_infinity_castle",
                       "metacritic": "movie/demon-slayer--kimetsu-no-yaiba--the-movie-infinity-castle"}

SAMPLE_CHANGES = [
    {"type": "resolution", "field": "resolution", "old_value": "1080p", "new_value": "4K",
     "description": "Resolution changed from 1080p to 4K"},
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


def sample_whole_item(item_id: str, item_type: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    """The whole item Jellyfin would return for a sample, under Jellyfin's names, as item.jellyfin holds it."""
    whole = {
        "Id": item_id, "Type": item_type, "Name": fields.get("name"), "OriginalTitle": fields.get("name"),
        "ProductionYear": fields.get("year"), "Overview": fields.get("overview"), "Genres": fields.get("genres"),
        "Studios": [{"Name": studio} for studio in fields.get("studios", [])],
        "ProviderIds": {name: fields[key] for name, key in (("Imdb", "imdb_id"), ("Tmdb", "tmdb_id"),
                                                            ("Tvdb", "tvdb_id")) if fields.get(key)},
        "CommunityRating": 8.4, "CriticRating": 92, "Taglines": ["Every story has an ending."],
        "People": [{"Name": "Sample Actor", "Role": "Lead", "Type": "Actor"},
                   {"Name": "Sample Director", "Type": "Director"}],
        "RemoteTrailers": [{"Url": "https://www.youtube.com/", "Name": "Trailer"}],
        "ExternalUrls": [{"Name": "IMDb", "Url": "https://www.imdb.com/"}],
    }
    return {key: value for key, value in whole.items() if value is not None}


def sample_item(item_type: str = "Movie", **overrides) -> Dict[str, Any]:
    """An item dict as render_embed builds it, with the whole item and its common fields, and metadata matching the
    item type."""
    item_id = "fd94413771cbe2b735da55e82d613f26"
    fields = {**ITEM_FIELDS.get(item_type, {"name": f"Sample {item_type}"}), **overrides}
    whole = sample_whole_item(item_id, item_type, fields)
    media = MediaItem(item_id=item_id, item_type=item_type,
                      server_name="Example Jellyfin Server", server_url=SAMPLE_JELLYFIN_URL,
                      timestamp="2026-01-01T12:00:00+00:00", primary_image_tag="ef43347430d5",
                      jellyfin=whole, **{**common_fields(whole), **fields})
    item = asdict(media)
    item["resolution"] = resolution_name(item["video_width"], item["video_height"], item["video_interlaced"])
    pages = {}
    if item_type == "Movie":
        item["omdb"], item["tmdb"] = _omdb(), _tmdb()
        item["ratings"] = {"imdb": {"value": "9.0/10", "normalized": 9.0, "source": "Internet Movie Database"}}
        pages = SAMPLE_RATING_PAGES
    elif item_type in ("Episode", "Series", "Season"):
        item["tvdb"] = _tvdb()
    item["rating_links"] = rating_links(media, {key: item.get(key) for key in ("omdb", "tmdb", "tvdb")} | {"pages": pages})
    return item


def common_variables(action: str = "new_item", item: Optional[Dict[str, Any]] = None,
                     changes: Optional[List[dict]] = None, shown: Optional[Set[str]] = None) -> Dict[str, Any]:
    """The variables render_embed passes every template, with a deletion's deleted_file as the default
    notifications.deletion_file shows it, and credits() naming the services whose details the render reads into
    shown."""
    shown = set() if shown is None else shown
    item = track_sources(item if item is not None else sample_item(), shown)
    variables = {
        "item": item,
        "credits": lambda: credit_line(shown),
        "action": action,
        "changes": changes or [],
        "thumbnail_url": f"{SAMPLE_JELLYFIN_URL}/Items/fd94413771cbe2b735da55e82d613f26/Images/Primary?quality=90",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "timestamp_unix": int(time.time()),
        "server_url": SAMPLE_JELLYFIN_URL,
        "jellyfin_url": SAMPLE_JELLYFIN_URL,
        "jellyfin_icon_url": JELLYFIN_ICON_URL,
        "server_icon_url": f"{SAMPLE_JELLYFIN_URL}/web/favicons/touchicon144.png",
        "color": DEFAULT_COLORS.get(action, DEFAULT_COLORS["resolution_upgrade"]),
        "image_quality": 90,
        "image_max_width": 500,
        "image_max_height": 400,
        "tvdb_attribution_needed": False,
    }
    if action == "deleted_item":
        variables["deleted_file"] = deleted_file(item.get("file_path"))
    return variables


def group_context(action: str, items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Variables for a grouped template: the common ones plus the batch's, for one action, with every item's details
    counted toward the one credits()."""
    changes = SAMPLE_CHANGES if action == "upgraded_item" else []
    shown = set()
    variables = common_variables(action, items[0], changes, shown)
    variables.update(group_variables((action, track_sources(item, shown), changes) for item in items))
    return variables


def server_status_context(is_online: bool = True, **overrides) -> Dict[str, Any]:
    """Variables WebhookService.send_server_status_notification passes server_status.j2."""
    variables = {
        "is_online": is_online,
        "jellyfin_url": SAMPLE_JELLYFIN_URL,
        "jellyfin_icon_url": JELLYFIN_ICON_URL,
        "server_icon_url": f"{SAMPLE_JELLYFIN_URL}/web/favicons/touchicon144.png",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "server_info": {"ServerName": "Example Jellyfin Server", "Version": "10.11.0"} if is_online else None,
        "health_data": {
            "status": "healthy",
            "components": {
                "jellyfin": {"status": "healthy"},
                "database": {"status": "healthy", "total_items": 106266},
                "discord": {"status": "healthy", "enabled_webhooks": 3},
                "metadata_services": {"enabled": True},
            },
            "service_status": {"uptime_seconds": 7200, "initial_sync_complete": True, "sync_in_progress": False},
        } if is_online else None,
        "downtime_duration": None,
        "error_details": None if is_online else "Connection refused at jellyfin:8096",
        "error_type": None if is_online else "ConnectionError",
        "next_check": None if is_online else int(time.time()) + 300,
        "server_name": "Example Jellyfin Server",
        "queue_status": {"total": 0} if is_online else None,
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
