"""
Which services' details a post shows, gathered while its template renders, and the footer credit naming them.

A post's item gives templates item.omdb, item.tmdb and item.tvdb, and each rating in item.rating_links, as SourceData:
reading one of their values that holds something notes its service in the post's set of shown services. Templates
choose among the services with if and elif, so a service is read only when its value is the one the post shows, and the
footer's credits() names exactly the services whose details the post shows. Jellyfin's own details, and Wikidata's
page links, earn no credit.
"""
from typing import Any, Dict, Iterable, Set

# The credit for each service, in the order footers name them
CREDITS = (("omdb", "IMDb via OMDb"), ("tvdb", "TheTVDB"), ("tmdb", "TMDb"), ("mdblist", "MDBList"))
SERVICES = ("omdb", "tmdb", "tvdb")


def present(value: Any) -> bool:
    """Whether a value holds something a post can show: not None, an empty string or collection, or OMDb's N/A."""
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip() not in ("", "N/A")
    if isinstance(value, (list, tuple, dict, set)):
        return len(value) > 0
    return True


class SourceData(dict):
    """One service's details as templates see them. Reading a key whose value is present adds the service to the post's
    set of shown services. The service and the set are kept under names that start with an underscore, which the
    template sandbox never resolves, so every key stays reachable as an attribute."""

    def __init__(self, service: str, data: Dict[str, Any], shown: Set[str]):
        super().__init__(data)
        self._service, self._shown = service, shown

    def __getitem__(self, key):
        value = super().__getitem__(key)
        if present(value):
            self._shown.add(self._service)
        return value

    def get(self, key, default=None):
        if key in self:
            return self[key]
        return default


def track_sources(item: Dict[str, Any], shown: Set[str]) -> Dict[str, Any]:
    """A copy of a template's item dict whose omdb, tmdb and tvdb details and rating links note in shown each service
    the post reads a value from; each rating link counts for the service its score came from."""
    tracked = dict(item)
    for service in SERVICES:
        if isinstance(item.get(service), dict):
            tracked[service] = SourceData(service, item[service], shown)
    tracked["rating_links"] = [SourceData(link.get("source", ""), link, shown) for link in item.get("rating_links") or []]
    return tracked


def credit_line(shown: Iterable[str]) -> str:
    """The credits a footer adds after the server's name: each shown service, in CREDITS order, after a bullet."""
    shown = set(shown)
    return "".join(f" • {credit}" for service, credit in CREDITS if service in shown)
