"""
Notification templates: where each one lives on disk and how it is rendered.

Templates are Jinja2 files that users edit through the web interface, so they render in a sandbox: a
template can read the values it is given and call their ordinary methods, and cannot reach Python
internals (underscore attributes, function globals) to run code in the container.
"""
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import List, Optional, Union

from jinja2 import FileSystemBytecodeCache, FileSystemLoader, Undefined
from jinja2.sandbox import SandboxedEnvironment
from markupsafe import Markup

from .ratings import rating_line

# The image copies the shipped templates here (Dockerfile: COPY templates/ /app/defaults/templates/).
DEFAULT_TEMPLATES_DIR = Path("/app/defaults/templates")

# SHA-256 of every version of each shipped template, read with LF line endings (tools/template_hashes.py writes it).
SHIPPED_TEMPLATE_HASHES = Path(__file__).with_name("shipped_template_hashes.json")

# A PNG of the Jellyfin icon at a stable public address, for embed footers: the web client's own icon
# files carry a content hash in their names, and the configured server URL may be internal.
JELLYFIN_ICON_URL = "https://raw.githubusercontent.com/jellyfin/jellyfin-ux/master/branding/web/favicons/touchicon144.png"

TEMPLATE_NAME = re.compile(r"^[A-Za-z0-9_-]+$")

PathLike = Union[str, Path]


def shipped_template_names() -> frozenset:
    """The file names of the templates Jellynouncer ships, as the shipped-template manifest lists them."""
    manifest = Path(SHIPPED_TEMPLATE_HASHES)
    return frozenset(json.loads(manifest.read_text(encoding="utf-8"))) if manifest.is_file() else frozenset()


def with_lf_line_endings(content: bytes) -> bytes:
    """A template's content with each CRLF line ending read as LF. Editors on Windows, file shares and Git checkouts
    on Windows change line endings without changing what a template says or renders."""
    return content.replace(b"\r\n", b"\n")


def shipped_template_digest(content: bytes) -> str:
    """The SHA-256 the shipped-template manifest lists a template's content under: of its content with LF line
    endings, so a copy whose line endings alone were changed matches the version it was copied from."""
    return hashlib.sha256(with_lf_line_endings(content)).hexdigest()


def template_path(directory: PathLike, name: str) -> Path:
    """Returns the .j2 file for a template name. Raises ValueError unless the name is only letters, digits,
    underscores and hyphens, so no name can point outside the directory."""
    if not TEMPLATE_NAME.match(name or ""):
        raise ValueError(f"Invalid template name: {name!r}")
    return Path(directory) / f"{name}.j2"


def json_string_content(value) -> str:
    """Formats the value of a bare {{ expression }} for the inside of a JSON string literal: quotes,
    backslashes and control characters are escaped. Markup, which tojson and safe return, is left as is."""
    if isinstance(value, Markup):
        return value
    return json.dumps(str(value), ensure_ascii=False)[1:-1]


def default_when_missing(value, default_value='', boolean=False):
    """Jinja2's default filter, applied to None as well as to an undefined value; with boolean, to any false
    value. Item fields a notification lacks are None."""
    if value is None or isinstance(value, Undefined) or (boolean and not value):
        return default_value
    return value


# Plain names for Jellyfin's item kinds, as web/src/utils/notificationNames.js gives them; a kind not listed keeps its
# own name
KIND_NAMES = {
    "Audio": "Song",
    "AudioBook": "Audiobook",
    "BoxSet": "Collection",
    "MusicAlbum": "Album",
    "MusicArtist": "Artist",
    "MusicVideo": "Music video",
}


def kind_name(item_type) -> str:
    """The plain name of a Jellyfin item kind, the kind_name filter in templates."""
    return KIND_NAMES.get(item_type, item_type or "")


