---
title: How To Group Notifications
weight: 3
---

With grouping on, a webhook collects its new and upgraded items for a while and announces them together, so a season's episodes arrive as one post instead of ten.

![A grouped post: 3 new items, Stick S02E01 to S02E03, each with its title, resolution, video codec and audio](/screenshots/discord-group.png)

## Turn on grouping

On the Configuration page's Discord tab, each webhook has its own Grouping:

| Grouping | Posts |
|---|---|
| One message per item | each item on its own, the default |
| Grouped by event (new or upgraded) | one post for the new items and one for the upgraded ones |
| Grouped by kind (movies, TV, music) | one post for each kind, for new items and for upgraded ones |
| Grouped by event, arranged by kind | one post for the new items and one for the upgraded ones, each with its items arranged by kind |

New and upgraded items never share a post. Once grouping is on, two more settings appear:

- **Wait before sending (minutes)**, 1 to 60, 5 by default: how long a group collects after its first item.
- **Most items in one message**, 1 to 100, 25 by default: a group that reaches this many is sent at once.

Save, and the next items are grouped; no restart is needed.

## How grouped posts are sent

- A group that collects only one item is sent as a single post, with the single-item template.
- A group too large for one Discord message goes out as several posts, each as full as fits and numbered, such as "12 new items (2 of 2)".
- Deletions are never grouped; each is announced on its own.
- Each grouping has its own templates, which [How To Change What A Post Shows](How-To-Change-What-A-Post-Shows.md) lists.

In `config.json` the setting is the webhook's `grouping`, with `mode` `none`, `event`, `type` or `all`, `delay_minutes` and `max_items`; [Configuration Reference](Configuration-Reference.md#grouping) describes it.
