---
title: How To Troubleshoot
weight: 12
---

Most problems show in the log. This page says where the log is, how to turn on Debug logging, and what common log lines mean.

## Read the log

The Logs page shows the log of each service, filtered by level, service and text, with counts of warnings and errors. The same lines are in `/app/logs` in the container, `jellynouncer.log` for the webhook service and `jellynouncer-web.log` for the web interface, and in `docker logs jellynouncer`. The lines the web interface's pages send about themselves are in `jellynouncer-client.log` alone.

![The Logs page](/screenshots/logs.png)

## Turn on Debug logging

At the default level, Info, a webhook leaves no line of its own. To see each webhook and what was done with it, set **Log detail** on the Configuration page's Server tab to **Debug (everything)**, or set `LOG_LEVEL=DEBUG` in the container's environment, and restart. Set it back afterwards: at Debug, the webhook below wrote 141 lines.

A webhook for a movie that was already stored, with nothing changed, logs where it came from, its whole body, Jellyfin's answer for the item, and then the decision:

{{< log >}}
[2026-12-02 20:46:51 EST][DEBUG][jellynouncer.webhook] Processing webhook for The Wrecking Crew (Movie) - Event: ItemAdded
[2026-12-02 20:46:51 EST][DEBUG][jellynouncer.database] Retrieved item: The Wrecking Crew
[2026-12-02 20:46:51 EST][DEBUG][jellynouncer.jellyfin] Retrieved item: The Wrecking Crew (659c52c72686071df92399851565b840)
{{< /log >}}

{{< log >}}
[2026-12-02 20:46:51 EST][DEBUG][jellynouncer.detector] No meaningful changes detected for item 659c52c72686071df92399851565b840
[2026-12-02 20:46:51 EST][DEBUG][jellynouncer.database] Successfully saved item: The Wrecking Crew (659c52c72686071df92399851565b840)
[2026-12-02 20:46:51 EST][DEBUG][jellynouncer.webhook] ✅ Webhook processed successfully: success
{{< /log >}}

No meaningful changes means the item was stored without a post; [How A Notification Is Decided](How-A-Notification-Is-Decided.md) gives every outcome.

## Common log lines

When Jellyfin stops answering, as it did here behind a proxy that answered 502, the health check, the library sync and the library events each report it:

{{< log >}}
[2026-12-02 05:45:56 EST][WARNING][jellynouncer.jellyfin] Connection health check failed: 502 Server Error: Bad Gateway
[2026-12-02 05:46:16 EST][WARNING][jellynouncer.jellyfin] Connection health check failed: 502 Server Error: Bad Gateway
[2026-12-02 05:46:16 EST][ERROR][jellynouncer.webhook] Cannot sync: Jellyfin server is not accessible
[2026-12-02 05:46:36 EST][WARNING][jellynouncer.jellyfin] Connection health check failed: 502 Server Error: Bad Gateway
[2026-12-02 05:46:40 EST][WARNING][jellynouncer.jellyfin] Connection health check failed: 502 Server Error: Bad Gateway
[2026-12-02 05:46:59 EST][WARNING][jellynouncer.webhook] Jellyfin refused the library events connection: HTTP 502
{{< /log >}}

Jellynouncer posts that the server is offline, keeps checking, and posts again when it is back, with how long it was gone; [Discord Posts](Discord-Posts.md) shows both. Nothing needs doing on Jellynouncer's side.

A rating service that drops the connection costs that post the service's ratings; the post still goes out:

{{< log >}}
[2026-12-02 19:02:20 EST][WARNING][jellynouncer.omdb] OMDb API request failed: ('Connection aborted.', ConnectionResetError(104, 'Connection reset by peer'))
{{< /log >}}

## Common problems

| What you see | What to check |
|---|---|
| Nothing reaches Discord | The plugin's destination has Item Added ticked, the item's kind ticked under Item Type, and Send All Properties on ([How To Set Up The Jellyfin Webhook Plugin](How-To-Set-Up-The-Jellyfin-Webhook-Plugin.md)); the count of webhooks received on the Overview goes up when an item is added; the webhook for the item's kind, or General, is turned on |
| Jellyfin's webhooks are refused with 401 | Require a webhook key from Jellyfin is on, and the destination sends no `Authorization: ApiKey <key>` header, or its key was revoked |
| The web interface stopped answering on 1985 | HTTPS is on, and the interface is on its HTTPS port, 9000 by default ([How To Turn On Sign-In And HTTPS](How-To-Turn-On-Sign-In-And-HTTPS.md)) |
| A post went out without its links | Jellyfin's address has no dot in its host name, which Discord refuses; the log says so once for each host. Set the public address ([How To Set The Public Address](How-To-Set-The-Public-Address.md)) |
| Books, audiobooks or music videos arrive late | Quick Connect is off in Jellyfin, so they wait for the library sync ([How To Announce Books, Audiobooks And Music Videos](How-To-Announce-Books-Audiobooks-And-Music-Videos.md)) |
| A post has no ratings | The service is off or its key was refused: use Test key on the External services tab ([How To Add Ratings](How-To-Add-Ratings.md)) |
| A template change made posts fall back to the shipped template | The template failed to render; the log names the error, and `/validate-templates` checks every template ([How To Change What A Post Shows](How-To-Change-What-A-Post-Shows.md#test-a-template)) |
