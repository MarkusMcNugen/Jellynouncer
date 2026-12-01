# Jellynouncer configuration guide

Every setting Jellynouncer reads, where it reads it from, and when a change takes effect. The [README](../README.md) has the quick start; this guide is the reference behind it.

<details>
<summary><b>Contents</b></summary>

- [Where settings come from](#where-settings-come-from)
- [A minimal configuration](#a-minimal-configuration)
- [jellyfin](#jellyfin)
- [discord](#discord)
- [notifications](#notifications)
- [templates](#templates)
- [metadata_services](#metadata_services)
- [database](#database)
- [server](#server)
- [web_interface and ssl](#web_interface-and-ssl)
- [backup](#backup)
- [Environment variables](#environment-variables)
- [Retired settings](#retired-settings)
- [Sign-in and webhook authentication](#sign-in-and-webhook-authentication)
- [Examples](#examples)
- [Troubleshooting](#troubleshooting)

</details>

## Where settings come from

Settings are read from three places, each overriding the one before it:

1. the defaults built into Jellynouncer;
2. `/app/config/config.json`, which the container copies from its defaults on first start when the file is missing;
3. environment variables, listed [below](#environment-variables).

The web interface edits `config.json`. A save is validated as the services will run it, and refused with the reasons when it does not validate. The webhook service applies saved settings before it handles its next webhook, without a restart; the `server`, `web_interface` and `ssl` settings and the database location take effect at the next start, and the log names the ones that changed. HSTS is the exception: the web interface sends it as saved from its next response.

An environment variable wins every time the configuration is read, so a setting that has one keeps the variable's value whatever `config.json` or the web interface says: change it in the environment instead.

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
| `client_name`, `client_version` | `Jellynouncer-Discord-Webhook`, `1.0.0` | how Jellynouncer names itself to Jellyfin |
| `device_name`, `device_id` | `jellynouncer-webhook-service`, `jellynouncer-discord-webhook-001` | the device Jellyfin lists it under in Dashboard → Devices |

## discord

### Webhooks

`discord.webhooks` holds four webhooks, `default`, `movies`, `tv` and `music`:

| Setting | Default | Meaning |
|---|---|---|
| `url` | none | the Discord webhook URL; URLs from the Canary and PTB clients, `discordapp.com` and versioned API paths are accepted |
| `name` | required | the name shown in the web interface and logs |
| `enabled` | `false` (the shipped file enables `default`) | whether notifications go to it |
| `grouping.mode` | `none` | `none`, `event`, `type` or `all`, as below |
| `grouping.delay_minutes` | `5` | how long a group collects after its first notification |
| `grouping.max_items` | `25` | a group is sent as soon as it holds this many |

An item goes to the webhook for its kind when that webhook is enabled and has a URL, and to `default` otherwise: `movies` takes `Movie`; `tv` takes `Series`, `Season` and `Episode`; `music` takes `Audio`, `MusicAlbum` and `MusicArtist`. Validation needs at least one enabled webhook with a URL.

### Grouping

With grouping on, a webhook collects its new and upgraded items and sends them as one message when the delay ends or the group is full; deletions are always sent one by one. A group of one is sent with the single-item template.

| Mode | Groups by | Templates |
|---|---|---|
| `none` | nothing: one message per item | `new_item`, `upgraded_item` |
| `event` | new or upgraded | `new_items_by_event`, `upgraded_items_by_event` |
| `type` | content type, within new or upgraded | `new_items_by_type`, `upgraded_items_by_type` |
| `all` | both | `new_items_grouped`, `upgraded_items_grouped` |

`by_event`, `event_type`, `by_type`, `content_type`, `grouped` and `both` are accepted as other names for these modes.

Sends wait out the rate limits Discord answers with.

## notifications

### Watched properties

A stored item that comes back changed is announced as upgraded when a property in `notifications.watch_changes` changed, unless its resolution, its audio channels or its HDR format got worse, which is stored without a notification. Other changes for the worse are left out of an upgrade's list.

| Setting | Default | Compares |
|---|---|---|
| `resolution` | `true` | the video height |
| `video_codec` | `true` | the video codec |
| `audio_codec` | `true` | the audio codec |
| `audio_channels` | `true` | the number of audio channels |
| `hdr_status` | `true` | the video range: SDR, HDR10, Dolby Vision and so on |
| `file_size` | `false` | the file size, when it changes by more than 10 % |
| `subtitles` | `false` | the subtitle tracks; off by default because a subtitle download would announce the item as upgraded |

### Colors

`notifications.colors` sets the embed color of each kind of notification, as a decimal RGB number. The first change in an upgrade's list decides its color, and an upgrade whose changes are only file size or subtitles takes `resolution_upgrade`.

| Setting | Default | Used for |
|---|---|---|
| `new_item` | `65280` (green) | new items |
| `resolution_upgrade` | `16766720` (orange) | a resolution change |
| `codec_upgrade` | `16747520` | a video codec change |
| `audio_upgrade` | `9662683` (purple) | an audio codec or channel change |
| `hdr_upgrade` | `16716947` | an HDR change |
| `provider_update` | `2003199` (blue) | a change of external ids |

### Filters

| Setting | Default | Meaning |
|---|---|---|
| `filter_deletes` | `true` | holds each deletion for 30 seconds; an addition of the same title in that time is the file being replaced, and a deletion nothing replaces is announced. Off, deletions are announced at once |
| `filter_renames` | `true` | a replacement with the same content is a rename or move and is not announced |

## templates

| Setting | Default | Meaning |
|---|---|---|
| `directory` | `/app/templates` | where the templates are |
| `new_item_template`, `upgraded_item_template`, `deleted_item_template` | `new_item.j2`, `upgraded_item.j2`, `deleted_item.j2` | single notifications |
| `new_items_by_event_template`, `upgraded_items_by_event_template` | `new_items_by_event.j2`, `upgraded_items_by_event.j2` | `event` grouping |
| `new_items_by_type_template`, `upgraded_items_by_type_template` | `new_items_by_type.j2`, `upgraded_items_by_type.j2` | `type` grouping |
| `new_items_grouped_template`, `upgraded_items_grouped_template` | `new_items_grouped.j2`, `upgraded_items_grouped.j2` | `all` grouping |

`new_item_template` and `upgraded_item_template` must exist for the configuration to validate. A template that fails to render falls back to the shipped one. At startup, templates nobody has edited are replaced with this release's versions. The [template guide](../templates/README.md) covers writing them.

## metadata_services

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true` | turns every rating service on or off |
| `omdb.enabled`, `omdb.api_key` | `false`, none | OMDb: IMDb ratings and more; a free key allows 1,000 requests a day |
| `tmdb.enabled`, `tmdb.api_key` | `false`, none | TMDb: ratings, posters and artwork |
| `tvdb.enabled`, `tvdb.api_key`, `tvdb.subscriber_pin` | `false`, none, none | TVDB v4; a user-supported key also needs its subscriber PIN |
| `cache_duration_hours` | `168` | how long a fetched rating is reused, 1 to 8760 |
| `tvdb_cache_ttl_hours` | `24` | how long TVDB answers are reused, 1 to 8760 |
| `request_timeout_seconds`, `retry_attempts` | `10`, `3` | TVDB's request timeout and retries |
| `rate_limit_wait_seconds` | `60` | the longest rate limit a TVDB lookup waits out, 0 to 3600; when TVDB asks for a longer wait, the notification goes out without TVDB data. Set under Configuration → External APIs |

A service is used when it is enabled and has a key. Keys come from [omdbapi.com](https://www.omdbapi.com/apikey.aspx), [themoviedb.org](https://developer.themoviedb.org/docs/getting-started) and [thetvdb.com](https://thetvdb.com/api-information).

## database

| Setting | Default | Meaning |
|---|---|---|
| `path` | `/app/data/jellyfin_items.db` | the library database; takes effect at the next start |
| `wal_mode` | `true` | SQLite write-ahead logging; takes effect at the next start |
| `vacuum_interval_hours` | `24` | how often the database is compacted, 1 to 168 |

## server

| Setting | Default | Meaning |
|---|---|---|
| `port` | `1984` | the webhook service's port in the container. Set `PORT` instead to move it, which the image's health check follows |
| `log_level` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`, for every process |
| `run_mode` | `all` | `all`, `webhook` or `web`: which services run. Set `JELLYNOUNCER_RUN_MODE` instead for a single-service container, which the image's health check follows |
| `data_dir` | `/app/data` | where the web database, the sign-in secret, the failed sign-in and ban records, the template cache, the initial-sync marker, the HTTPS files and the record of the version that last started are kept |
| `log_dir` | `/app/logs` | where the launcher, the webhook service and the web interface write their logs, and where the log viewer reads them |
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
| `web_interface.ssl_enabled`, `ssl_cert_path`, `ssl_key_path`, `ssl_port` | `false`, none, none, `9000` | the same for a PEM pair, as Configuration → SSL/Security sets them when a certificate is uploaded or generated |
| `ssl.hsts_enabled`, `ssl.hsts_max_age` | `false`, `31536000` | send `Strict-Transport-Security: max-age=<seconds>` on HTTPS responses, telling browsers to use only HTTPS for that long; `0` tells them to forget it. Set under Configuration → SSL/Security. Leave it off with a self-signed certificate: a browser that has seen it refuses to let anyone past that certificate's warning |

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

## Environment variables

<details>
<summary><b>Every variable and the setting it overrides</b></summary>

| Variable | Setting |
|---|---|
| `JELLYFIN_SERVER_URL`, `JELLYFIN_API_KEY`, `JELLYFIN_USER_ID` | `jellyfin.server_url`, `api_key`, `user_id` |
| `DISCORD_WEBHOOK_URL` | `discord.webhooks.default.url` |
| `DISCORD_WEBHOOK_URL_MOVIES`, `DISCORD_WEBHOOK_URL_TV`, `DISCORD_WEBHOOK_URL_MUSIC` | the `url` of `movies`, `tv` and `music` |
| `OMDB_API_KEY`, `TMDB_API_KEY`, `TVDB_API_KEY` | `metadata_services.omdb.api_key`, `tmdb.api_key`, `tvdb.api_key` |
| `TVDB_SUBSCRIBER_PIN`, `TVDB_CACHE_TTL_HOURS` | `metadata_services.tvdb.subscriber_pin`, `metadata_services.tvdb_cache_ttl_hours` |
| `FILTER_RENAMES`, `FILTER_DELETES` | `notifications.filter_renames`, `filter_deletes` (`true` or `false`) |
| `DATABASE_PATH`, `DATABASE_WAL_MODE` | `database.path`, `wal_mode` |
| `PORT`, `LOG_LEVEL` | `server.port`, `log_level` |
| `JELLYNOUNCER_RUN_MODE` | `server.run_mode` |
| `DATA_DIR`, `LOG_DIR` | `server.data_dir`, `log_dir` |
| `BACKUP_ENABLED`, `BACKUP_DIR`, `BACKUP_SCHEDULE`, `BACKUP_TIME` | `backup.enabled`, `backup_dir`, `schedule`, `backup_time` |
| `BACKUP_RETENTION_DAYS`, `BACKUP_MAX_COUNT`, `BACKUP_COMPRESS` | `backup.retention_days`, `max_backups`, `compress` |
| `BACKUP_INCLUDE_CONFIG`, `BACKUP_INCLUDE_DATABASE`, `BACKUP_INCLUDE_TEMPLATES`, `BACKUP_INCLUDE_SSL`, `BACKUP_INCLUDE_LOGS` | `backup.backup_config`, `backup_database`, `backup_templates`, `backup_ssl`, `backup_logs` |

These set something other than a `config.json` setting:

| Variable | Meaning |
|---|---|
| `JWT_SECRET_KEY` | the secret that signs sign-in tokens; when unset, one is generated once and kept in the data directory |
| `FORWARDED_ALLOW_IPS` | the proxy addresses trusted for `X-Forwarded-*` headers, as addresses or CIDR ranges separated by commas; loopback and the private ranges by default |
| `PUID`, `PGID`, `TZ` | the user and group the services run as, and the time zone |
| `NO_COLOR`, `FORCE_COLOR` | log colors off or on |
| `DEBUG` | `true` turns on the container entrypoint's own debug messages |

</details>

## Retired settings

Jellynouncer no longer reads these. A `config.json` that still holds them loads; the log names them once, and saving the Configuration page removes them from the file. The `HOST` environment variable is ignored too.

| Setting | Instead |
|---|---|
| `discord.routing`, `discord.rate_limit` | a notification goes to the enabled webhook for its kind; sends wait out Discord's own rate limits |
| `web_interface.enabled`, `web_interface.host`, `server.host` | the run mode decides what runs; both services listen on every interface |
| `web_interface.auth_enabled`, `web_interface.username`, `web_interface.password` | sign-in and the accounts are kept in the web database, as below |
| `web_interface.jwt_secret` | `JWT_SECRET_KEY`, or the generated secret |
| `ssl.force_https` | with HTTPS on, the web interface serves HTTPS only |
| `omdb.base_url`, `tmdb.base_url`, `tvdb.base_url`, `tvdb.access_mode` | each client uses its service's own address; TVDB logs in with the PIN when one is set |
| `server.environment`, `server.development_mode`, `server.show_docker_interfaces`, `server.allowed_hosts` | the environment variables `JELLYNOUNCER_DEV_MODE`, `JELLYNOUNCER_DISPLAY_DOCKER`, and `JELLYNOUNCER_ALLOWED_HOSTS` with `JELLYNOUNCER_PRODUCTION` set |
| `backup.notification_on_success`, `backup.notification_on_failure` | backups are reported in the log and listed on the Backups page |

## Sign-in and webhook authentication

Whether the web interface requires sign-in, and whether webhooks need an API key, are kept in the web database, not in `config.json`. Change them under Configuration → Web Interface, or with `PUT /api/auth/settings`; the [API reference](../docs/API.md#authentication) has the details.

Sign-in tokens are signed with `JWT_SECRET_KEY` when it is set, and otherwise with a secret generated on first start and kept in the data directory as `jwt_secret`, readable only by its owner.

<details>
<summary><b>Turning sign-in off when no account can sign in</b></summary>

Anyone with the signing secret can issue a token for an existing account and turn sign-in off. Run this where Python and PyJWT are installed, with the secret from `JWT_SECRET_KEY` or from the data directory's `jwt_secret` file:

```python
from datetime import datetime, timedelta, timezone
import jwt

secret = "the-signing-secret"
token = jwt.encode({"user_id": 1, "username": "admin", "type": "access",
                    "exp": datetime.now(timezone.utc) + timedelta(minutes=30)}, secret, algorithm="HS256")
print(token)
```

```bash
curl -X PUT "http://localhost:1985/api/auth/settings?auth_enabled=false&require_webhook_auth=false" \
  -H "Authorization: Bearer <token>"
```

</details>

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

Publish port 9000 from the container. From the next start the web interface answers at `https://<host>:9000` and no longer on 1985.

</details>

## Troubleshooting

- **The service stops at startup**: the log lists each setting that did not validate. "No Discord webhooks are configured and enabled" means no webhook has both `enabled` and a `url`.
- **A saved setting has no effect**: an environment variable for it overrides `config.json`; see [Environment variables](#environment-variables). The `server`, `web_interface` and `ssl` settings and the database location apply at the next start; the webhook service's log says "Applied the saved settings" when it takes a save, and names those changes.
- **A rating service is never used**: it needs both `enabled` and a key, and `metadata_services.enabled` must be on.