# Plain names for the changes an upgrade lists, as the Configuration page's Upgrades settings name them; a change not
# listed is named from its type
CHANGE_NAMES = {
    "resolution": "Resolution",
    "video_codec": "Video codec",
    "audio_codec": "Audio codec",
    "audio_channels": "Audio channels",
    "hdr_status": "HDR",
    "file_size": "File size",
    "subtitles": "Subtitles",
}


def change_name(change_type, mid_sentence: bool = False) -> str:
    """The plain name of an upgrade's change type, the change_name filter in templates; with mid_sentence it starts
    with a small letter, unless it is an acronym such as HDR."""
    name = CHANGE_NAMES.get(change_type) or str(change_type or "").replace("_", " ").capitalize()
    if mid_sentence and not name.isupper():
        name = name[:1].lower() + name[1:]
    return name


def no_credits() -> str:
    """The footer credits of a render that gathers none."""
    return ""


def create_template_environment(directory: PathLike, bytecode_cache_dir: Optional[PathLike] = None) -> SandboxedEnvironment:
    """Builds the sandboxed environment notifications render in, loading templates from directory and
    keeping compiled templates in bytecode_cache_dir when one is given. Templates produce Discord JSON, so
    bare values are JSON-escaped (json_string_content) rather than HTML-escaped. A template file that
    changes on disk (saved from the web interface, which runs in another process) is recompiled on its
    next use."""
    environment = SandboxedEnvironment(
        loader=FileSystemLoader(str(directory)),
        autoescape=False,
        finalize=json_string_content,
        trim_blocks=True,
        lstrip_blocks=True,
        cache_size=400,
        auto_reload=True,
    )
    environment.filters["default"] = environment.filters["d"] = default_when_missing
    environment.filters["kind_name"] = kind_name
    environment.filters["change_name"] = change_name
    environment.filters["rating_line"] = rating_line
    # A no-break space by name, so a template can keep a mark with its value ("📐" ~ nbsp ~ "1080p") visibly
    environment.globals["nbsp"] = "\N{NO-BREAK SPACE}"
    # The credits a footer adds for the services a post shows details from; a post's own render passes the credits it
    # gathered, so this empty one serves renders that gather none
    environment.globals["credits"] = no_credits
    if bytecode_cache_dir is not None:
        environment.bytecode_cache = FileSystemBytecodeCache(str(bytecode_cache_dir))
    return environment


def refresh_unmodified_templates(templates_dir: PathLike, defaults_dir: PathLike = DEFAULT_TEMPLATES_DIR,
                                 manifest_path: PathLike = SHIPPED_TEMPLATE_HASHES) -> List[str]:
    """Replaces each template in templates_dir that is a version Jellynouncer once shipped (listed in the
    manifest, so never edited), whatever its line endings, with the version shipped in defaults_dir, and
    returns the names replaced. A template that already says what the shipped version says is left as it
    is, as are edited templates, custom templates and templates missing from templates_dir; the entrypoint
    copies missing ones."""
    manifest_file = Path(manifest_path)
    shipped_hashes = json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.is_file() else {}
    replaced = []
    for default in sorted(Path(defaults_dir).glob("*.j2")):
        target = Path(templates_dir) / default.name
        if not target.is_file():
            continue
        current = target.read_bytes()
        if with_lf_line_endings(current) == with_lf_line_endings(default.read_bytes()):
            continue
        if shipped_template_digest(current) in shipped_hashes.get(default.name, []):
            shutil.copyfile(default, target)
            replaced.append(default.name)
    return replaced


def restore_default_template(name: str, templates_dir: PathLike, defaults_dir: PathLike = DEFAULT_TEMPLATES_DIR) -> Path:
    """Copies the shipped template of that name over the one in templates_dir and returns its path. Raises
    ValueError for an invalid name or when no shipped template has that name."""
    source = template_path(defaults_dir, name)
    if not source.is_file():
        raise ValueError(f"No default template named {name}")
    target = template_path(templates_dir, name)
    shutil.copyfile(source, target)
    return target
