---
title: The Library Sync
weight: 2
---

Jellynouncer keeps its own record of the library, so it can tell a new item from a better copy of one it has. The library sync keeps that record in step with Jellyfin. It stores what it finds without announcing it, apart from new books, audiobooks and music videos, which the Webhook plugin never sends.

## The passes

| Pass | When | Reads |
|---|---|---|
| The first sync | at the first start | the whole library |
| A changes pass | right after each start, then every 10 minutes, `database.sync_interval_minutes` | the items Jellyfin saved since the last pass |
| The full check | once a day, from 03:00 in the container's time zone, `database.full_sync_hour` | every item, marking the ones Jellyfin does not have as deleted |

A full check that cannot reach Jellyfin runs again at the next pass, and only a full check that reads the whole library without an error marks items deleted.

A changes pass on a library of about 101,000 items:

{{< log >}}
[2026-12-02 21:07:16 EST][INFO][jellynouncer.webhook] Starting a changes library sync pass
[2026-12-02 21:07:16 EST][INFO][jellynouncer.webhook] Starting changes library sync...
[2026-12-02 21:07:16 EST][INFO][jellynouncer.webhook] Starting streaming sync with adaptive batch sizing
[2026-12-02 21:07:18 EST][INFO][jellynouncer.webhook] Library sync pass ended: success
{{< /log >}}

The full check on the same library, from its start to its end:

{{< log >}}
[2026-12-02 03:00:24 EST][INFO][jellynouncer.webhook] Starting a full library sync pass
[2026-12-02 03:00:24 EST][INFO][jellynouncer.webhook] Starting background library sync...
[2026-12-02 03:00:24 EST][INFO][jellynouncer.webhook] Starting streaming sync with adaptive batch sizing
[2026-12-02 03:00:26 EST][INFO][jellynouncer.jellyfin] Library streaming: 101024 items, using adaptive batch size of 500
{{< /log >}}

{{< log >}}
[2026-12-02 03:31:35 EST][INFO][jellynouncer.webhook] ╭──────────────────────────────────────────────────────────────────╮
[2026-12-02 03:31:35 EST][INFO][jellynouncer.webhook] │ 🎉  Sync Complete: 101,024 items in 30m 56s                      │
[2026-12-02 03:31:35 EST][INFO][jellynouncer.webhook] ├──────────────────────────────────────────────────────────────────┤
[2026-12-02 03:31:35 EST][INFO][jellynouncer.webhook] │ 🆕  New items: 5                                                 │
[2026-12-02 03:31:35 EST][INFO][jellynouncer.webhook] │ 🔄  Updated: 37                                                  │
[2026-12-02 03:31:35 EST][INFO][jellynouncer.webhook] │ ❌  Errors: 0                                                    │
[2026-12-02 03:31:35 EST][INFO][jellynouncer.webhook] ╰──────────────────────────────────────────────────────────────────╯
[2026-12-02 03:31:35 EST][INFO][jellynouncer.webhook] Library sync pass ended: success
{{< /log >}}

While a pass that reads the whole library runs, the Overview shows its progress, speed and time left, and the log reports them after each batch:

{{< log >}}
[2026-12-01 19:13:46 EST][INFO][jellynouncer.webhook] Library sync: 500 of 101,020 items stored (0%), 40 items/s, about 42m 1s left
{{< /log >}}

`POST /sync` on the webhook service starts a full sync by hand ([Web API Reference](Web-API-Reference.md#post-sync)).

## What the database keeps

The library database is SQLite, at `/app/data/jellyfin_items.db` by default. For each item it keeps:

- its id, name and kind, and its series, season and episode numbers and year;
- its video height and width, codec, profile, range, frame rate, bit rate and bit depth;
- its audio codec, channels, language, bit rate and sample rate;
- the count, languages and formats of its subtitle tracks;
- its file's path and size, and its library;
- the whole item as Jellyfin returned it, compressed, with Jellyfin's ETag for it, so a full check reads an item whole again only when Jellyfin has saved it since;
- a hash of the details the change detector compares.

An item removed from Jellyfin is kept, marked deleted, for 7 days, `database.deleted_item_retention_days`, so an item moved out of the library and back, or renamed, is recognized instead of announced as new. The database is compacted every 24 hours, `database.vacuum_interval_hours`.
