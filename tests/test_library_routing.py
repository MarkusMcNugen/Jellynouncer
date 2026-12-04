"""An item's library is the one whose folder holds its file, the deepest such folder winning; a library route is
looked up by library id."""
from jellynouncer.library_routing import NO_ANNOUNCEMENTS, library_of, library_route

LIBRARIES = [
    {"id": "m", "name": "Movies", "kind": "movies", "locations": ["/data/media/movies"]},
    {"id": "k", "name": "Movies - Kids", "kind": "movies", "locations": ["/data/media/movies/kids/"]},
    {"id": "t", "name": "Shows", "kind": "tvshows", "locations": ["/data/media/tv", "/mnt/disk2/tv"]},
    {"id": "w", "name": "Windows", "kind": None, "locations": ["D:\\Media\\Other"]},
]


def test_the_deepest_library_folder_holding_the_path_wins():
    assert library_of("/data/media/movies/Arrival (2016)/Arrival.mkv", LIBRARIES)["id"] == "m"
    assert library_of("/data/media/movies/kids/Up (2009)/Up.mkv", LIBRARIES)["id"] == "k"
    assert library_of("/mnt/disk2/tv/Lost/Season 1/S01E01.mkv", LIBRARIES)["id"] == "t"


def test_a_folder_name_that_only_starts_the_same_is_not_a_match():
    assert library_of("/data/media/movies-old/x.mkv", LIBRARIES) is None


def test_windows_paths_and_a_library_folder_itself_match():
    assert library_of("D:\\Media\\Other\\clip.mp4", LIBRARIES)["id"] == "w"
    assert library_of("/data/media/tv", LIBRARIES)["id"] == "t"
    assert library_of(None, LIBRARIES) is None


def test_a_route_is_looked_up_by_library_id():
    routes = {"k": "movies", "w": NO_ANNOUNCEMENTS}
    assert [library_route(library_id, routes) for library_id in ("k", "w", "m", None)] == \
        ["movies", NO_ANNOUNCEMENTS, None, None]
