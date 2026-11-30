"""
Notification templates: where each one lives on disk and how it is rendered.

Templates are Jinja2 files that users edit through the web interface, so they render in a sandbox: a
template can read the values it is given and call their ordinary methods, and cannot reach Python
internals (underscore attributes, function globals) to run code in the container.
"""
import json
import re
import shutil
from pathlib import Path
from typing import Optional, Union

from jinja2 import FileSystemBytecodeCache, FileSystemLoader
from jinja2.sandbox import SandboxedEnvironment
from markupsafe import Markup

# The image copies the shipped templates here (Dockerfile: COPY templates/ /app/defaults/templates/).
DEFAULT_TEMPLATES_DIR = Path("/app/defaults/templates")

# A PNG of the Jellyfin icon at a stable public address, for embed footers: the web client's own icon
# files carry a content hash in their names, and the configured server URL may be internal.
JELLYFIN_ICON_URL = "https://raw.githubusercontent.com/jellyfin/jellyfin-ux/master/branding/web/favicons/touchicon144.png"

TEMPLATE_NAME = re.compile(r"^[A-Za-z0-9_-]+$")

PathLike = Union[str, Path]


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


def create_template_environment(directory: PathLike, bytecode_cache_dir: Optional[PathLike] = None) -> SandboxedEnvironment:
    """Builds the sandboxed environment notifications render in, loading templates from directory and
    keeping compiled templates in bytecode_cache_dir when one is given. Templates produce Discord JSON, so
    bare values are JSON-escaped (json_string_content) rather than HTML-escaped."""
    environment = SandboxedEnvironment(
        loader=FileSystemLoader(str(directory)),
        autoescape=False,
        finalize=json_string_content,
        trim_blocks=True,
        lstrip_blocks=True,
        cache_size=400,
        auto_reload=False,
    )
    if bytecode_cache_dir is not None:
        environment.bytecode_cache = FileSystemBytecodeCache(str(bytecode_cache_dir))
    return environment


def restore_default_template(name: str, templates_dir: PathLike, defaults_dir: PathLike = DEFAULT_TEMPLATES_DIR) -> Path:
    """Copies the shipped template of that name over the one in templates_dir and returns its path. Raises
    ValueError for an invalid name or when no shipped template has that name."""
    source = template_path(defaults_dir, name)
    if not source.is_file():
        raise ValueError(f"No default template named {name}")
    target = template_path(templates_dir, name)
    shutil.copyfile(source, target)
    return target
