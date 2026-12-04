---
title: Configuration Reference
weight: 1
---

Every setting Jellynouncer reads, where it reads it from, and when a change takes effect. [Getting Started](Getting-Started.md) has the quick start; this page is the reference behind it.

## Where settings come from

Settings are read from three places, each overriding the one before it:

1. the defaults built into Jellynouncer;
2. `/app/config/config.json`, which the container copies from its defaults on first start when the file is missing;
3. environment variables, listed in [Environment Variables](Environment-Variables.md).

The web interface's Configuration page edits `config.json`. A save is validated as the services will run it, and refused with the reasons when it does not validate. The webhook service applies saved settings before it handles its next webhook, without a restart; the `server`, `web_interface` and `ssl` settings and the database location take effect at the next start, and the log names the ones that changed. HSTS is the exception: the web interface sends it as saved from its next response.

An environment variable wins every time the configuration is read, so a setting that has one keeps the variable's value whatever `config.json` or the web interface says: change it in the environment instead. The Configuration page shows such a setting as set by its variable.

Secrets (API keys, Discord webhook URLs, the TVDB PIN, the PFX password) are shown in the web interface as `***HIDDEN***`. Sending the placeholder back keeps the stored value, and a placeholder found in `config.json` is treated as unset.

A `config.json` that does not validate at startup stops the service, and the log lists each field at fault. One edited by hand while the service runs is logged and the running settings stay until it validates.

## A minimal configuration

The Jellyfin connection and one enabled Discord webhook are all that is required:

```json
{
  "jellyfin": {
    "server_url": "http://jellyfin:8096",
    "api_key": "your-jellyfin-api-key",
    "user_id": "your-jellyfin-user-id"
  },
  "discord": {
    "webhooks": {
      "default": {
        "name": "General",
        "url": "https://discord.com/api/webhooks/your-webhook-id/your-webhook-token",
        "enabled": true
      }
    }
  }
}
```

The same can come from `JELLYFIN_SERVER_URL`, `JELLYFIN_API_KEY`, `JELLYFIN_USER_ID` and `DISCORD_WEBHOOK_URL` instead.

## jellyfin

| Setting | Default | Meaning |
|---|---|---|
| `server_url` | required | the Jellyfin server, such as `http://jellyfin:8096` |
| `api_key` | required | an API key from Jellyfin's Dashboard → API Keys |
| `user_id` | required | the user whose view of the library is read, from the address bar on the user's page under Dashboard → Users |
| `public_url` | none | the address people open Jellyfin at, such as `https://jellyfin.example.com`, for the links and pictures in Discord posts and the pictures in the web interface's item windows; without it, `server_url` serves for them. See [How To Set The Public Address](How-To-Set-The-Public-Address.md) |
| `client_name`, `client_version` | `Jellynouncer-Discord-Webhook`, `1.0.0` | how Jellynouncer names itself to Jellyfin |
| `device_name`, `device_id` | `jellynouncer-webhook-service`, `jellynouncer-discord-webhook-001` | the device Jellyfin lists it under in Dashboard → Devices |
| `live_events` | `true` | listen to Jellyfin's library events to announce books, audiobooks and music videos as they arrive; see [How To Announce Books, Audiobooks And Music Videos](How-To-Announce-Books-Audiobooks-And-Music-Videos.md) |

## discord

### Webhooks

`discord.webhooks` holds four webhooks, `default`, `movies`, `tv` and `music`:

