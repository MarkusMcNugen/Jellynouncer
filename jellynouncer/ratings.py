"""
The ratings a post shows, built once for every template: each source's score with a link to the item's page there.

Rotten Tomatoes and Metacritic are MDBList's current scores when it is set up (metadata["mdblist"]); without them,
Metacritic is OMDb's and Rotten Tomatoes is OMDb's while it still sends one, else Jellyfin's critic rating, the tomato
score Jellyfin shows. IMDb, TMDb and TheTVDB come from OMDb, TMDb and TheTVDB, with MDBList's IMDb and TMDb scores
when those services have none. Rotten Tomatoes and Metacritic link to the item's own page when Wikidata names it
(metadata["pages"]), else the page MDBList names, else the site's search for the title; IMDb links by the item's IMDb
id, and TMDb and TheTVDB by the entry each service rated.
"""
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from .media_models import MediaItem

ROTTEN_TOMATOES = "https://www.rottentomatoes.com/"
METACRITIC = "https://www.metacritic.com/"
# The sources whose own scale runs from 0 to 10, read on MDBList's 0-to-100 scale when it sends no score
TEN_POINT_SOURCES = ("imdb", "tmdb", "trakt")


def _field(data: Any, name: str) -> Any:
    """A field of a metadata object, or of the dict a template is given for it; None without the data."""
    if data is None:
        return None
    return data.get(name) if isinstance(data, dict) else getattr(data, name, None)


def _known(value: Any) -> bool:
    return value is not None and str(value).strip() not in ("", "N/A")


def _link(name: str, value: Any, url: Optional[str], source: str) -> Dict[str, Optional[str]]:
    return {"name": name, "value": str(value), "url": url, "source": source}


def _mdblist_score(mdblist: Dict[str, Any], source: str) -> Optional[float]:
    """MDBList's 0-to-100 score for a source, from the source's own value when MDBList sends no score; None when
    MDBList has nothing for the source."""
    entry = mdblist.get(source)
    if not entry:
        return None
    if entry.get("score") is not None:
        return entry["score"]
    return entry["value"] * 10 if source in TEN_POINT_SOURCES else entry["value"]


def _rotten_tomatoes_score(mdblist: Dict[str, Any], omdb: Any, item: MediaItem) -> Tuple[Optional[str], str]:
    """MDBList's current Rotten Tomatoes score, else OMDb's while it still sends one, else Jellyfin's critic rating,
    as a percentage, with the service it came from; (None, "") without one."""
    score = _mdblist_score(mdblist, "tomatoes")
    if score is not None:
        return f"{round(score)}%", "mdblist"
    ratings = _field(omdb, "ratings_dict")
    value = _field(ratings.get("rotten_tomatoes"), "value") if isinstance(ratings, dict) else None
    if _known(value):
        return str(value), "omdb"
    if item.critic_rating is not None:
        return f"{round(item.critic_rating)}%", "jellyfin"
    return None, ""


def _tmdb_page(tmdb: Any) -> Optional[str]:
    tmdb_id = _field(tmdb, "tmdb_id")
    if not tmdb_id:
        return None
    return f"https://www.themoviedb.org/{'movie' if _field(tmdb, 'media_type') == 'movie' else 'tv'}/{tmdb_id}"


def _tvdb_page(tvdb: Any) -> Optional[str]:
    if _field(tvdb, "slug"):
        return f"https://www.thetvdb.com/series/{_field(tvdb, 'slug')}"
    if _field(tvdb, "tvdb_id"):
        return f"https://www.thetvdb.com/dereferrer/series/{_field(tvdb, 'tvdb_id')}"
    return None


def _page(base: str, page_id: Optional[str], mdblist_entry: Optional[Dict[str, Any]], search: str) -> str:
    """The item's page at a site: the one Wikidata names, else the one MDBList names, else the site's search."""
    if page_id:
        return f"{base}{page_id}"
    return (mdblist_entry or {}).get("url") or search


def rating_links(item: MediaItem, metadata: Optional[Dict[str, Any]]) -> List[Dict[str, Optional[str]]]:
    """The item's ratings in the order posts show them, IMDb, Rotten Tomatoes, Metacritic, TMDb and TheTVDB, each as
    {"name", "value", "url", "source"}, source naming the service the score came from (omdb, mdblist, tmdb, tvdb or
    jellyfin); a source with no score for the item is left out, and url is None when no page is known."""
    metadata = metadata or {}
    omdb, tmdb, tvdb = metadata.get("omdb"), metadata.get("tmdb"), metadata.get("tvdb")
    mdblist = metadata.get("mdblist") or {}
    pages = metadata.get("pages") or {}
    title = quote(item.name or "")
    links = []

    imdb, imdb_source = _field(omdb, "imdb_rating"), "omdb"
    if not _known(imdb) and _mdblist_score(mdblist, "imdb") is not None:
        imdb, imdb_source = f"{_mdblist_score(mdblist, 'imdb') / 10:.1f}", "mdblist"
    if _known(imdb):
        links.append(_link("IMDb", imdb, f"https://www.imdb.com/title/{item.imdb_id}/" if item.imdb_id else None,
                           imdb_source))

    rotten_tomatoes, rotten_tomatoes_source = _rotten_tomatoes_score(mdblist, omdb, item)
    if rotten_tomatoes:
        links.append(_link("RT", rotten_tomatoes, _page(f"{ROTTEN_TOMATOES}", pages.get("rotten_tomatoes"),
                                                        mdblist.get("tomatoes"), f"{ROTTEN_TOMATOES}search?search={title}"),
                           rotten_tomatoes_source))

    metacritic = _mdblist_score(mdblist, "metacritic")
    metascore = f"{round(metacritic)}" if metacritic is not None else _field(omdb, "metascore")
    if _known(metascore):
        page = pages.get("metacritic")
        links.append(_link("MC", metascore, _page(METACRITIC, f"{page}/" if page else None, mdblist.get("metacritic"),
                                                  f"{METACRITIC}search/{title}/"),
                           "mdblist" if metacritic is not None else "omdb"))

    tmdb_score = _field(tmdb, "rating_display")
    if _known(tmdb_score):
        links.append(_link("TMDb", f"{tmdb_score}/10", _tmdb_page(tmdb), "tmdb"))
    elif _mdblist_score(mdblist, "tmdb") is not None:
        links.append(_link("TMDb", f"{_mdblist_score(mdblist, 'tmdb') / 10:.1f}/10",
                           (mdblist.get("tmdb") or {}).get("url"), "mdblist"))

    tvdb_score = _field(tvdb, "rating")
    if _known(tvdb_score):
        links.append(_link("TheTVDB", tvdb_score, _tvdb_page(tvdb), "tvdb"))

    return links


def rating_line(links: Optional[List[Dict[str, Optional[str]]]]) -> str:
    """The ratings line a post shows: each rating as a link to its page with its name in bold, such as
    [**IMDb:** 7.0](https://www.imdb.com/title/tt0133093/), joined by bullets; a rating without a page is plain text. A
    no-break space keeps each name with its score, so a narrow column wraps only between ratings."""
    parts = []
    for link in links or []:
        text = f"**{link['name']}:**\N{NO-BREAK SPACE}{link['value']}"
        parts.append(f"[{text}]({link['url']})" if link.get("url") else text)
    return " • ".join(parts)
