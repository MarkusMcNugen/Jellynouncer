---
title: Getting Started
weight: 1
---

This tutorial runs Jellynouncer beside a Jellyfin server and ends with its first post in a Discord channel. On the way it makes a Jellyfin API key and a Discord webhook, starts the container, and sets up Jellyfin's Webhook plugin to send to it.

## Requirements

- A Jellyfin server you administer.
- Docker with Docker Compose, on a machine that can reach Jellyfin and that Jellyfin can reach.
- A Discord server where you can manage webhooks.

## Get a Jellyfin API key and user ID

1. In Jellyfin, open Dashboard → API Keys and add a key named Jellynouncer. Copy the key.
2. Open Dashboard → Users and choose the user whose view of the library Jellynouncer reads, usually your own. The user's ID is in the address bar on that user's page.

## Make a Discord webhook

In Discord, open Server Settings → Integrations → Webhooks, choose New Webhook, pick the channel the posts go to, and choose Copy Webhook URL. Keep the URL private: anyone who has it can post in that channel.

## Start Jellynouncer

Save this as `docker-compose.yml`, with your own values:

```yaml
services:
  jellynouncer:
    image: markusmcnugen/jellynouncer:latest
    container_name: jellynouncer
    restart: unless-stopped
    ports:
      - "1984:1984"   # webhook service, which Jellyfin posts to
      - "1985:1985"   # web interface
    environment:
      - JELLYFIN_SERVER_URL=http://jellyfin:8096
      - JELLYFIN_API_KEY=your-jellyfin-api-key
      - JELLYFIN_USER_ID=your-jellyfin-user-id
      - JELLYFIN_PUBLIC_URL=https://jellyfin.example.com
      - DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/your-webhook-id/your-webhook-token
      - TZ=America/New_York
    volumes:
      - ./config:/app/config
      - ./data:/app/data
      - ./logs:/app/logs
      - ./templates:/app/templates
```

`JELLYFIN_SERVER_URL` is where Jellynouncer reaches Jellyfin. `JELLYFIN_PUBLIC_URL` is the address people open Jellyfin at, which posts link to; leave it out when the server address is that address already. Then start it:

```text
docker compose up -d
docker logs -f jellynouncer
```

The start script checks the container, makes the folders and copies the default configuration and templates where they are missing, then hands over to the application:

{{< log >}}
[2026-12-02 20:36:22] [INFO] [MAIN] Starting Jellynouncer Docker container initialization v2.1.0
[2026-12-02 20:36:22] [INFO] [MAIN] Process ID: 1
[2026-12-02 20:36:22] [INFO] [MAIN] Bash version: 5.2.37(1)-release
[2026-12-02 20:36:22] [INFO] [DIAG] Running system diagnostics
[2026-12-02 20:36:22] [SUCCESS] [DIAG] All required commands available
[2026-12-02 20:36:22] [SUCCESS] [DIAG] All required environment variables present
[2026-12-02 20:36:22] [INFO] [DIRS] Creating required directory structure
[2026-12-02 20:36:22] [SUCCESS] [DIRS] Directory structure ready: 0 directories created
[2026-12-02 20:36:22] [INFO] [CONFIG] Setting up configuration files
[2026-12-02 20:36:22] [INFO] [CONFIG] Configuration file exists, using existing file
[2026-12-02 20:36:22] [INFO] [CONFIG] Environment variables will override config.json values at runtime
[2026-12-02 20:36:22] [SUCCESS] [CONFIG] Configuration file is valid JSON
[2026-12-02 20:36:22] [INFO] [FILES] Processing all default files
[2026-12-02 20:36:22] [INFO] [FILES] Processing template files from /app/defaults/templates
[2026-12-02 20:36:22] [INFO] [FILES] Template processing complete: 14 found, 0 copied, 14 skipped, 0 failed
[2026-12-02 20:36:22] [SUCCESS] [FILES] All default files processed successfully (1/1)
[2026-12-02 20:36:22] [INFO] [PERMS] Managing file permissions and ownership
[2026-12-02 20:36:22] [INFO] [PERMS] Setting ownership to 99:100 for managed directories
[2026-12-02 20:36:22] [INFO] [PERMS] Ownership update complete: 4/4 directories
[2026-12-02 20:36:22] [INFO] [PERMS] Permission management complete: 4/4 directories processed
[2026-12-02 20:36:22] [INFO] [USER] Setting up application user with UID:GID 99:100
[2026-12-02 20:36:22] [SUCCESS] [USER] Created user 'jellynotify' with UID 99
[2026-12-02 20:36:22] [SUCCESS] [USER] User 'jellynotify' can write the config, templates, data and logs folders
[2026-12-02 20:36:22] [SUCCESS] [MAIN] Configuration validation successful
[2026-12-02 20:36:22] [SUCCESS] [MAIN] Jellynouncer container initialization completed successfully
[2026-12-02 20:36:22] [INFO] [MAIN] Starting application...
[2026-12-02 20:36:22] [INFO] [EXEC] Switching to user 'jellynotify' and executing: python /app/main.py
{{< /log >}}

