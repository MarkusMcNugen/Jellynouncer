"""
Discord's limits on a webhook message's embeds, and the check a post is measured against before it is sent: a title of
256 characters, a description of 4,096, 25 fields each with a name of 256 and a value of 1,024, a footer of 2,048, an
author name of 256, 6,000 characters across all of a message's embeds, and 10 embeds.
"""
from typing import Any, Dict, List

TITLE, DESCRIPTION, FIELDS, FIELD_NAME, FIELD_VALUE = 256, 4096, 25, 256, 1024
FOOTER, AUTHOR, TOTAL, EMBEDS = 2048, 256, 6000, 10


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def embed_characters(embed: Dict[str, Any]) -> int:
    """The characters of an embed that count toward Discord's 6,000: title, description, field names and values,
    footer text and author name."""
    fields = embed.get("fields") or []
    return (len(_text(embed.get("title"))) + len(_text(embed.get("description")))
            + sum(len(_text(field.get("name"))) + len(_text(field.get("value"))) for field in fields)
            + len(_text((embed.get("footer") or {}).get("text"))) + len(_text((embed.get("author") or {}).get("name"))))


def fit_problems(payload: Dict[str, Any]) -> List[str]:
    """What in a webhook payload breaks Discord's embed limits, in plain words; empty when the payload fits."""
    embeds = payload.get("embeds") or []
    problems = [f"{len(embeds)} embeds, over {EMBEDS}"] if len(embeds) > EMBEDS else []
    for number, embed in enumerate(embeds, 1):
        fields = embed.get("fields") or []
        checks = [("title", len(_text(embed.get("title"))), TITLE),
                  ("description", len(_text(embed.get("description"))), DESCRIPTION),
                  ("fields", len(fields), FIELDS),
                  ("footer", len(_text((embed.get("footer") or {}).get("text"))), FOOTER),
                  ("author name", len(_text((embed.get("author") or {}).get("name"))), AUTHOR)]
        checks += [(f"field {index} name", len(_text(field.get("name"))), FIELD_NAME) for index, field in enumerate(fields, 1)]
        checks += [(f"field {index} value", len(_text(field.get("value"))), FIELD_VALUE) for index, field in enumerate(fields, 1)]
        problems += [f"embed {number} {part}: {size}, over {limit}" for part, size, limit in checks if size > limit]
    total = sum(embed_characters(embed) for embed in embeds)
    if total > TOTAL:
        problems.append(f"{total} characters in all, over {TOTAL}")
    return problems


def clamped(payload: Dict[str, Any]) -> Dict[str, Any]:
    """The payload cut to Discord's limits, for the one post that cannot be split further, a single entry too large
    for a post of its own: each embed's text cut to its limit and its fields to 25, then, while the embeds are over
    6,000 characters in all, the last field dropped, and at last the description shortened."""
    def cut(text: Any, limit: int) -> Any:
        return text[:limit - 1] + "…" if isinstance(text, str) and len(text) > limit else text

    embeds = []
    for embed in (payload.get("embeds") or [])[:EMBEDS]:
        embed = dict(embed)
        embed["title"] = cut(embed.get("title"), TITLE)
        embed["description"] = cut(embed.get("description"), DESCRIPTION)
        embed["fields"] = [dict(field, name=cut(field.get("name"), FIELD_NAME), value=cut(field.get("value"), FIELD_VALUE))
                           for field in (embed.get("fields") or [])[:FIELDS]]
        embeds.append({key: value for key, value in embed.items() if value is not None})
    for embed in reversed(embeds):
        while sum(embed_characters(each) for each in embeds) > TOTAL and embed.get("fields"):
            embed["fields"] = embed["fields"][:-1]
        excess = sum(embed_characters(each) for each in embeds) - TOTAL
        if excess > 0 and isinstance(embed.get("description"), str):
            embed["description"] = cut(embed["description"], max(1, len(embed["description"]) - excess))
    return dict(payload, embeds=embeds)
