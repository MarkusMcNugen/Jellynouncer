---
title: How To Set Up The Jellyfin Webhook Plugin
weight: 1
---

Jellyfin tells Jellynouncer about new and removed items through its Webhook plugin. This page installs the plugin and adds the destination Jellynouncer listens on.

## Install the plugin

1. In Jellyfin, open Dashboard → Plugins → Catalog and install Webhook.
2. Restart Jellyfin when it asks.

## Add the destination

Open Dashboard → Plugins → Webhook, choose Add Generic Destination, and fill it in:

| Setting | Value |
|---|---|
| Webhook Name | any name, such as Jellynouncer |
| Webhook URL | `http://<jellynouncer-host>:1984/webhook` |
| Notification Type | Item Added and Item Deleted |
| Item Type | each kind to announce: Movies, Episodes, Seasons, Series, Albums, Songs |
| Send All Properties (ignores template) | on |

Save it. `<jellynouncer-host>` is an address at which Jellyfin reaches Jellynouncer: the address of the machine it runs on, or `jellynouncer` when both run as containers on the same Docker network.

- **Item Added** is how Jellynouncer hears of new items and of better copies of items it has.
- **Item Deleted** lets it tell a file being replaced from one being removed; see [Replacements And Deletions](Replacements-And-Deletions.md).
- Any other notification type the plugin sends, such as playback, is ignored.
- The plugin sends nothing for a kind left unticked under Item Type. Books, audiobooks and music videos are not among its kinds; Jellynouncer hears of those from Jellyfin itself, as [How To Announce Books, Audiobooks And Music Videos](How-To-Announce-Books-Audiobooks-And-Music-Videos.md) describes.

## When a webhook key is required

With Require a webhook key from Jellyfin turned on, on the Configuration page's Web interface tab, a webhook without a valid key is refused with 401. Make a key with Create a webhook key under Webhook keys on that tab; it is shown once. Then add a request header to the destination:

| Key | Value |
|---|---|
| `Authorization` | `ApiKey <key>` |

## Check that it works

Add something to a library. When Jellyfin has scanned it, the post arrives in Discord, and the count of webhooks received on the Overview goes up. At the Debug log level the log shows each webhook and what was done with it; [How To Troubleshoot](How-To-Troubleshoot.md) shows what that looks like.