| Setting | Default | Meaning |
|---|---|---|
| `url` | none | the Discord webhook URL; URLs from the Canary and PTB clients, `discordapp.com` and versioned API paths are accepted |
| `name` | required | the name shown in the web interface and logs |
| `enabled` | `false` (the shipped file enables `default`) | whether notifications go to it |
| `forum_tag_ids` | `[]` | when the webhook belongs to a forum channel, the IDs of the tags each post gets. Jellynouncer notices a forum channel on its own the first time Discord refuses a plain message there, and from then on sends each announcement as a post named after its title |
| `grouping.mode` | `none` | `none`, `event`, `type` or `all`, as in [Grouping](#grouping) |
| `grouping.delay_minutes` | `5` | how long a group collects after its first notification |
| `grouping.max_items` | `25` | a group is sent as soon as it holds this many |

An item goes to the webhook for its kind when that webhook is enabled and has a URL, and to `default` otherwise: `movies` takes `Movie`; `tv` takes `Series`, `Season` and `Episode`; `music` takes `Audio`, `MusicAlbum`, `MusicArtist` and `MusicVideo`. Validation needs at least one enabled webhook with a URL.

### Libraries

`discord.library_routes` sends a Jellyfin library's items to a webhook other than the one for their kind, or announces nothing for that library. It maps a library's id to `default`, `movies`, `tv`, `music` or `none`:

```json
"library_routes": {
  "4c3b2a1f0e9d8c7b6a5f4e3d2c1b0a99": "tv",
  "0f1e2d3c4b5a69788796a5b4c3d2e1f0": "none"
}
```

A library without an entry leaves each item to the webhook for its kind, and so does one routed to a webhook that is off or has no URL. A library routed to `none` posts nothing: its items get no history entry and are counted under Not announced on the Overview. Jellynouncer learns an item's library from the folder its file is in, or, for an item without a file of its own such as a season without a folder, from the library Jellyfin lists among the item's parents. It reads the list of libraries from Jellyfin every 30 minutes, and again for an item in none of the libraries listed, at most once a minute, so a library added in Jellyfin is known from its first item.

The Configuration page's Discord tab lists the libraries by name with a setting for each and says where each library's items will post, so the IDs never need looking up. A library added or renamed in Jellyfin shows up there at once; a setting for a library Jellyfin does not have is listed too, so it can be removed.

### Grouping

With grouping on, a webhook collects its new and upgraded items and sends them as one message when the delay ends or the group is full; deletions are always sent one by one. A group of one is sent with the single-item template. A group too large for one post goes out in as many posts as Discord's limits need, each as full as fits and numbered, such as "12 new items (2 of 2)".

| Mode | Groups by | Templates |
|---|---|---|
| `none` | nothing: one message per item | `new_item`, `upgraded_item` |
| `event` | new or upgraded | `new_items_by_event`, `upgraded_items_by_event` |
| `type` | content type, within new or upgraded | `new_items_by_type`, `upgraded_items_by_type` |
| `all` | new or upgraded, with the items arranged by content type within the message | `new_items_grouped`, `upgraded_items_grouped` |

`by_event`, `event_type`, `by_type`, `content_type`, `grouped` and `both` are accepted as other names for these modes.

When Discord says to slow down, sends wait as long as it asks.

## notifications

### Watched properties

A stored item that comes back changed is announced as upgraded when a property in `notifications.watch_changes` changed, unless its resolution, its audio channels or its HDR format got worse, which is stored without a notification. Other changes for the worse are left out of an upgrade's list.

| Setting | Default | Compares |
|---|---|---|
| `resolution` | `true` | the resolution Jellyfin names from the width and height, so a new copy that only crops the picture differently is not a change |
| `video_codec` | `true` | the video codec |
| `audio_codec` | `true` | the audio codec |
| `audio_channels` | `true` | the number of audio channels |
| `hdr_status` | `true` | the video range: SDR, HDR10, Dolby Vision and so on |
| `file_size` | `false` | the file size, when it changes by more than 10 % |
| `subtitles` | `false` | the subtitle tracks; off by default because a subtitle download would announce the item as upgraded |

### Resolution names

Posts name a video's resolution from its width and height, as Jellyfin does: a widescreen 1920x800 film is 1080p, and a 3840x1600 one is 4K.

| Setting | Default | Meaning |
|---|---|---|
| `resolution_names` | `jellyfin` | how posts, upgrade messages and `item.resolution` name the resolutions above 1080p: `jellyfin` names them 4K and 8K, as Jellyfin's own interface does, and `height` names them 2160p and 4320p |

### Deletion posts

| Setting | Default | Meaning |
|---|---|---|
| `deletion_file` | `name` | what a deletion post shows of the removed file, as the template variable `deleted_file`: `name` its file name, `path` its full path on the server, `none` nothing |

### Colors

`notifications.colors` sets the embed color of each kind of notification, as a decimal RGB number. The first change in an upgrade's list decides its color, and an upgrade whose changes are only file size or subtitles takes `resolution_upgrade`. A kind the file leaves out takes its default.

| Setting | Default | Used for |
|---|---|---|
| `new_item` | `65280` (green) | new items |
| `resolution_upgrade` | `16766720` (gold) | a resolution change |
| `codec_upgrade` | `16747520` (orange) | a video codec change |
| `audio_upgrade` | `9662683` (purple) | an audio codec or channel change |
| `hdr_upgrade` | `16716947` (pink) | an HDR change |
| `provider_update` | `2003199` (blue) | a change of external IDs |
| `deleted_item` | `16711680` (red) | deleted items |

### Filters

| Setting | Default | Meaning |
|---|---|---|
| `filter_deletes` | `true` | holds each deletion for 30 seconds; an addition of the same title in that time is the file being replaced, and a deletion nothing replaces is announced once the item has stayed gone for `deletion_wait_minutes`. Off, deletions are announced at once |
| `deletion_wait_minutes` | `60` | how long a deleted item must stay gone before its deletion is announced; one that comes back in that time, under its own id or as a rename, is never announced. `0` announces right after the 30-second check |
| `filter_renames` | `true` | a replacement with the same content is a rename or move and is not announced |

## templates

| Setting | Default | Meaning |
|---|---|---|
| `directory` | `/app/templates` | where the templates are |
| `new_item_template`, `upgraded_item_template`, `deleted_item_template` | `new_item.j2`, `upgraded_item.j2`, `deleted_item.j2` | single notifications |
| `new_items_by_event_template`, `upgraded_items_by_event_template` | `new_items_by_event.j2`, `upgraded_items_by_event.j2` | `event` grouping |
| `new_items_by_type_template`, `upgraded_items_by_type_template` | `new_items_by_type.j2`, `upgraded_items_by_type.j2` | `type` grouping |
| `new_items_grouped_template`, `upgraded_items_grouped_template` | `new_items_grouped.j2`, `upgraded_items_grouped.j2` | `all` grouping |

`new_item_template` and `upgraded_item_template` must exist for the configuration to validate. A template that fails to render falls back to the shipped one. At startup, templates nobody has edited are replaced with this release's versions. [Template Reference](Template-Reference.md) covers writing them.

## metadata_services

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true` | turns every rating service on or off |
| `omdb.enabled`, `omdb.api_key` | `false`, none | OMDb: IMDb ratings and more; a free key allows 1,000 requests a day |
| `tmdb.enabled`, `tmdb.api_key` | `false`, none | TMDb: ratings, posters and artwork |
| `tvdb.enabled`, `tvdb.api_key`, `tvdb.subscriber_pin` | `false`, none, none | TheTVDB v4; a user-supported key also needs its subscriber PIN |
| `mdblist.enabled`, `mdblist.api_key` | `false`, none | MDBList: current Rotten Tomatoes and Metacritic scores; a free key allows 1,000 lookups a day |
| `cache_duration_hours` | `168` | how long a fetched rating is reused, 1 to 8760 |
| `tvdb_cache_ttl_hours` | `24` | how long TheTVDB responses are reused, 1 to 8760 |
| `request_timeout_seconds`, `retry_attempts` | `10`, `3` | TheTVDB's request timeout and retries |
| `rate_limit_wait_seconds` | `60` | the longest rate limit a TheTVDB lookup waits out, 0 to 3600; when TheTVDB asks for a longer wait, the notification goes out without its data. Set on the Configuration page's External services tab |
| `wikidata_links` | `true` | looks up a film's or series' Rotten Tomatoes and Metacritic pages on Wikidata by its IMDb id, free and without a key, so those ratings link to the title's own page; off, they link to each site's search |

A service is used when it is enabled and has a key. Keys come from [omdbapi.com](https://www.omdbapi.com/apikey.aspx), [themoviedb.org](https://developer.themoviedb.org/docs/getting-started), [thetvdb.com](https://thetvdb.com/api-information) and [mdblist.com](https://mdblist.com/preferences/) (Preferences, API). [Ratings And Their Sources](Ratings-And-Their-Sources.md) says which service each score and link comes from.

## database

| Setting | Default | Meaning |
|---|---|---|
| `path` | `/app/data/jellyfin_items.db` | the library database; takes effect at the next start |
| `wal_mode` | `true` | SQLite write-ahead logging; takes effect at the next start |
| `vacuum_interval_hours` | `24` | how often the database is compacted, 1 to 168 |
| `deleted_item_retention_days` | `7` | how long an item removed from Jellyfin is kept, so one moved out of the library and back, or renamed, is recognized instead of announced as new. Kept items are not counted on the Overview, and a full check that reads the whole library without an error marks the items it did not see as deleted |
| `sync_interval_minutes` | `10` | minutes between the library sync passes that read only the items Jellyfin saved since the last pass, 5 to 1440. A pass also runs right after a start, so a restart catches up in seconds |
| `full_sync_hour` | `3` | hour of the day, 0 to 23 in the container's time zone, from which the daily full check runs. It reads every item and marks the ones Jellyfin does not have as deleted; a check that cannot reach Jellyfin runs again at the next pass |

## server

| Setting | Default | Meaning |
|---|---|---|
| `port` | `1984` | the webhook service's port in the container. Set `PORT` instead to move it, which the image's health check follows |
| `log_level` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`, for every process |
| `run_mode` | `all` | `all`, `webhook` or `web`: which services run. Set `JELLYNOUNCER_RUN_MODE` instead for a single-service container, which the image's health check follows |
| `data_dir` | `/app/data` | where the web database, the sign-in secret, the failed sign-in and ban records, the template cache, the initial-sync marker, the HTTPS files and the record of the version that last started are kept |
| `log_dir` | `/app/logs` | where the launcher, the webhook service and the web interface write their logs, and where the Logs page reads them |
| `force_color_output`, `disable_color_output` | `false`, `false` | colored log lines on or off; `FORCE_COLOR` and `NO_COLOR` do the same |

## web_interface and ssl

The web interface listens over HTTP on `web_interface.port`, 1985 by default. HTTPS replaces it on another port when either of these is set up, `ssl` first:

| Setting | Default | Meaning |
|---|---|---|
| `ssl.enabled` | `false` | serve HTTPS with the certificate below |
| `ssl.cert_type` | none | `pem` or `pfx` |
| `ssl.cert_path`, `ssl.key_path`, `ssl.chain_path` | none | a PEM certificate, its key and an optional chain |
| `ssl.pfx_password` | none | the password of a PFX bundle given as `cert_path` |
| `ssl.port` | `9000` | the HTTPS port |
| `web_interface.ssl_enabled`, `ssl_cert_path`, `ssl_key_path`, `ssl_port` | `false`, none, none, `9000` | the same for a PEM pair, as the Configuration page's HTTPS tab sets them when a certificate is uploaded or generated |
| `ssl.hsts_enabled`, `ssl.hsts_max_age` | `false`, `31536000` | send `Strict-Transport-Security: max-age=<seconds>` on HTTPS responses, telling browsers to use only HTTPS for that long; `0` tells them to forget it. Leave it off with a self-signed certificate: a browser that has seen it refuses to let anyone past that certificate's warning |

These take effect at the next start, HSTS from the next response. When the certificate and key cannot be loaded, the web interface stays on HTTP on `web_interface.port` and logs why.

## backup

The web interface's Backups page edits these, and they apply as they are saved.

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true` | scheduled backups on or off |
| `schedule` | `daily` | `hourly`, `daily`, `weekly` or `disabled` |
| `backup_time` | `02:00` | the time of day for daily and weekly backups, in the container's time zone |
| `retention_days`, `max_backups` | `30`, `10` | backups older than this, or past this count, are deleted; the newest three are always kept |
| `compress` | `true` | write `.tar.gz` archives instead of folders |
| `backup_config`, `backup_database`, `backup_templates`, `backup_ssl`, `backup_logs` | `true`, `true`, `true`, `false`, `false` | what a backup holds |
| `backup_dir` | `data/backups` | where backups are written |
| `auto_backup_before_upgrade` | `true` | on the first start of a new version, back up what the settings above include before either service opens a database. A new install has nothing to back up, and a backup that fails is logged while the start goes on |

## Settings that are not read

Jellynouncer does not read these. A `config.json` that still holds them loads; the log names them once, and saving the Configuration page removes them from the file. The `HOST` environment variable changes only the address the start log gives; both services listen on every interface.

| Setting | Instead |
|---|---|
| `discord.routing`, `discord.rate_limit` | a notification goes to the enabled webhook for its kind; sends wait out Discord's own rate limits |
| `web_interface.enabled`, `web_interface.host`, `server.host` | the run mode decides what runs; both services listen on every interface |
| `web_interface.auth_enabled`, `web_interface.username`, `web_interface.password` | sign-in and the accounts are kept in the web database, as in [How To Turn On Sign-In And HTTPS](How-To-Turn-On-Sign-In-And-HTTPS.md) |
| `web_interface.jwt_secret` | `JWT_SECRET_KEY`, or the generated secret |
| `ssl.force_https` | with HTTPS on, the web interface serves HTTPS only |
| `omdb.base_url`, `tmdb.base_url`, `tvdb.base_url`, `tvdb.access_mode` | each client uses its service's own address; TheTVDB logs in with the PIN when one is set |
| `server.environment`, `server.development_mode`, `server.show_docker_interfaces`, `server.allowed_hosts` | the environment variables `ENVIRONMENT`, `JELLYNOUNCER_DEV_MODE`, `JELLYNOUNCER_DISPLAY_DOCKER`, and `JELLYNOUNCER_ALLOWED_HOSTS` with `JELLYNOUNCER_PRODUCTION` set; see [Environment Variables](Environment-Variables.md) |
| `backup.notification_on_success`, `backup.notification_on_failure` | backups are reported in the log and listed on the Backups page |

## Sign-in and webhook authentication

Whether the web interface requires sign-in, and whether webhooks need an API key, are kept in the web database, not in `config.json`. Change them on the Configuration page's Web interface tab, or with `PUT /api/auth/settings` ([Web API Reference](Web-API-Reference.md#authentication)). Sign-in tokens are signed with `JWT_SECRET_KEY` when it is set to 32 bytes or more, and otherwise with a secret generated on first start and kept in the data directory as `jwt_secret`, readable only by its owner.

## Examples

<details>
<summary><b>Movies and TV in channels of their own, grouped</b></summary>

```json
{
  "discord": {
    "webhooks": {
      "default": {"name": "General", "enabled": true, "url": "https://discord.com/api/webhooks/1/general"},
      "movies": {
        "name": "Movies", "enabled": true, "url": "https://discord.com/api/webhooks/2/movies",
        "grouping": {"mode": "event", "delay_minutes": 5, "max_items": 10}
      },
      "tv": {
        "name": "TV Shows", "enabled": true, "url": "https://discord.com/api/webhooks/3/tv",
        "grouping": {"mode": "all", "delay_minutes": 3, "max_items": 15}
      }
    }
  }
}
```

Music goes to `default`, since the `music` webhook is not enabled.

</details>

<details>
<summary><b>HTTPS with a PEM certificate</b></summary>

```json
{
  "ssl": {
    "enabled": true,
    "cert_type": "pem",
    "cert_path": "/app/data/ssl/cert.pem",
    "key_path": "/app/data/ssl/key.pem",
    "port": 9000
  }
}
```

Publish port 9000 from the container. From the next start the web interface is at `https://<host>:9000`, instead of on 1985.

</details>
