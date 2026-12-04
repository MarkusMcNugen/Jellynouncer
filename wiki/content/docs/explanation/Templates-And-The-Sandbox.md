---
title: Templates And The Sandbox
weight: 5
---

Each post is a Discord message written by a Jinja2 template. This page explains how a template becomes a post, what a template can reach, and how templates are kept across updates.

## From a template to a post

1. Jellynouncer picks the template for the kind of post and the webhook's grouping ([How To Change What A Post Shows](How-To-Change-What-A-Post-Shows.md#choose-a-template)).
2. It renders the template with the item's details, the rating services' data, the ratings line and the footer credits ([Template Reference](Template-Reference.md)). Every value the template writes with `{{ }}` is escaped for the inside of a JSON string.
3. It reads the result as JSON: the Discord message.
4. A template that fails to render, or whose result is not JSON, is tried again with the template this release ships for the post, and the log names the template and the error. When that fails too, a plain post made without a template goes out.
5. A picture at an address Discord cannot reach is uploaded with the post, and a link at a host name without a dot is left out ([How To Set The Public Address](How-To-Set-The-Public-Address.md)).

Compiled templates are kept in the data folder, and a template saved on the Templates page is used from the next post on.

## The sandbox

Templates render in Jinja2's sandboxed environment. A template can read the values it is given and call their ordinary methods; it cannot reach Python's internals, such as underscore attributes and function globals, to run code in the container.

Besides Jinja2's own, a template has these:

| Name | What it is |
|---|---|
| `default` | Jinja2's `default` filter, which also replaces a value that is None |
| `kind_name` | a filter that names a Jellyfin item kind plainly, such as Song for Audio |
| `change_name` | a filter that names an upgrade's change as the Configuration page does, such as Video codec |
| `rating_line` | a filter that writes the ratings line from `item.rating_links` |
| `nbsp` | a no-break space, to keep a mark with its value |
| `credits()` | the footer's names of the services the post shows details from |

## Templates and updates

- At every start, a template in the template folder that is a version Jellynouncer once shipped, never edited, is replaced with this release's version, whatever its line endings.
- A template you edited, and a template of your own, are kept as they are.
- A shipped template missing from the folder is copied there when the container starts.
- Restore on the Templates page puts back the version this release ships.

Jellynouncer tells an unedited template from an edited one by a list of the SHA-256 hashes of every version it has shipped, taken with LF line endings.
