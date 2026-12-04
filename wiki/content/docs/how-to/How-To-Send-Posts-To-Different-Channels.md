---
title: How To Send Posts To Different Channels
weight: 2
---

Jellynouncer has four webhooks: General, Movies, TV Shows and Music. Each kind of item goes to the webhook for its kind, and a library can be sent to another webhook or to none.

## Give each kind its own channel

1. In Discord, make a webhook in each channel: the channel's settings, then Integrations, then Webhooks, then New Webhook, and Copy Webhook URL.
2. On the Configuration page's Discord tab, paste each webhook's address into Movies, TV Shows or Music, turn it on, and save.

![The Configuration page's Discord tab](/screenshots/configuration-discord.png)

| Webhook | Takes |
|---|---|
| Movies | movies |
| TV Shows | series, seasons and episodes |
| Music | songs, albums, artists and music videos |
| General | everything else, and each kind whose own webhook is off or has no address |

With General turned off, only the kinds whose own webhook is on are announced. The addresses can come from the environment instead, `DISCORD_WEBHOOK_URL_MOVIES`, `DISCORD_WEBHOOK_URL_TV` and `DISCORD_WEBHOOK_URL_MUSIC`; a webhook given one is turned on.

## Choose where a library's items go

The Discord tab lists Jellyfin's libraries by name, each with where its items are announced:

- **By each item's kind**, the default: each item goes to the webhook for its kind.
- **A webhook**: every item of the library goes there, whatever its kind. A webhook that is off or has no address leaves the items to the webhook for their kind, and the tab warns about it.
- **Do not announce**: the library posts nothing. Its items get no history entry and are counted under Not announced on the Overview.

A library added or renamed in Jellyfin shows up on the tab at once.

## Post to a forum channel

A webhook can belong to a Discord forum channel. Jellynouncer notices this the first time Discord refuses a plain message there, and from then on sends each announcement as a forum post named after its title. To tag the posts, enter the tags' IDs in the webhook's Forum tag IDs, separated by commas; left empty, the posts get no tags.