This start found its configuration and templates from an earlier run; a first start copies them. The application then logs its settings and says where webhooks go:

{{< log >}}
[2026-12-02 20:36:22 EST][INFO][jellynouncer] ============================================================
[2026-12-02 20:36:22 EST][INFO][jellynouncer] 🎬 Jellynouncer is ready to receive webhooks!
[2026-12-02 20:36:22 EST][INFO][jellynouncer] Send webhooks to: http://192.0.2.10:1984/webhook
[2026-12-02 20:36:22 EST][INFO][jellynouncer] Health check: http://192.0.2.10:1984/health
[2026-12-02 20:36:22 EST][INFO][jellynouncer] ============================================================
{{< /log >}}

That address is the container's own, which Jellyfin reaches only from the same Docker network. From anywhere else, use the address of the machine Jellynouncer runs on, with port 1984. Once the webhook service has connected to Jellyfin, it is ready:

{{< log >}}
[2026-12-02 20:36:29 EST][INFO][jellynouncer.detector] Change detector initialized - Monitoring: resolution, video_codec, audio_codec, audio_channels, hdr_status
[2026-12-02 20:36:29 EST][INFO][jellynouncer.webhook] Change detector initialized successfully
[2026-12-02 20:36:29 EST][INFO][jellynouncer.web_database] Web database initialized at /app/data/web_interface.db
[2026-12-02 20:36:29 EST][INFO][jellynouncer.webhook] Web database initialized for statistics tracking
[2026-12-02 20:36:29 EST][INFO][jellynouncer.webhook] ============================================================
[2026-12-02 20:36:29 EST][INFO][jellynouncer.webhook] 🚀 WebhookService initialization completed successfully!
[2026-12-02 20:36:29 EST][INFO][jellynouncer.webhook] Service is ready to process Jellyfin webhooks
[2026-12-02 20:36:29 EST][INFO][jellynouncer.webhook] ============================================================
[2026-12-02 20:36:29 EST][INFO][jellynouncer.discord] Notification queue processor started
{{< /log >}}

At its first start Jellynouncer reads the whole library from Jellyfin. It stores what it finds without announcing it, so nothing already in the library is posted.

## Open the web interface

Open `http://<jellynouncer-host>:1985`. The Overview shows the library, what has been synced, and the services' health; while the first sync runs, it shows its progress.

![The Overview page](/screenshots/overview.png)

The web interface has no sign-in until you turn it on. Turn it on before it can be reached from anywhere you do not trust: [How To Turn On Sign-In And HTTPS](How-To-Turn-On-Sign-In-And-HTTPS.md).

## Set up the Jellyfin Webhook plugin

In Jellyfin, install the Webhook plugin from Dashboard → Plugins → Catalog and restart Jellyfin. Then add a Generic Destination under Dashboard → Plugins → Webhook:

| Setting | Value |
|---|---|
| Webhook URL | `http://<jellynouncer-host>:1984/webhook` |
| Notification Type | Item Added and Item Deleted |
| Item Type | each kind to announce: Movies, Episodes, Seasons, Series, Albums, Songs |
| Send All Properties (ignores template) | on |

The plugin sends nothing for an item type left unticked. [How To Set Up The Jellyfin Webhook Plugin](How-To-Set-Up-The-Jellyfin-Webhook-Plugin.md) describes each setting.

## The first post

Add something to a library. When Jellyfin has scanned it, the post arrives:

![A new movie post: The Wrecking Crew (2026), with its quality, video, audio, running time, genres and size, its IMDb, Metacritic and TMDb ratings, and a footer naming the server, IMDb via OMDb and TMDb](/screenshots/discord-movie.png)

The ratings and the services in the footer come from [rating services](How-To-Add-Ratings.md), each off until you give it a key and turn it on in the Configuration page's External services tab; without them a post shows Jellyfin's own details. If nothing arrives, [How To Troubleshoot](How-To-Troubleshoot.md) lists what to check.

## Next steps

- [How To Send Posts To Different Channels](How-To-Send-Posts-To-Different-Channels.md): movies, TV and music each to their own channel, or a library to none.
- [How To Group Notifications](How-To-Group-Notifications.md): a season's episodes in one post.
- [How To Add Ratings](How-To-Add-Ratings.md): IMDb, Rotten Tomatoes, Metacritic and more in each post.
- [How To Change What A Post Shows](How-To-Change-What-A-Post-Shows.md): edit the templates.
- [How To Announce Books, Audiobooks And Music Videos](How-To-Announce-Books-Audiobooks-And-Music-Videos.md): the kinds the plugin does not send.
- [Discord Posts](Discord-Posts.md): every kind of post Jellynouncer makes.
