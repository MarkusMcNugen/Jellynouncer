---
title: How To Announce Books, Audiobooks And Music Videos
weight: 6
---

Jellyfin's Webhook plugin never sends books, audiobooks or music videos. Jellynouncer hears of them from Jellyfin itself, through the library events Jellyfin sends to a signed-in user, and announces each one within seconds of its arrival.

## Turn on Quick Connect in Jellyfin

Jellyfin sends library events only to a connection signed in as a user. Jellynouncer signs in as the user it reads the library as, through Quick Connect: it starts a Quick Connect request and approves it with its API key, so no password is needed. In Jellyfin, open Dashboard → General and turn on Quick Connect.

Jellyfin then lists the sign-in under Dashboard → Devices, and the log says, at each start:

{{< log >}}
[2026-12-02 20:36:29 EST][INFO][jellynouncer.webhook] Listening to Jellyfin's library events
{{< /log >}}

## The library events setting

On the Configuration page's Jellyfin tab, **Announce books, audiobooks and music videos as they arrive** is on by default (`jellyfin.live_events`).

![The Configuration page's Jellyfin tab](/screenshots/configuration-jellyfin.png)

## Without library events

While Quick Connect is off in Jellyfin, the log warns and Jellynouncer tries to sign in again every 30 minutes. Meanwhile, and with the setting off, the library sync finds new books, audiobooks and music videos instead, within its interval, 10 minutes by default. Each item is announced once, whichever way Jellynouncer hears of it. [The Library Sync](The-Library-Sync.md) explains the passes.
