"""
The Rotten Tomatoes and Metacritic pages of a film or series, found on Wikidata by its IMDb id, so a post's ratings
link to the item's own pages there rather than to a search (Wikidata properties P345 IMDb id, P1258 Rotten Tomatoes id
and P1712 Metacritic id).
"""
import re
from typing import Dict, Optional

import aiohttp

from . import __version__

WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
# Wikidata asks every client for a User-Agent that names the software and where to find it
USER_AGENT = f"Jellynouncer/{__version__} (https://github.com/MarkusMcNugen/Jellynouncer)"
IMDB_ID = re.compile(r"^tt\d+$")


async def rating_pages(session: aiohttp.ClientSession, imdb_id: str, timeout_seconds: float) -> Dict[str, Optional[str]]:
    """The Rotten Tomatoes and Metacritic page ids Wikidata holds for the item with this IMDb id, as
    {"rotten_tomatoes": "m/the_matrix", "metacritic": "movie/the-matrix"}, each None when Wikidata has none. Raises
    ValueError for an id that is not an IMDb id, and aiohttp.ClientError when Wikidata does not answer."""
    if not IMDB_ID.match(imdb_id or ""):
        raise ValueError(f"Not an IMDb id: {imdb_id!r}")
    query = (f'SELECT ?rt ?mc WHERE {{ ?item wdt:P345 "{imdb_id}" . OPTIONAL {{ ?item wdt:P1258 ?rt }} '
             f'OPTIONAL {{ ?item wdt:P1712 ?mc }} }} LIMIT 1')
    async with session.get(WIKIDATA_SPARQL, params={"query": query, "format": "json"},
                           headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"},
                           timeout=aiohttp.ClientTimeout(total=timeout_seconds)) as response:
        response.raise_for_status()
        bindings = (await response.json(content_type=None)).get("results", {}).get("bindings") or [{}]
    row = bindings[0]
    return {"rotten_tomatoes": row.get("rt", {}).get("value"), "metacritic": row.get("mc", {}).get("value")}
