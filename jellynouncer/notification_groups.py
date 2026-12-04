"""
Grouped notifications: what a webhook's grouping mode means, which template each kind of notification
uses, and the variables a batch of new or upgraded items gives a grouped template.

Grouped templates receive, besides the variables every template gets:
- new_items, upgraded_items: lists of {"item": <item dict>, "changes": [...]}, in arrival order
- categories: {"movies" | "tv" | "music" | "other": {"new": [...], "upgraded": [...]}} for each category present
- category: the category of a by-type batch, which holds one category
- total_items: the number of items in the batch
"""
from typing import Any, Dict, Iterable, Optional, Tuple

CATEGORY_BY_ITEM_TYPE = {
    "Movie": "movies",
    "Series": "tv",
    "Season": "tv",
    "Episode": "tv",
    "Audio": "music",
    "MusicAlbum": "music",
    "MusicArtist": "music",
    "MusicVideo": "music",
}

# The web interface offers none, event, type and all; the other spellings come from the README and from
# the mode names an earlier renderer checked for.
MODE_ALIASES = {
    "none": "none",
    "": "none",
    "event": "event",
    "by_event": "event",
    "event_type": "event",
    "type": "type",
    "by_type": "type",
    "content_type": "type",
    "all": "all",
    "grouped": "all",
    "both": "all",
    "smart": "all",
    "time": "all",
    "time-based": "all",
}

# TemplatesConfig attribute naming the template for each (grouping mode, action).
TEMPLATE_SETTING = {
    ("none", "new_item"): "new_item_template",
    ("none", "upgraded_item"): "upgraded_item_template",
    ("none", "deleted_item"): "deleted_item_template",
    ("event", "new_item"): "new_items_by_event_template",
    ("event", "upgraded_item"): "upgraded_items_by_event_template",
    ("type", "new_item"): "new_items_by_type_template",
    ("type", "upgraded_item"): "upgraded_items_by_type_template",
    ("all", "new_item"): "new_items_grouped_template",
    ("all", "upgraded_item"): "upgraded_items_grouped_template",
}

GROUPABLE_ACTIONS = ("new_item", "upgraded_item")


def normalize_mode(mode: Optional[str]) -> str:
    """The canonical grouping mode for a configured value; anything unrecognized means no grouping."""
    return MODE_ALIASES.get(str(mode or "").strip().lower(), "none")


def category_of(item_type: Optional[str]) -> str:
    return CATEGORY_BY_ITEM_TYPE.get(item_type or "", "other")


def template_setting(mode: str, action: str) -> str:
    """The TemplatesConfig attribute for a notification; deletions are never grouped."""
    if action not in GROUPABLE_ACTIONS:
        mode = "none"
    return TEMPLATE_SETTING.get((mode, action), TEMPLATE_SETTING[("none", "new_item")])


def batch_key(mode: str, action: str, item_type: Optional[str]) -> Tuple[str, ...]:
    """Items with the same key are sent as one message: batches never mix new and upgraded items, and a
    by-type batch holds a single category."""
    if mode == "type":
        return (action, category_of(item_type))
    return (action,)


def group_variables(entries: Iterable[Tuple[str, Dict[str, Any], Optional[list]]]) -> Dict[str, Any]:
    """Template variables for a batch given as (action, item dict, changes) entries."""
    new_items, upgraded_items, categories = [], [], {}
    for action, item, changes in entries:
        entry = {"item": item, "changes": changes or []}
        if action == "new_item":
            new_items.append(entry)
            kind = "new"
        else:
            upgraded_items.append(entry)
            kind = "upgraded"
        categories.setdefault(category_of(item.get("item_type")), {"new": [], "upgraded": []})[kind].append(entry)
    present = list(categories)
    return {
        "new_items": new_items,
        "upgraded_items": upgraded_items,
        "categories": categories,
        "category": present[0] if len(present) == 1 else "other",
        "total_items": len(new_items) + len(upgraded_items),
    }
