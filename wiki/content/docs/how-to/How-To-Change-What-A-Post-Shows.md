---
title: How To Change What A Post Shows
weight: 5
---

Every post is made by a Jinja2 template that writes the Discord message as JSON. This page edits one; [Template Reference](Template-Reference.md) lists every variable a template gets, and [Discord Posts](Discord-Posts.md) shows what the shipped templates make.

## Choose a template

| Post | Template | Setting |
|---|---|---|
| a new item | `new_item.j2` | `templates.new_item_template` |
| an upgrade | `upgraded_item.j2` | `templates.upgraded_item_template` |
| a deletion | `deleted_item.j2` | `templates.deleted_item_template` |
| a group, by event | `new_items_by_event.j2`, `upgraded_items_by_event.j2` | `templates.new_items_by_event_template`, `upgraded_items_by_event_template` |
| a group, by type | `new_items_by_type.j2`, `upgraded_items_by_type.j2` | `templates.new_items_by_type_template`, `upgraded_items_by_type_template` |
| a group, by both | `new_items_grouped.j2`, `upgraded_items_grouped.j2` | `templates.new_items_grouped_template`, `upgraded_items_grouped_template` |
| the server going offline or coming back | `server_status.j2` | none |

`new_item-full.j2` and `upgraded_item-full.j2` show every detail Jellynouncer has, and `new_item-compact.j2` and `upgraded_item-compact.j2` only the essentials. To use one, set the template setting to its file name on the Configuration page's Templates tab.

## Edit it in the browser

1. Open the Templates page and choose the template, or add one of your own.
2. Edit it. The editor completes every variable and filter as you type, such as `item.` or `|`, and its Template guide panel lists what a template can use.
3. Save it. A template whose Jinja2 syntax does not parse is refused, with the error and its line. The next post uses the saved template; no restart is needed.
4. To start over, Restore puts back the version this release ships.

![The Templates page](/screenshots/templates.png)

The templates live in `/app/templates` in the container, so you can also edit them in that folder with any editor.

## Edited templates and updates

At every start, a template nobody edited is replaced with the version the new release ships, so it gets the release's fixes. A template you edited is kept as it is. To go back to the shipped version, use Restore on the Templates page, or delete the file and restart: a template missing from the folder is put back at start.

## Values in the JSON

A template writes JSON, and every value it writes with `{{ }}` is escaped for the inside of a JSON string, so quotes, backslashes and line breaks in a title or an overview cannot break the message. Both of these give valid JSON, even for a title such as `The "Real" Story`:

```jinja2
"title": "{{ item.name }}"
"title": {{ item.name | tojson }}
```

`tojson` writes the quotes itself, and it is the way to write a value outside quotes: a missing value becomes `null`, true and false become `true` and `false`, and a list becomes a JSON list. Between hand-written quotes a missing value reads as the word None, so give it a default there:

```jinja2
"description": "{{ item.overview | default('') }}"
```

Build a value from several parts inside parentheses, then apply `tojson` to the whole:

```jinja2
"title": {{ (item.series_name ~ " S" ~ "%02d" | format(item.season_number) ~ "E" ~ "%02d" | format(item.episode_number)) | tojson }}
"description": {{ ("**" ~ item.name ~ "**" ~ ((": " ~ item.tagline) if item.tagline else "")) | tojson }}
```

Apply `default` and `truncate` before `tojson`, and join a list before it:

```jinja2
"title": {{ item.name | default('Unknown') | truncate(256, True, '...') | tojson }}
"value": {{ item.genres | join(', ') | tojson }}
```

Numbers and `true` or `false` need no quotes:

```jinja2
"color": {{ color }},
"inline": true
```

## Optional details

Many details are empty for some items: a book has no video codec, an episode may have no tagline. Test a value before you show it:

```jinja2
{% if item.tagline %}
{
  "name": "Tagline",
  "value": {{ item.tagline | truncate(1024, True, '...') | tojson }},
  "inline": false
},
{% endif %}
```

## Discord's limits

A title holds 256 characters, a description 4,096, a field's value 1,024, and a post at most 25 fields and 6,000 characters in all ([Template Reference](Template-Reference.md#discords-limits)). Cut long text with `truncate`, and count fields when a template adds them in a loop. A grouped post too large for one message is split into numbered posts on its own.

## Test a template

The webhook service renders every template with sample items, a movie, an episode, an upgrade with changes, a group and the rest, and reports whether each one makes a valid Discord message. Ask it with a webhook key, made with Create a webhook key under Webhook keys on the Configuration page's Web interface tab:

```bash
curl -H "Authorization: ApiKey <key>" http://<host>:1984/validate-templates
```

[Web API Reference](Web-API-Reference.md#get-validate-templates) shows its answer. Real items can lack details the samples have, such as an overview, so give a value that may be missing a default or test it with `{% if %}`. When a real post goes out wrong, the Logs page shows the template's error; a template that fails to render falls back to the shipped one, so a broken edit never stops announcements.
