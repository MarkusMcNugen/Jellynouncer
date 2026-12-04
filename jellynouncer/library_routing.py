"""Which Jellyfin library an item is in, and where a library's announcements go.

A library is {"id", "name", "kind", "locations"} as JellyfinAPI.get_libraries returns it. An item is placed in a
library by the folder its file is in, or, when that places it nowhere, by the library among its ancestors in
Jellyfin. A library route maps a
library id to a webhook key (default, movies, tv or music) or to NO_ANNOUNCEMENTS; a library without a route follows
the kind of each item.
"""
from typing import Any, Dict, List, Optional

NO_ANNOUNCEMENTS = "none"


def _folder(path: str) -> str:
    return path.replace("\\", "/").rstrip("/")


def library_of(path: Optional[str], libraries: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The library whose folder holds path: the one with the longest location that is path or a folder above it;
    None when no library's folder holds it. Paths are compared with forward slashes and no trailing slash."""
    if not path:
        return None
    target = _folder(path)
    best, best_length = None, -1
    for library in libraries:
        for location in library.get("locations") or []:
            folder = _folder(location)
            if (target == folder or target.startswith(folder + "/")) and len(folder) > best_length:
                best, best_length = library, len(folder)
    return best


def library_among(ancestor_ids: List[str], libraries: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The library whose own folder is among an item's ancestors as Jellyfin lists them, which places an item that
    has no file to place it by, such as a season without a folder of its own; None when no library is among them."""
    ancestors = set(ancestor_ids)
    return next((library for library in libraries if library.get("id") in ancestors), None)


def library_route(library_id: Optional[str], routes: Dict[str, str]) -> Optional[str]:
    """The route set for the library: a webhook key or NO_ANNOUNCEMENTS; None when it has none and its items
    follow their kind."""
    return routes.get(library_id) if library_id else None
