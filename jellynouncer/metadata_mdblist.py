"""
Current ratings from MDBList, which gathers IMDb, Rotten Tomatoes, Metacritic, TMDb, Trakt, Letterboxd and more for a
film or series: the Rotten Tomatoes and Metacritic scores OMDb no longer sends. Optional, with a free key from
mdblist.com (Preferences, API), 1,000 lookups a day on the free tier.

A title is read at https://api.mdblist.com/imdb/{movie|show}/{imdb id} with the key as the apikey query parameter.
The answer's "ratings" list holds one entry per source ("imdb", "tomatoes", "popcorn", "metacritic", "tmdb", "trakt",
"letterboxd" and others), each with "value" (the source's own scale), "score" (0 to 100), "votes" and "url"; MDBList
sends a number as a number, as a string, or as "" or "N/A" when it has none. The key is part of the request address,
so that address is never logged.
"""
import re
from typing import Any, Dict, Optional

import aiohttp

MDBLIST_API = "https://api.mdblist.com"
IMDB_ID = re.compile(r"^tt\d+$")


class MDBListRateLimited(Exception):
    """MDBList answered 429: the key's lookups for the day, or for the last five minutes, are used up."""


def _number(value: Any) -> Optional[float]:
    """A rating number as MDBList sends it, as a float; None for no value, "" or "N/A"."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        return None


async def mdblist_ratings(session: aiohttp.ClientSession, api_key: str, imdb_id: str, media_type: str,
                          timeout_seconds: float) -> Dict[str, Dict[str, Any]]:
    """The ratings MDBList holds for the film ("movie") or series ("show") with this IMDb id, by source, each as
    {"value": float, "score": float or None, "url": str or None}; a source without a value is left out, and the result
    is empty when MDBList does not know the title. Raises ValueError for an id that is not an IMDb id or a media type
    MDBList does not take, MDBListRateLimited when MDBList answers 429, and aiohttp.ClientError for any other failure."""
    if not IMDB_ID.match(imdb_id or ""):
        raise ValueError(f"Not an IMDb id: {imdb_id!r}")
    if media_type not in ("movie", "show"):
        raise ValueError(f"Not an MDBList media type: {media_type!r}")
    async with session.get(f"{MDBLIST_API}/imdb/{media_type}/{imdb_id}", params={"apikey": api_key},
                           timeout=aiohttp.ClientTimeout(total=timeout_seconds)) as response:
        if response.status == 429:
            raise MDBListRateLimited(f"MDBList's lookups are used up until {response.headers.get('X-RateLimit-Reset')}")
        if response.status == 404:
            return {}
        response.raise_for_status()
        data = await response.json(content_type=None)
    ratings = {}
    for entry in (data.get("ratings") if isinstance(data, dict) else None) or []:
        source = str(entry.get("source") or "").strip().lower()
        value = _number(entry.get("value"))
        if source and value is not None:
            url = entry.get("url")
            ratings[source] = {"value": value, "score": _number(entry.get("score")),
                               "url": url if isinstance(url, str) and url.startswith("http") else None}
    return ratings
